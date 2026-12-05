"""Локальный сервис резервного копирования PostgreSQL; восстановление только в тестовую БД."""
import hmac
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
from flask import Flask, abort, g, has_request_context, jsonify, request
from psycopg.conninfo import conninfo_to_dict

from database import ROOT, database_url

RESTORE_DATABASE = 'fitflow_restore_test'
BACKUP_NAME = re.compile(r'^fitflow-\d{8}T\d{6}Z-[0-9a-f]{12}\.dump$')


def create_backup_app(config=None):
    app = Flask(__name__)
    app.logger.setLevel(logging.INFO)
    app.config.from_mapping(TOKEN=os.environ.get('FITFLOW_BACKUP_TOKEN',''),
        DATABASE_URL=database_url(), BACKUP_DIR=os.environ.get('FITFLOW_BACKUP_DIR',str(ROOT/'instance'/'backups')),
        PG_BIN=os.environ.get('FITFLOW_PG_BIN',''))
    if config:
        app.config.update(config)
    # В обычном режиме восстановление всегда ограничено учебной БД.
    # Автотестам разрешён уникальный учебный адрес для безопасного повторного запуска.
    restore_database = app.config.get('RESTORE_DATABASE', RESTORE_DATABASE)
    if restore_database != RESTORE_DATABASE and not (app.testing and re.fullmatch(r'fitflow_restore_test_[0-9a-f]{12}', restore_database)):
        raise RuntimeError('Недопустимая база восстановления.')
    if len(app.config['TOKEN']) < 24:
        raise RuntimeError('FITFLOW_BACKUP_TOKEN должен содержать не менее 24 символов.')
    folder=Path(app.config['BACKUP_DIR']).resolve()
    for public in (ROOT/'static',ROOT/'media'):
        if folder == public.resolve() or public.resolve() in folder.parents:
            raise RuntimeError('Каталог резервных копий не должен быть публичным.')
    folder.mkdir(parents=True,exist_ok=True)

    bucket_name = os.environ.get('FITFLOW_BUCKET_NAME', '')
    bucket = None
    if bucket_name:
        import boto3
        bucket = boto3.client('s3', endpoint_url=os.environ['FITFLOW_BUCKET_ENDPOINT'],
            aws_access_key_id=os.environ['FITFLOW_BUCKET_ACCESS_KEY'],
            aws_secret_access_key=os.environ['FITFLOW_BUCKET_SECRET_KEY'],
            region_name=os.environ.get('FITFLOW_BUCKET_REGION', 'auto'))
        paginator = bucket.get_paginator('list_objects_v2')
        for page in paginator.paginate(Bucket=bucket_name, Prefix='fitflow-backups/'):
            for item in page.get('Contents', []):
                name = item['Key'].removeprefix('fitflow-backups/')
                if name == 'schedule.json' or BACKUP_NAME.fullmatch(name):
                    bucket.download_file(bucket_name, item['Key'], str(folder / name))
                    os.utime(folder / name, (item['LastModified'].timestamp(), item['LastModified'].timestamp()))

    def upload(path):
        if bucket:
            bucket.upload_file(str(path), bucket_name, 'fitflow-backups/' + path.name)


    def binary(name):
        configured=app.config['PG_BIN']
        path=Path(configured)/(name+'.exe' if os.name=='nt' else name) if configured else None
        result=str(path) if path and path.is_file() else shutil.which(name)
        if not result:
            raise RuntimeError(f'{name} не найден; укажи FITFLOW_PG_BIN.')
        return result

    def environment(database=None):
        params=conninfo_to_dict(app.config['DATABASE_URL'])
        allowed={'host':'PGHOST','port':'PGPORT','user':'PGUSER','password':'PGPASSWORD',
                 'dbname':'PGDATABASE','sslmode':'PGSSLMODE'}
        if any(key not in allowed for key in params):
            raise RuntimeError('Неподдерживаемые параметры подключения PostgreSQL.')
        env=os.environ.copy()
        for key,var in allowed.items():
            if key in params: env[var]=params[key]
        if database is not None: env['PGDATABASE']=database
        return env

    def safe_file(name):
        if not BACKUP_NAME.fullmatch(name): abort(404)
        path=(folder/name).resolve()
        if path.parent != folder or not path.is_file(): abort(404)
        return path

    def execute(args,env):
        try:
            result=subprocess.run(args,env=env,capture_output=True,timeout=300,check=False)
        except (OSError,subprocess.TimeoutExpired) as error:
            raise RuntimeError('Не удалось выполнить утилиту PostgreSQL.') from error
        if result.returncode:
            raise RuntimeError('Утилита PostgreSQL завершилась с ошибкой; проверь подключение и права.')
        return result

    def create_copy():
        stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        name=f'fitflow-{stamp}-{uuid4().hex[:12]}.dump'
        temporary=folder/(name+'.tmp')
        try:
            execute([binary('pg_dump'),'--format=custom','--no-owner','--no-privileges','--file',str(temporary)],environment())
            execute([binary('pg_restore'),'--list',str(temporary)],environment())
            temporary.replace(folder/name)
            try:
                upload(folder/name)
            except Exception:
                (folder/name).unlink(missing_ok=True)
                raise RuntimeError('Не удалось сохранить копию в хранилище.')
        finally:
            temporary.unlink(missing_ok=True)
        for item in folder.iterdir():
            if item.name != name and BACKUP_NAME.fullmatch(item.name) and not item.is_symlink() and item.is_file():
                if time.time()-item.stat().st_mtime > 30*24*3600:
                    if bucket:
                        bucket.delete_object(Bucket=bucket_name, Key='fitflow-backups/' + item.name)
                    item.unlink()
        if not has_request_context():
            try:
                from psycopg import sql
                schema=app.config.get('AUDIT_SCHEMA','public')
                with psycopg.connect(app.config['DATABASE_URL']) as conn:
                    conn.execute(sql.SQL('SET search_path TO {}, public').format(sql.Identifier(schema)))
                    conn.execute("SELECT write_audit('backup_service',0,'BACKUP',NULL,NULL,NULL,NULL)")
            except psycopg.Error:
                app.logger.warning('Scheduled backup succeeded but its database audit could not be recorded')
        app.logger.info('AUDIT backup created %s correlation=%s',name,getattr(g,'correlation_id','scheduled') if has_request_context() else 'scheduled')
        return name

    schedule_file = folder / 'schedule.json'

    def interval_days():
        try:
            value = json.loads(schedule_file.read_text(encoding='utf-8'))['interval_days']
            return value if type(value) is int and 1 <= value <= 365 else 3
        except (OSError, ValueError, KeyError, TypeError):
            return 3

    def schedule_status():
        files = [p for p in folder.iterdir() if p.is_file() and not p.is_symlink() and BACKUP_NAME.fullmatch(p.name)]
        latest = max((p.stat().st_mtime for p in files), default=None)
        interval = interval_days()
        return {'interval_days': interval, 'last_success': latest,
                'next_due': latest + interval * 86400 if latest else None,
                'overdue': latest is None or time.time() >= latest + interval * 86400}

    @app.route('/schedule', methods=['GET', 'POST'])
    def schedule():
        if request.method == 'POST':
            value = (request.get_json(silent=True) or {}).get('interval_days')
            if type(value) is not int or not 1 <= value <= 365:
                return jsonify({'error': 'Период должен составлять от 1 до 365 дней.'}), 400
            temporary = folder / ('schedule-' + uuid4().hex + '.tmp')
            try:
                temporary.write_text(json.dumps({'interval_days': value}), encoding='utf-8')
                temporary.replace(schedule_file)
                upload(schedule_file)
            finally:
                temporary.unlink(missing_ok=True)
        return jsonify(schedule_status())

    def run_scheduled_once():
        # Удерживаем блокировку подключения до окончания копирования: несколько
        # одновременно запущенных сервисов не создадут одинаковые копии.
        with psycopg.connect(app.config['DATABASE_URL'], autocommit=True) as conn:
            acquired = conn.execute("SELECT pg_try_advisory_lock(hashtext('fitflow_backup_schedule'))").fetchone()[0]
            if not acquired:
                return False
            try:
                if schedule_status()['overdue']:
                    create_copy()
                    return True
                return False
            finally:
                conn.execute("SELECT pg_advisory_unlock(hashtext('fitflow_backup_schedule'))")

    def scheduler():
        while True:
            try:
                run_scheduled_once()
            except Exception:
                app.logger.exception('Scheduled backup failed')
            time.sleep(60)

    app.run_scheduled_once = run_scheduled_once
    app.start_scheduler = lambda: threading.Thread(target=scheduler, daemon=True, name='backup-scheduler').start()

    @app.before_request
    def authenticate():
        g.correlation_id=str(uuid4())
        supplied=request.headers.get('Authorization','')
        if not hmac.compare_digest(supplied.encode('utf-8'), ('Bearer '+app.config['TOKEN']).encode('utf-8')):
            return jsonify({'error':'Нет доступа'}),401

    @app.after_request
    def correlation_header(response):
        response.headers['X-Correlation-ID']=getattr(g,'correlation_id','')
        return response

    @app.errorhandler(RuntimeError)
    def service_error(error):
        app.logger.error('Backup operation failed: %s',error)
        return jsonify({'error':str(error)}),503

    @app.get('/backups')
    def list_backups():
        files=sorted((p for p in folder.iterdir() if p.is_file() and not p.is_symlink() and BACKUP_NAME.fullmatch(p.name)), key=lambda p:p.name, reverse=True)
        return jsonify({'backups':[p.name for p in files]})

    @app.get('/backups/details')
    def backup_details():
        files=sorted((p for p in folder.iterdir() if p.is_file() and not p.is_symlink() and BACKUP_NAME.fullmatch(p.name)), key=lambda p:p.name, reverse=True)
        return jsonify({'details':[{'name':p.name,'size':p.stat().st_size,'created':p.stat().st_mtime} for p in files]})

    @app.post('/backups')
    def backup():
        return jsonify({'name':create_copy()}),201

    @app.post('/backups/<name>/restore')
    def restore(name):
        path=safe_file(name)
        params=conninfo_to_dict(app.config['DATABASE_URL']); params['dbname']=restore_database
        try:
            with psycopg.connect(**params) as conn:
                tables=conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')").fetchone()[0]
                if tables:
                    return jsonify({'error':'Тестовая база восстановления должна быть пустой.'}),409
        except psycopg.Error:
            return jsonify({'error':'Создай отдельную пустую базу fitflow_restore_test.'}),503
        execute([binary('pg_restore'),'--list',str(path)],environment(restore_database))
        execute([binary('pg_restore'),'--single-transaction','--exit-on-error','--no-owner','--no-privileges',
                 '--dbname',restore_database,str(path)],environment(restore_database))
        with psycopg.connect(**params) as conn:
            unvalidated=conn.execute("SELECT count(*) FROM pg_constraint WHERE contype='f' AND NOT convalidated").fetchone()[0]
            restored=conn.execute("SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema') AND schemaname NOT LIKE 'pg_%'").fetchone()[0]
        app.logger.info('AUDIT backup restored to test database: %s correlation=%s',name,g.correlation_id)
        return jsonify({'database':restore_database,'tables':restored,'unvalidated_foreign_keys':unvalidated})

    app.create_copy=create_copy
    return app


if __name__ == '__main__':
    from database import load_local_db_password
    load_local_db_password()
    service=create_backup_app()
    if sys.argv[1:] == ['--once']:
        print(service.create_copy())
    else:
        service.start_scheduler()
        service.run(host='0.0.0.0' if os.environ.get('RAILWAY_ENVIRONMENT') else '127.0.0.1',port=int(os.environ.get('PORT','5051')))

