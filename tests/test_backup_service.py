from conftest import email_hash
"""Проверки реальных pg_dump/pg_restore и безопасности сервиса."""
from pathlib import Path
import os
import shutil
import pytest
from backup_service import create_backup_app
from database import database_url, connect, test_schema as isolated_schema


def pg_tools():
    candidates = [os.environ.get('FITFLOW_PG_BIN'), str(Path(r'C:\Program Files\PostgreSQL\16\bin'))]
    suffix = '.exe' if os.name == 'nt' else ''
    for value in candidates:
        if value and all((Path(value)/(tool+suffix)).is_file() for tool in ('pg_dump','pg_restore')):
            return value
    if shutil.which('pg_dump') and shutil.which('pg_restore'):
        return ''
    pytest.skip('pg_dump/pg_restore не найдены: укажи FITFLOW_PG_BIN')


def test_backup_service_requires_token_and_blocks_path_traversal(tmp_path):
    app=create_backup_app({'TESTING':True,'TOKEN':'x'*32,'BACKUP_DIR':str(tmp_path),'DATABASE_URL':database_url(test=True)})
    client=app.test_client()
    assert client.get('/backups').status_code==401
    headers={'Authorization':'Bearer '+'x'*32}
    assert client.get('/backups',headers=headers).json == {'backups':[]}
    assert client.post('/backups/invalid.dump/restore',headers=headers).status_code==404
    assert client.post('/backups/../../test/restore',headers=headers).status_code==404


def test_backup_service_rejects_working_database_as_restore_target(tmp_path):
    with pytest.raises(RuntimeError, match='Недопустимая база восстановления'):
        create_backup_app({'TESTING': True, 'TOKEN': 'x'*32, 'BACKUP_DIR': str(tmp_path),
                           'DATABASE_URL': database_url(test=True), 'RESTORE_DATABASE': 'fitflow_demo'})


def test_real_dump_of_separate_test_database(tmp_path, pg_case):
    pg_bin=pg_tools(); url,_=pg_case
    app=create_backup_app({'TESTING':True,'TOKEN':'x'*32,'BACKUP_DIR':str(tmp_path),'DATABASE_URL':url,'PG_BIN':pg_bin})
    client=app.test_client(); headers={'Authorization':'Bearer '+'x'*32}
    result=client.post('/backups',headers=headers)
    assert result.status_code==201
    name=result.json['name']
    assert (tmp_path/name).is_file() and (tmp_path/name).stat().st_size>100
    assert name in client.get('/backups',headers=headers).json['backups']


def test_restore_to_new_separate_database(tmp_path):
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import conninfo_to_dict
    from uuid import uuid4
    pg_bin=pg_tools(); url=database_url(test=True)
    # Уникальная учебная БД на каждый запуск. Существующую fitflow_restore_test не трогаем.
    target_name='fitflow_restore_test_'+uuid4().hex[:12]
    with psycopg.connect(url,autocommit=True) as conn:
        conn.execute(sql.SQL('CREATE DATABASE {}').format(sql.Identifier(target_name)))
    try:
        with isolated_schema(url) as schema:
            with connect(url,schema) as db:
                user=db.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash('member@fitflow.local'),)).fetchone()['user_id']
                plan=db.execute("SELECT plan_id FROM subscription_plans WHERE name='Стандарт'").fetchone()['plan_id']
                subscription=db.execute("SELECT activate_subscription(%s,%s,'sbp') AS id",(user,plan)).fetchone()['id']
                original=db.execute('SELECT * FROM subscriptions WHERE subscription_id=%s',(subscription,)).fetchone()
                payment=db.execute('SELECT * FROM payments WHERE subscription_id=%s',(subscription,)).fetchone()
                counts={table:db.execute(sql.SQL('SELECT count(*) AS n FROM {}').format(sql.Identifier(table))).fetchone()['n']
                    for table in ('users','courses','workouts','subscriptions','payments','workout_progress')}
            app=create_backup_app({'TESTING':True,'TOKEN':'x'*32,'BACKUP_DIR':str(tmp_path),'DATABASE_URL':url,'PG_BIN':pg_bin,'RESTORE_DATABASE':target_name})
            client=app.test_client(); headers={'Authorization':'Bearer '+'x'*32}
            backup=client.post('/backups',headers=headers)
            assert backup.status_code==201
            # Меняем подписку только в тестовой схеме после создания копии.
            with connect(url,schema) as db:
                db.execute("UPDATE subscriptions SET status='cancelled' WHERE subscription_id=%s",(subscription,))
            restored=client.post('/backups/'+backup.json['name']+'/restore',headers=headers)
            assert restored.status_code==200 and restored.json['unvalidated_foreign_keys']==0
            assert restored.json['tables']>=len(counts)
            params=conninfo_to_dict(url);params['dbname']=target_name
            from psycopg.rows import dict_row
            with psycopg.connect(**params,row_factory=dict_row) as target:
                target.execute(sql.SQL('SET search_path TO {}, public').format(sql.Identifier(schema)))
                for table,count in counts.items():
                    query=sql.SQL('SELECT count(*) AS n FROM {}.{}').format(sql.Identifier(schema),sql.Identifier(table))
                    assert target.execute(query).fetchone()['n']==count
                assert target.execute('SELECT * FROM subscriptions WHERE subscription_id=%s',(subscription,)).fetchone()==original
                assert target.execute('SELECT * FROM payments WHERE subscription_id=%s',(subscription,)).fetchone()==payment
                from privacy_keys import load_keys
                from privacy_migration import verify_keys
                cipher=load_keys(False)
                verify_keys(target,cipher)
                restored_user=target.execute('SELECT email,full_name FROM users WHERE user_id=%s',(user,)).fetchone()
                assert restored_user['email'].startswith('F1:')
                assert cipher.decrypt(restored_user['email'])=='member@fitflow.local'
                assert cipher.decrypt(restored_user['full_name'])
            # Повторное восстановление в непустую базу должно отклоняться.
            assert client.post('/backups/'+backup.json['name']+'/restore',headers=headers).status_code==409
    finally:
        with psycopg.connect(url,autocommit=True) as conn:
            conn.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(target_name)))
