"""Веб-интерфейс FitFlow для локальной демонстрации."""

import os
import sys
import re
import secrets
import csv
import io
import hashlib
import json
import urllib.request
import urllib.error
import time
import logging
from collections import defaultdict, deque
from threading import Lock, BoundedSemaphore
from contextlib import contextmanager
from getpass import getpass
from pathlib import Path
from datetime import date
from uuid import uuid4

from flask import Flask, abort, flash, g, jsonify, make_response, redirect, render_template, request, send_file, send_from_directory, session, url_for
from psycopg import errors, OperationalError, Error as DatabaseError
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from workout_media import ROOT as WORKOUT_MEDIA_ROOT, store_photo, store_video
from csv_imports import HEADERS as IMPORT_HEADERS, ROLES as IMPORT_ROLES, MAX_BYTES as IMPORT_MAX_BYTES, parse_csv, money
from passwords import hash_password, verify_password, needs_upgrade
from query_monitor import QueryMonitor, MonitoredConnection
from privacy_keys import load_keys

from database import connect, database_url, initialize

COURSE_ART = {"FREE-START": "home.webp", "GYM-POWER": "strength.webp", "MOVE-BETTER": "balance.webp",
              "FREE-ENERGY": "free-energy.webp", "FREE-CORE": "free-core.webp", "FREE-LEGS": "free-legs.webp",
              "GYM-BACK": "premium-back.webp", "GYM-PROGRESS": "premium-progress.webp"}
GUEST_VISIBLE_COURSE_CODES = frozenset({'FREE-START', 'MOVE-BETTER', 'GYM-POWER'})
EXERCISE_VIDEOS = {
    'Отжимания': ('youtube', '7FL4_VuwNyI', 539),
    'Планка': ('youtube', '7FL4_VuwNyI', 727),
    'Приседания': ('youtube', '7FL4_VuwNyI', 65),
    'Тяга гантели': ('youtube', 'u7_af7jFb4g'),
    'Тяга верхнего блока': ('local', 'lat-pull-down.mp4'),
    'Гиперэкстензия лёжа': ('youtube', 'FK4rGifYi0I'),
    'Ягодичный мостик': ('youtube', 'OcWNmyRglUI'),
    'Выпады назад': ('youtube', 'sJ2XZBbBP58'),
    'Румынская тяга': ('youtube', 'w8618QnyZi8'),
    'Тяга блока к поясу': ('local', 'seated-cable-row.mp4'),
    'Кошка-корова': ('youtube', 'h9pTYh5qBqQ'),
    'Повороты корпуса лёжа': ('youtube', 'ThVPPtrJCFQ'),
    'Баланс на одной ноге': ('youtube', '4s-FOz95u5E'),
    'Птица-собака': ('youtube', 'y8R9E7SX0HA'),
    'Отжимания узким хватом': ('youtube', 'mF1gn5uMHOY'),
}
LOCAL_VIDEO_DIRECTORY = Path(__file__).resolve().parent / "media" / "exercises"
DUMMY_PASSWORD_HASH = hash_password(secrets.token_hex())
FINAL_QUESTIONS = (
    ('Что делать при острой боли во время упражнения?', ('Продолжать через боль', 'Прекратить упражнение'), 1),
    ('Как лучше выполнять движения?', ('Плавно и под контролем', 'Максимально резко'), 0),
    ('Что помогает восстановлению между тренировками?', ('Достаточный отдых', 'Полный отказ от сна'), 0),
)


def create_app(config=None):
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("FITFLOW_SECRET_KEY") or secrets.token_hex(32),
        DATABASE_URL=database_url(),
        DATABASE_SCHEMA="public",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=50 * 1024 * 1024,
        API_RATE_LIMIT=120,
        DB_MAX_CONCURRENT=24,
        IMPORT_DIR=str(Path(__file__).resolve().parent/'instance'/'imports'),
    )
    if config:
        app.config.update(config)
    app.logger.setLevel(logging.INFO)
    database_slots = BoundedSemaphore(app.config["DB_MAX_CONCURRENT"])
    api_requests=defaultdict(deque)
    api_requests_lock=Lock()
    monitor_path=None if app.testing else Path(__file__).resolve().parent/'instance'/'query_monitor.json'
    query_monitor=QueryMonitor(monitor_path)
    personal_cipher=load_keys(allow_create=False)
    app.query_monitor=query_monitor

    @contextmanager
    def db():
        with database_slots, connect(app.config["DATABASE_URL"], app.config["DATABASE_SCHEMA"]) as conn:
            user = getattr(g, 'user', None)
            conn.execute('''SELECT set_config('app.user_id',%s,true),set_config('app.ip',%s,true),
                set_config('app.user_agent',%s,true),set_config('app.correlation_id',%s,true)''',
                (str(user['user_id']) if user else '', request.remote_addr or '',
                 request.headers.get('User-Agent','')[:255], getattr(g,'correlation_id','')))
            yield MonitoredConnection(conn,query_monitor,personal_cipher)

    def csrf_token():
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        return session["csrf_token"]

    @app.before_request
    def prepare_request():
        g.correlation_id = str(uuid4())
        g.user = None
        g.api_token_scopes = None
        if request.path.startswith('/api/v1/'):
            now=time.monotonic(); key=request.remote_addr or 'local'
            with api_requests_lock:
                queue=api_requests[key]
                while queue and now-queue[0]>=60: queue.popleft()
                if len(queue)>=app.config['API_RATE_LIMIT']:
                    response=jsonify({'error':'Слишком много запросов'})
                    response.status_code=429; response.headers['Retry-After']='60'
                    return response
                queue.append(now)
                if len(api_requests)>2048:
                    for address in list(api_requests):
                        if not api_requests[address] or now-api_requests[address][-1]>=60:
                            del api_requests[address]
        auth = request.headers.get('Authorization','') if request.path.startswith('/api/v1/') else ''
        if auth:
            if not auth.startswith('Bearer ') or not 16 <= len(auth[7:]) <= 256:
                return jsonify({'error':'Неверный токен'}),401
            digest=hashlib.sha256(auth[7:].encode('utf-8')).hexdigest()
            with db() as conn:
                token=conn.execute('''SELECT u.user_id,u.full_name,r.name AS role,t.scopes
                    FROM api_tokens t JOIN users u USING(user_id) JOIN roles r USING(role_id)
                    WHERE t.token_hash=%s AND NOT t.is_revoked AND t.expires_at>now() AND u.is_active''',
                    (digest,)).fetchone()
            if not token or token['role'] not in ('blogger','ai_blogger'):
                return jsonify({'error':'Неверный токен'}),401
            g.user=token
            g.api_token_scopes=set(token['scopes'].replace(',',' ').split())
            if request.path == '/api/v1/courses':
                if 'catalog:read' not in g.api_token_scopes:
                    return jsonify({'error':'Нет прав'}),403
            elif request.path.startswith('/api/v1/workout-media'):
                if not {'workout:write','blog:write'} & g.api_token_scopes:
                    return jsonify({'error':'Нет прав'}),403
            else:
                return jsonify({'error':'Нет прав'}),403
        if request.path.startswith('/api/v1/') and request.method in {'POST','PUT','DELETE','PATCH'} and 'user_id' not in session and g.api_token_scopes is None:
            return jsonify({'error':'Требуется вход'}),401
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and g.api_token_scopes is None:
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(
                expected.encode(), (request.headers.get('X-CSRF-Token') or request.form.get("csrf_token", "")).encode()
            ):
                abort(400)
        if g.api_token_scopes is None and "user_id" in session:
            with db() as conn:
                g.user = conn.execute(
                    """SELECT u.user_id, u.full_name, r.name AS role,COALESCE(us.theme,'dark') AS theme,
                              COALESCE(us.page_size,50) AS page_size,COALESCE(us.saved_filters,'{}'::jsonb) AS saved_filters
                       FROM users u JOIN roles r USING (role_id)
                       LEFT JOIN user_settings us USING(user_id)
                       WHERE u.user_id = %s AND u.is_active""", (session["user_id"],)
                ).fetchone()

    @app.after_request
    def audit_user_action(response):
        # Only record named actions, never form contents, credentials or URLs.
        event=None
        if request.method=='POST':
            event={'login':'LOGIN','logout':'LOGOUT','register':'REGISTER',
                   'start_workout':'START','finish_workout':'FINISH','exercise_timer':'START' if request.view_args and request.view_args.get('action')=='start' else 'FINISH',
                   'final_test':'TEST','csv_import':'IMPORT','admin_backups':'BACKUP'}.get(request.endpoint)
            if request.endpoint=='admin_backups':
                event={'create':'BACKUP','restore':'RESTORE','schedule':'UPDATE'}.get(request.form.get('action'))
            if request.endpoint=='csv_import' and request.form.get('action')!='confirm': event=None
        elif request.method=='GET' and request.endpoint=='admin_audit' and request.args.get('format')=='csv':
            event='EXPORT'
        if getattr(g,'skip_audit',False): event=None
        if event:
            actor=(g.user or {}).get('user_id') or session.get('user_id')
            if response.status_code>=400 or getattr(g,'audit_failed',False): event='FAILED'
            try:
                with connect(app.config['DATABASE_URL'],app.config['DATABASE_SCHEMA']) as conn:
                    conn.execute("SELECT set_config('app.correlation_id',%s,true)",(getattr(g,'correlation_id',''),))
                    conn.execute('SELECT write_audit(%s,%s,%s,NULL,NULL,NULL,%s)',
                                 (request.endpoint or 'unknown',int((request.view_args or {}).get('workout_id',0)),event,actor))
            except DatabaseError:
                app.logger.warning('Audit event could not be recorded')
        return response

    @app.after_request
    def attach_correlation(response):
        correlation = getattr(g, 'correlation_id', '')
        response.headers['X-Correlation-ID'] = correlation
        level = logging.ERROR if response.status_code >= 500 else (logging.WARNING if response.status_code >= 400 else logging.INFO)
        app.logger.log(level, 'request method=%s endpoint=%s status=%s correlation=%s',
                       request.method, request.endpoint or 'unknown', response.status_code, correlation)
        return response

    @app.context_processor
    def helpers():
        return {"csrf_token": csrf_token, "course_art": COURSE_ART, "exercise_videos": EXERCISE_VIDEOS,
                "levels": {"beginner": "Начальный", "intermediate": "Средний", "advanced": "Продвинутый"},
                "statuses": {"pending": "Ожидает", "active": "Активна", "paused": "На паузе",
                             "expired": "Истекла", "cancelled": "Отменена"}}

    def can_view_program(conn, current):
        """Проверка прав на сервере, в том числе для прямых ссылок и файлов."""
        if g.user and (g.user.get('role') == 'admin' or
                       (g.user.get('role') == 'trainer' and g.user['user_id'] == current.get('author_id'))):
            return True
        if current["access_level"] == "free":
            return bool(g.user) or current["course_code"] in GUEST_VISIBLE_COURSE_CODES
        if g.user is None:
            return False
        return conn.execute("""SELECT EXISTS(
            SELECT 1 FROM active_subscriptions WHERE user_id = %s
        ) AS allowed""", (g.user["user_id"],)).fetchone()["allowed"]

    @app.get('/api/v1/courses')
    def api_courses():
        with db() as conn:
            rows = conn.execute('''SELECT course_id,course_code,title,goal,description,level,access_level
                FROM courses WHERE is_published AND (%s OR course_code=ANY(%s)) ORDER BY course_id''',
                (g.user is not None,list(GUEST_VISIBLE_COURSE_CODES))).fetchall()
        return jsonify({'data':rows})

    @app.get('/api/v1/openapi.yaml')
    def api_openapi():
        return send_file(Path(__file__).resolve().parent/'openapi.yaml',mimetype='application/yaml')

    @app.get('/api/v1/certificates/<string:number>')
    def api_certificate(number):
        with db() as conn:
            cert = conn.execute('SELECT * FROM verify_certificate(%s)', (number,)).fetchone()
        return (jsonify({'data':cert}),200) if cert else (jsonify({'error':'Сертификат не найден'}),404)

    @app.get('/api/v1/me/courses/<int:course_id>/access')
    def api_course_access(course_id):
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] != 'user':
            return jsonify({'error':'Нет прав'}),403
        with db() as conn:
            course = conn.execute('SELECT * FROM courses WHERE course_id=%s AND is_published', (course_id,)).fetchone()
            if not course:
                return jsonify({'error':'Курс не найден'}),404
            allowed = can_view_program(conn, course)
        return jsonify({'course_id':course_id,'allowed':allowed}), 200 if allowed else 403

    @app.post('/api/v1/me/workouts/<int:workout_id>/progress')
    def api_workout_progress(workout_id):
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] != 'user':
            return jsonify({'error':'Нет прав'}),403
        with db() as conn:
            workout = conn.execute('''SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id)
                WHERE w.workout_id=%s AND c.is_published''', (workout_id,)).fetchone()
            if not workout:
                return jsonify({'error':'Тренировка не найдена'}),404
            conn.execute('SELECT user_id FROM users WHERE user_id=%s FOR UPDATE',(g.user['user_id'],))
            existed=conn.execute('SELECT 1 FROM workout_progress WHERE user_id=%s AND workout_id=%s',(g.user['user_id'],workout_id)).fetchone()
            completed = conn.execute('SELECT complete_workout(%s,%s) AS done',
                                     (g.user['user_id'],workout_id)).fetchone()['done']
            if completed and not existed:
                conn.execute("SELECT write_audit('workout_progress',%s,'FINISH',NULL,NULL,NULL,%s)",(workout_id,g.user['user_id']))
        return (jsonify({'completed':True}),200) if completed else (jsonify({'error':'Нет доступа'}),403)

    @app.get('/api/v1/me/subscription')
    def api_my_subscription():
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] != 'user':
            return jsonify({'error':'Нет прав'}),403
        with db() as conn:
            item = conn.execute('''SELECT p.name,s.start_date,s.end_date,s.status,s.payment_status
                FROM subscriptions s JOIN subscription_plans p USING(plan_id)
                WHERE s.user_id=%s ORDER BY s.created_at DESC,s.subscription_id DESC LIMIT 1''',
                (g.user['user_id'],)).fetchone()
        return jsonify({'data':item})

    @app.route('/workout-media', methods=['GET','POST'])
    def workout_media():
        if not g.user:
            return redirect(url_for('login'), code=303)
        if g.user['role'] not in ('blogger','ai_blogger'):
            abort(403)
        with db() as conn:
            workouts = conn.execute('''SELECT w.workout_id,w.title,w.day_number,c.title AS course_title
                FROM workouts w JOIN courses c USING(course_id) ORDER BY c.title,w.position''').fetchall()
            own = conn.execute('''SELECT b.video_id,b.title,w.title AS workout_title,c.title AS course_title
                FROM blog_videos b JOIN workouts w USING(workout_id) JOIN courses c ON c.course_id=w.course_id
                WHERE b.author_id=%s ORDER BY b.video_id DESC''', (g.user['user_id'],)).fetchall()
        if request.method == 'POST':
            title = request.form.get('title','').strip()
            workout_id = request.form.get('workout_id','')
            video = request.files.get('video')
            photo = request.files.get('photo')
            if not 1 <= len(title) <= 150 or not workout_id.isdecimal() or len(workout_id) > 10 or int(workout_id) >= 2147483648:
                flash('Укажи название и выбери тренировку.', 'error')
            elif not ((video and video.filename) or (photo and photo.filename)):
                flash('Выбери фотографию или видео.', 'error')
            else:
                created = []
                try:
                    with db() as conn:
                        workout = conn.execute('SELECT course_id FROM workouts WHERE workout_id=%s', (int(workout_id),)).fetchone()
                        if not workout:
                            raise ValueError('Тренировка не найдена.')
                        video_name, duration, photo_name = None, None, None
                        if video and video.filename:
                            video_name, duration = store_video(video)
                            created.append(video_name)
                        if photo and photo.filename:
                            photo_name = store_photo(photo)
                            created.append(photo_name)
                        conn.execute('''INSERT INTO blog_videos(author_id,course_id,workout_id,title,video_url,
                            duration_seconds,cover_image,status,published_at)
                            VALUES(%s,%s,%s,%s,%s,%s,%s,'published',now())''',
                            (g.user['user_id'],workout['course_id'],int(workout_id),title,video_name,duration,photo_name))
                except (ValueError, DatabaseError) as error:
                    for name in created:
                        (WORKOUT_MEDIA_ROOT / name).unlink(missing_ok=True)
                    flash(str(error) if isinstance(error,ValueError) else 'Не удалось сохранить материал.', 'error')
                else:
                    flash('Материал добавлен к тренировке.', 'success')
                    return redirect(url_for('workout_media'),code=303)
        return render_template('workout_media.html', workouts=workouts, materials=own)

    @app.post('/workout-media/<int:media_id>/delete')
    def delete_workout_media(media_id):
        if not g.user:
            return redirect(url_for('login'),code=303)
        if g.user['role'] not in ('blogger','ai_blogger'):
            abort(403)
        with db() as conn:
            record = conn.execute('''DELETE FROM blog_videos WHERE video_id=%s AND author_id=%s
                AND workout_id IS NOT NULL RETURNING video_id,video_url,cover_image''', (media_id,g.user['user_id'])).fetchone()
        if not record:
            abort(404)
        for name in (record['video_url'],record['cover_image']):
            if name and Path(name).name == name:
                (WORKOUT_MEDIA_ROOT / name).unlink(missing_ok=True)
        flash('Материал удалён.', 'success')
        return redirect(url_for('workout_media'),code=303)

    @app.route('/workout-media/<int:media_id>/edit', methods=['GET','POST'])
    def edit_workout_media(media_id):
        if not g.user:
            return redirect(url_for('login'),code=303)
        if g.user['role'] not in ('blogger','ai_blogger'):
            abort(403)
        with db() as conn:
            item=conn.execute('''SELECT * FROM blog_videos WHERE video_id=%s AND author_id=%s
                AND workout_id IS NOT NULL''',(media_id,g.user['user_id'])).fetchone()
            if not item:
                abort(404)
            workouts=conn.execute('''SELECT w.workout_id,w.title,w.day_number,c.title AS course_title
                FROM workouts w JOIN courses c USING(course_id) ORDER BY c.title,w.position''').fetchall()
        if request.method == 'POST':
            title=request.form.get('title','').strip()
            workout_id=request.form.get('workout_id','')
            if not 1<=len(title)<=150 or not workout_id.isascii() or not workout_id.isdigit() or len(workout_id)>10 or int(workout_id)>=2147483648:
                flash('Укажи название и выбери тренировку.', 'error')
            else:
                video=request.files.get('video'); photo=request.files.get('photo')
                created=[]; replaced=[]
                try:
                    with db() as conn:
                        existing=conn.execute('''SELECT * FROM blog_videos WHERE video_id=%s AND author_id=%s
                            AND workout_id IS NOT NULL FOR UPDATE''',(media_id,g.user['user_id'])).fetchone()
                        workout=conn.execute('SELECT course_id FROM workouts WHERE workout_id=%s',(int(workout_id),)).fetchone()
                        if not existing or not workout:
                            raise ValueError('Материал или тренировка не найдены.')
                        video_name=existing['video_url']; duration=existing['duration_seconds']; photo_name=existing['cover_image']
                        if video and video.filename:
                            video_name,duration=store_video(video); created.append(video_name)
                            if existing['video_url']: replaced.append(existing['video_url'])
                        if photo and photo.filename:
                            photo_name=store_photo(photo); created.append(photo_name)
                            if existing['cover_image']: replaced.append(existing['cover_image'])
                        conn.execute('''UPDATE blog_videos SET title=%s,course_id=%s,workout_id=%s,
                            video_url=%s,duration_seconds=%s,cover_image=%s WHERE video_id=%s AND author_id=%s''',
                            (title,workout['course_id'],int(workout_id),video_name,duration,photo_name,media_id,g.user['user_id']))
                except (ValueError,DatabaseError) as error:
                    for name in created:
                        (WORKOUT_MEDIA_ROOT / name).unlink(missing_ok=True)
                    flash(str(error) if isinstance(error,ValueError) else 'Не удалось сохранить материал.', 'error')
                else:
                    for name in replaced:
                        if Path(name).name == name:
                            (WORKOUT_MEDIA_ROOT / name).unlink(missing_ok=True)
                    flash('Материал сохранён.', 'success')
                    return redirect(url_for('workout_media'),code=303)
        return render_template('edit_workout_media.html',item=item,workouts=workouts)

    @app.get('/workout-media/<int:media_id>/<string:kind>')
    def workout_media_file(media_id,kind):
        if kind not in ('video','photo'):
            abort(404)
        with db() as conn:
            material = conn.execute('''SELECT b.video_url,b.cover_image,b.author_id,b.workout_id,
                c.course_id,c.course_code,c.access_level,c.author_id AS trainer_id,c.is_published
                FROM blog_videos b JOIN workouts w ON w.workout_id=b.workout_id JOIN courses c ON c.course_id=w.course_id
                WHERE b.video_id=%s''', (media_id,)).fetchone()
            if not material:
                abort(404)
            privileged = bool(g.user and (g.user['role']=='admin' or
                (g.user['role'] in ('blogger','ai_blogger') and g.user['user_id']==material['author_id']) or
                (g.user['role']=='trainer' and g.user['user_id']==material['trainer_id'])))
            if not privileged:
                if not material['is_published'] or not can_view_program(conn,material):
                    abort(403)
                if g.user and (material['workout_id'] not in session.get('started_workouts', []) or
                    not conn.execute('SELECT check_workout_access(%s,%s) AS allowed',
                        (g.user['user_id'],material['workout_id'])).fetchone()['allowed']):
                    abort(403)
            name = material['video_url'] if kind=='video' else material['cover_image']
            if not name or Path(name).name != name:
                abort(404)
        response = send_from_directory(WORKOUT_MEDIA_ROOT,name,mimetype='video/mp4' if kind=='video' else 'image/png')
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response

    @app.post('/api/v1/subscriptions')
    def api_create_subscription():
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] != 'user':
            return jsonify({'error':'Нет прав'}),403
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or type(data.get('plan_id')) is not int or not 0 < data['plan_id'] < 2147483648:
            return jsonify({'error':'Укажи plan_id'}),422
        try:
            with db() as conn:
                conn.execute('SELECT user_id FROM users WHERE user_id=%s FOR UPDATE', (g.user['user_id'],))
                plan = conn.execute('SELECT price FROM subscription_plans WHERE plan_id=%s', (data['plan_id'],)).fetchone()
                if not plan:
                    return jsonify({'error':'Тариф не найден'}),404
                current = conn.execute('''SELECT s.subscription_id,s.payment_status,p.price FROM subscriptions s
                    JOIN subscription_plans p USING(plan_id) WHERE s.user_id=%s AND s.status='active'
                    AND CURRENT_DATE BETWEEN s.start_date AND s.end_date ORDER BY p.price DESC LIMIT 1''',
                    (g.user['user_id'],)).fetchone()
                if current:
                    if (current['price']>0 and current['payment_status']=='paid') or (current['price']==0 and plan['price']==0):
                        return jsonify({'error':'Подписка уже оформлена'}),409
                    conn.execute("UPDATE subscriptions SET status='cancelled' WHERE subscription_id=%s", (current['subscription_id'],))
                result = conn.execute("SELECT activate_subscription(%s,%s,'sbp') AS id",
                                      (g.user['user_id'],data['plan_id'])).fetchone()
        except errors.ExclusionViolation:
            return jsonify({'error':'Подписка пересекается с другой'}),409
        return jsonify({'subscription_id':result['id'],'demo':True}),201

    @app.post('/api/v1/workout-media')
    def api_upload_workout_media():
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] not in ('blogger','ai_blogger'):
            return jsonify({'error':'Нет прав'}),403
        title=request.form.get('title','').strip(); workout_id=request.form.get('workout_id','')
        video=request.files.get('video'); photo=request.files.get('photo')
        if (not 1<=len(title)<=150 or not workout_id.isascii() or not workout_id.isdigit() or
            len(workout_id)>10 or int(workout_id)>=2147483648 or
            not ((video and video.filename) or (photo and photo.filename))):
            return jsonify({'error':'Укажи тренировку, название и файл'}),422
        created=[]
        try:
            with db() as conn:
                workout=conn.execute('SELECT course_id FROM workouts WHERE workout_id=%s',(int(workout_id),)).fetchone()
                if not workout:
                    return jsonify({'error':'Тренировка не найдена'}),404
                video_name,duration,photo_name=None,None,None
                if video and video.filename:
                    video_name,duration=store_video(video);created.append(video_name)
                if photo and photo.filename:
                    photo_name=store_photo(photo);created.append(photo_name)
                item=conn.execute('''INSERT INTO blog_videos(author_id,course_id,workout_id,title,video_url,
                    duration_seconds,cover_image,status,published_at)
                    VALUES(%s,%s,%s,%s,%s,%s,%s,'published',now()) RETURNING video_id''',
                    (g.user['user_id'],workout['course_id'],int(workout_id),title,video_name,duration,photo_name)).fetchone()
        except (ValueError,DatabaseError) as error:
            for name in created: (WORKOUT_MEDIA_ROOT/name).unlink(missing_ok=True)
            return jsonify({'error':str(error) if isinstance(error,ValueError) else 'Ошибка сохранения'}),422
        return jsonify({'media_id':item['video_id']}),201

    @app.delete('/api/v1/workout-media/<int:media_id>')
    def api_delete_workout_media(media_id):
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] not in ('blogger','ai_blogger'):
            return jsonify({'error':'Нет прав'}),403
        with db() as conn:
            item=conn.execute('''DELETE FROM blog_videos WHERE video_id=%s AND author_id=%s AND workout_id IS NOT NULL
                RETURNING video_url,cover_image''',(media_id,g.user['user_id'])).fetchone()
        if not item:
            return jsonify({'error':'Материал не найден'}),404
        for name in (item['video_url'],item['cover_image']):
            if name and Path(name).name == name: (WORKOUT_MEDIA_ROOT/name).unlink(missing_ok=True)
        return '',204

    @app.put('/api/v1/workout-media/<int:media_id>')
    def api_edit_workout_media(media_id):
        if not g.user:
            return jsonify({'error':'Требуется вход'}),401
        if g.user['role'] not in ('blogger','ai_blogger'):
            return jsonify({'error':'Нет прав'}),403
        data=request.get_json(silent=True) if request.is_json else request.form
        if not data:
            return jsonify({'error':'Укажи данные материала'}),422
        title=str(data.get('title','')).strip(); workout_id=str(data.get('workout_id',''))
        if (not 1<=len(title)<=150 or not workout_id.isascii() or not workout_id.isdigit() or
            len(workout_id)>10 or int(workout_id)>=2147483648):
            return jsonify({'error':'Проверь название и тренировку'}),422
        video=request.files.get('video'); photo=request.files.get('photo'); created=[]; replaced=[]
        try:
            with db() as conn:
                item=conn.execute('''SELECT * FROM blog_videos WHERE video_id=%s AND author_id=%s
                    AND workout_id IS NOT NULL FOR UPDATE''',(media_id,g.user['user_id'])).fetchone()
                if not item: return jsonify({'error':'Материал не найден'}),404
                workout=conn.execute('SELECT course_id FROM workouts WHERE workout_id=%s',(int(workout_id),)).fetchone()
                if not workout: return jsonify({'error':'Тренировка не найдена'}),404
                video_name=item['video_url']; photo_name=item['cover_image']; duration=item['duration_seconds']
                if video and video.filename:
                    video_name,duration=store_video(video);created.append(video_name)
                    if item['video_url']: replaced.append(item['video_url'])
                if photo and photo.filename:
                    photo_name=store_photo(photo);created.append(photo_name)
                    if item['cover_image']: replaced.append(item['cover_image'])
                conn.execute('''UPDATE blog_videos SET title=%s,course_id=%s,workout_id=%s,video_url=%s,
                    duration_seconds=%s,cover_image=%s WHERE video_id=%s AND author_id=%s''',
                    (title,workout['course_id'],int(workout_id),video_name,duration,photo_name,media_id,g.user['user_id']))
        except (ValueError,DatabaseError) as error:
            for name in created: (WORKOUT_MEDIA_ROOT/name).unlink(missing_ok=True)
            return jsonify({'error':str(error) if isinstance(error,ValueError) else 'Ошибка сохранения'}),422
        for name in replaced:
            if Path(name).name == name: (WORKOUT_MEDIA_ROOT/name).unlink(missing_ok=True)
        return jsonify({'media_id':media_id})

    @app.route('/admin/tokens', methods=['GET','POST'])
    def admin_tokens():
        if not g.user:
            return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin':
            abort(403)
        created_token = None
        if request.method == 'POST':
            user_id=request.form.get('user_id',''); days=request.form.get('days','')
            scopes=set(request.form.getlist('scope'))
            if (not user_id.isascii() or not user_id.isdigit() or len(user_id)>10 or int(user_id)>=2147483648 or
                not days.isascii() or not days.isdigit() or len(days)>3 or not 1<=int(days)<=365 or
                not scopes or not scopes <= {'catalog:read','workout:write'}):
                flash('Проверь владельца, срок и права токена.', 'error')
            else:
                with db() as conn:
                    owner=conn.execute('''SELECT u.user_id FROM users u JOIN roles r USING(role_id)
                        WHERE u.user_id=%s AND u.is_active AND r.name IN ('blogger','ai_blogger')''',(int(user_id),)).fetchone()
                    if not owner:
                        flash('Блогер не найден.', 'error')
                    else:
                        created_token=secrets.token_urlsafe(32)
                        digest=hashlib.sha256(created_token.encode()).hexdigest()
                        conn.execute('''INSERT INTO api_tokens(user_id,token_hash,scopes,expires_at)
                            VALUES(%s,%s,%s,now()+(%s*interval '1 day'))''',
                            (owner['user_id'],digest,' '.join(sorted(scopes)),int(days)))
        with db() as conn:
            bloggers=conn.execute('''SELECT u.user_id,u.full_name,u.email FROM users u JOIN roles r USING(role_id)
                WHERE u.is_active AND r.name IN ('blogger','ai_blogger') ORDER BY u.full_name''').fetchall()
            tokens=conn.execute('''SELECT t.token_id,t.scopes,t.expires_at,t.is_revoked,u.full_name
                FROM api_tokens t JOIN users u USING(user_id) ORDER BY token_id DESC''').fetchall()
        response=make_response(render_template('admin_tokens.html',bloggers=bloggers,tokens=tokens,created_token=created_token))
        response.headers['Cache-Control']='no-store'
        return response

    @app.post('/admin/tokens/<int:token_id>/revoke')
    def admin_revoke_token(token_id):
        if not g.user:
            return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin':
            abort(403)
        with db() as conn:
            token=conn.execute('UPDATE api_tokens SET is_revoked=TRUE WHERE token_id=%s RETURNING token_id',(token_id,)).fetchone()
        if not token: abort(404)
        flash('Токен отозван.', 'success')
        return redirect(url_for('admin_tokens'),code=303)

    @app.route('/admin/backups',methods=['GET','POST'])
    def admin_backups():
        if not g.user:
            return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin':
            abort(403)
        token=os.environ.get('FITFLOW_BACKUP_TOKEN','')
        backups=[]
        schedule=None
        if len(token)<24:
            flash('Для сервиса резервных копий задай FITFLOW_BACKUP_TOKEN.', 'error')
        else:
            def call(path,method='GET',data=None):
                payload=json.dumps(data).encode('utf-8') if data is not None else None
                req=urllib.request.Request(os.environ.get('FITFLOW_BACKUP_URL','http://127.0.0.1:5051').rstrip('/')+path,data=payload,method=method,
                    headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
                with urllib.request.urlopen(req,timeout=300 if method=='POST' else 3) as response:
                    return json.load(response)
            try:
                if request.method=='POST':
                    action=request.form.get('action')
                    if action=='create':
                        call('/backups','POST')
                        flash('Резервная копия создана.', 'success')
                    elif action=='schedule':
                        raw=request.form.get('interval_days','')
                        if not raw.isascii() or not raw.isdigit() or not 1<=int(raw)<=365: abort(400)
                        call('/schedule','POST',{'interval_days':int(raw)})
                        flash('Период копирования сохранён.', 'success')
                    elif action=='restore':
                        name=request.form.get('name','')
                        if not re.fullmatch(r'fitflow-\d{8}T\d{6}Z-[0-9a-f]{12}\.dump',name): abort(400)
                        result=call('/backups/'+name+'/restore','POST')
                        flash(f"Восстановлено в тестовую базу: таблиц {result['tables']}, непроверенных связей {result['unvalidated_foreign_keys']}.", 'success')
                    else:
                        abort(400)
                    return redirect(url_for('admin_backups'),code=303)
                backups=call('/backups/details')['details']
                schedule=call('/schedule')
                for item in backups:
                    item['created_text']=time.strftime('%d.%m.%Y %H:%M',time.localtime(item['created']))
                for key in ('last_success','next_due'):
                    if schedule.get(key): schedule[key+'_text']=time.strftime('%d.%m.%Y %H:%M',time.localtime(schedule[key]))
            except urllib.error.HTTPError as error:
                g.audit_failed=True
                try: message=json.load(error).get('error','Ошибка сервиса резервных копий.')
                except (ValueError,TypeError): message='Ошибка сервиса резервных копий.'
                flash(message,'error')
            except (OSError,ValueError,KeyError):
                g.audit_failed=True
                flash('Сервис резервных копий недоступен. Запусти backup_service.py.', 'error')
        return render_template('admin_backups.html',backups=backups,schedule=schedule)

    ADMIN_TABLES = {
        'users': ('users','user_id','Пользователи', [('full_name','ФИО','text'),('email','Почта','email'),('role_id','Роль','role'),('is_active','Активен','check'),('password','Новый пароль','password')]),
        'roles': ('roles','role_id','Роли', [('name','Код','text'),('description','Описание','text')]),
        'plans': ('subscription_plans','plan_id','Тарифы', [('name','Название','text'),('duration_days','Дней','number'),('price','Цена','decimal'),('free_workout_limit','Бесплатный лимит','number')]),
    }

    @app.get('/admin')
    def admin_home():
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin': abort(403)
        return render_template('admin_home.html',tables=ADMIN_TABLES)

    @app.get('/admin/users-statistics')
    def admin_user_stats():
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin': abort(403)
        role=request.args.get('role','').strip()
        online=request.args.get('online','')
        subscription=request.args.get('subscription','')
        if online not in ('','yes','no') or subscription not in ('','yes','no') or len(role)>30: abort(400)
        try:
            start=date.fromisoformat(request.args['start']) if request.args.get('start') else None
            end=date.fromisoformat(request.args['end']) if request.args.get('end') else None
        except ValueError: abort(400)
        if start and end and start>end: abort(400)
        with db() as conn:
            roles=conn.execute('SELECT name,description FROM roles ORDER BY name').fetchall()
            rows=conn.execute('''WITH a AS (
                SELECT user_id,max(last_activity) AS last_activity,
                    bool_or(ended_at IS NULL AND last_activity > now()-interval '5 minutes') AS online
                FROM user_activity_sessions GROUP BY user_id), people AS (
                SELECT u.user_id,u.full_name,u.email,u.created_at,r.name AS role,a.last_activity,
                    COALESCE(a.online,false) AS online,
                    EXISTS(SELECT 1 FROM active_subscriptions s WHERE s.user_id=u.user_id) AS subscribed
                FROM users u JOIN roles r USING(role_id) LEFT JOIN a USING(user_id))
                SELECT * FROM people WHERE (%s='' OR role=%s)
                  AND (%s='' OR online=(%s='yes')) AND (%s='' OR subscribed=(%s='yes'))
                  AND (%s::date IS NULL OR created_at::date >= %s::date)
                  AND (%s::date IS NULL OR created_at::date <= %s::date)
                ORDER BY created_at DESC,user_id DESC''',
                (role,role,online,online,subscription,subscription,start,start,end,end)).fetchall()
            ids=[row['user_id'] for row in rows]
            history=conn.execute('''SELECT activity_date AS day,count(*) AS users FROM user_activity_days WHERE user_id=ANY(%s) AND activity_date>=CURRENT_DATE-29
                GROUP BY 1 ORDER BY 1 DESC''',(ids,)).fetchall()
        counts={'total':len(rows),'online':sum(bool(row['online']) for row in rows),
                'subscribed':sum(bool(row['subscribed']) for row in rows)}
        by_role={r['name']:sum(row['role']==r['name'] for row in rows) for r in roles}
        return render_template('admin_user_stats.html',rows=rows,roles=roles,counts=counts,by_role=by_role,history=history,
            selected={'role':role,'online':online,'subscription':subscription,'start':start,'end':end})

    @app.get('/admin/audit')
    def admin_audit():
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role']!='admin': abort(403)
        user=request.args.get('user','').strip(); role=request.args.get('role','').strip(); action=request.args.get('action','').strip().upper()
        if (user and (not user.isascii() or not user.isdigit() or len(user)>9)) or len(role)>30 or not re.fullmatch(r'[A-Z_]{0,20}',action): abort(400)
        try:
            start=date.fromisoformat(request.args['start']) if request.args.get('start') else None
            end=date.fromisoformat(request.args['end']) if request.args.get('end') else None
        except ValueError: abort(400)
        if start and end and start>end: abort(400)
        with db() as conn:
            entries=conn.execute('''SELECT audit_id,user_id,role_snapshot,table_name,record_id,action,outcome,created_at,correlation_id
                FROM audit_log WHERE (%s::integer IS NULL OR user_id=%s::integer) AND (%s='' OR role_snapshot=%s)
                AND (%s='' OR action=%s) AND (%s::date IS NULL OR created_at::date >= %s::date)
                AND (%s::date IS NULL OR created_at::date <= %s::date)
                ORDER BY audit_id DESC LIMIT 10000''',(int(user) if user else None,int(user) if user else None,role,role,action,action,start,start,end,end)).fetchall()
            roles=conn.execute('SELECT name,description FROM roles ORDER BY name').fetchall()
        if request.args.get('format')=='csv':
            output=io.StringIO(newline=''); writer=csv.writer(output,delimiter=';')
            fields=['audit_id','user_id','role_snapshot','table_name','record_id','action','outcome','created_at','correlation_id']
            writer.writerow(fields)
            for entry in entries:
                values=[]
                for field in fields:
                    value=str(entry[field] if entry[field] is not None else '')
                    if value.lstrip().startswith(('=','+','-','@')): value="'"+value
                    values.append(value)
                writer.writerow(values)
            response=make_response('\ufeff'+output.getvalue())
            response.headers['Content-Type']='text/csv; charset=utf-8'
            response.headers['Content-Disposition']='attachment; filename="fitflow-audit.csv"'
            return response
        return render_template('admin_audit.html',entries=entries,roles=roles,selected={'user':user,'role':role,'action':action,'start':start,'end':end})

    @app.route('/admin/system',methods=['GET','POST'])
    def admin_system():
        if not g.user:
            return redirect(url_for('login'), code=303)
        if g.user['role'] != 'admin':
            abort(403)
        if request.method=='POST':
            raw=request.form.get('slow_ms','')
            if not raw.isascii() or not raw.isdigit() or not 1<=int(raw)<=60000: abort(400)
            with db() as conn:
                conn.execute("SELECT write_audit('system_settings',0,'UPDATE',NULL,NULL,%s,%s)",
                             ('Изменён порог времени SQL-запроса',g.user['user_id']))
            query_monitor.set_threshold(int(raw))
            flash('Порог времени запроса сохранён.','success')
            return redirect(url_for('admin_system'),code=303)
        start = time.perf_counter()
        with db() as conn:
            health = conn.execute("SELECT current_database() AS database, current_setting('server_version') AS version, now() AS checked_at").fetchone()
            metrics=conn.execute("""SELECT pg_database_size(current_database()) AS bytes,
                count(*) AS connections,count(*) FILTER (WHERE state='active') AS active_connections
                FROM pg_stat_activity WHERE datname=current_database()""").fetchone()
            estimates=conn.execute("""SELECT relname,n_live_tup FROM pg_stat_user_tables
                WHERE schemaname=%s AND relname=ANY(%s) ORDER BY relname""",
                (app.config['DATABASE_SCHEMA'],['users','courses','workouts','subscriptions','payments'])).fetchall()
            tables = conn.execute("SELECT count(*) AS n FROM information_schema.tables WHERE table_schema=%s AND table_type='BASE TABLE'", (app.config['DATABASE_SCHEMA'],)).fetchone()['n']
            revision = conn.execute('SELECT max(version) AS version FROM fitflow_demo_ready').fetchone()['version']
            rows = conn.execute('''SELECT audit_id, user_id, table_name, record_id, action, created_at, correlation_id
                FROM audit_log ORDER BY audit_id DESC LIMIT 50''').fetchall()
        return render_template('admin_system.html', health=health, tables=tables, revision=revision,
                               elapsed_ms=round((time.perf_counter()-start)*1000, 1), rows=rows,
                               metrics=metrics,estimates=estimates,monitor=query_monitor.snapshot())

    @app.route('/admin/manage/<string:entity>',methods=['GET','POST'])
    def admin_manage(entity):
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin': abort(403)
        if entity not in ADMIN_TABLES: abort(404)
        table,id_field,title,fields=ADMIN_TABLES[entity]
        names=[name for name,_,_ in fields if name!='password']
        if request.method=='POST':
            action=request.form.get('action',''); raw_id=request.form.get('id','')
            if action not in ('save','delete') or (raw_id and (not raw_id.isascii() or not raw_id.isdigit() or len(raw_id)>10 or int(raw_id)>=2147483648)):
                abort(400)
            ident=int(raw_id) if raw_id else None
            if action=='delete' and not ident: abort(400)
            try:
                with db() as conn:
                    current=conn.execute(sql.SQL('SELECT {} FROM {} WHERE {}=%s').format(
                        sql.SQL(',').join(map(sql.Identifier,names)),sql.Identifier(table),sql.Identifier(id_field)),(ident,)).fetchone() if ident else None
                    if ident and not current: abort(404)
                    if action=='delete':
                        reason=request.form.get('reason','').strip()
                        if not 1<=len(reason)<=200: raise ValueError('Укажи причину удаления.')
                        if entity=='users' and ident==g.user['user_id']: raise ValueError('Нельзя удалить собственную учётную запись.')
                        if entity=='roles' and current['name'] in ('admin','trainer','user','blogger','ai_blogger','analyst'):
                            raise ValueError('Основные роли удалить нельзя.')
                        conn.execute("SELECT set_config('app.reason',%s,true)",(reason,))
                        conn.execute(sql.SQL('DELETE FROM {} WHERE {}=%s').format(sql.Identifier(table),sql.Identifier(id_field)),(ident,))
                    else:
                        values={}
                        for name,label,kind in fields:
                            raw=request.form.get(name,'').strip()
                            if kind=='check': values[name]=request.form.get(name)=='yes'
                            elif kind in ('number','role'):
                                if not raw.isascii() or not raw.isdigit() or len(raw)>9: raise ValueError('Проверь числовые поля.')
                                values[name]=int(raw)
                            elif kind=='decimal': values[name]=money(raw)
                            elif name=='password':
                                if raw and not 8<=len(raw)<=128: raise ValueError('Пароль должен содержать 8–128 символов.')
                                if raw: values['password_hash']=hash_password(raw)
                            else: values[name]=raw or None
                        limits={'full_name':100,'email':100,'name':50 if entity=='plans' else 30,
                                'description':200,'sku':40,'category':50,'brand':80,'unit':10}
                        for name,limit in limits.items():
                            if values.get(name) and len(values[name])>limit: raise ValueError('Слишком длинное значение поля.')
                        required={'users':('full_name','email'),'roles':('name',),'plans':('name',)}[entity]
                        if any(not values.get(name) for name in required): raise ValueError('Заполни обязательные поля.')
                        if entity=='users':
                            if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+',values['email']): raise ValueError('Проверь адрес почты.')
                            values['email']=values['email'].lower()
                            if not ident and 'password_hash' not in values: raise ValueError('Укажи пароль нового пользователя.')
                            if ident==g.user['user_id']:
                                role=conn.execute('SELECT name FROM roles WHERE role_id=%s',(values['role_id'],)).fetchone()
                                if not values['is_active'] or not role or role['name']!='admin': raise ValueError('Нельзя отключить свой доступ администратора.')
                        if entity=='users':
                            values['email_hmac']=personal_cipher.email_digest(values['email'])
                            values['email']=personal_cipher.encrypt(values['email'])
                            values['full_name']=personal_cipher.encrypt(values['full_name'])
                        if entity=='roles':
                            if not re.fullmatch(r'[a-z_]{2,30}',values['name']): raise ValueError('Код роли: латинские буквы и подчёркивание.')
                            if current and current['name'] in ('admin','trainer','user','blogger','ai_blogger','analyst') and values['name']!=current['name']:
                                raise ValueError('Код основной роли изменить нельзя.')
                        if entity=='plans' and not (1<=values['duration_days']<=3650 and 0<=values['free_workout_limit']<=10000): raise ValueError('Проверь параметры тарифа.')

                        if ident:
                            statement=sql.SQL('UPDATE {} SET {} WHERE {}=%s').format(sql.Identifier(table),
                                sql.SQL(',').join(sql.SQL('{}=%s').format(sql.Identifier(k)) for k in values),sql.Identifier(id_field))
                            conn.execute(statement,tuple(values.values())+(ident,))
                        else:
                            statement=sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(sql.Identifier(table),
                                sql.SQL(',').join(map(sql.Identifier,values)),sql.SQL(',').join(sql.Placeholder() for _ in values))
                            conn.execute(statement,tuple(values.values()))
            except ValueError as error:
                flash(str(error),'error')
            except (errors.UniqueViolation,errors.ForeignKeyViolation,errors.CheckViolation):
                flash('Изменение не выполнено: данные повторяются, связаны с другими записями или некорректны.','error')
            else:
                flash('Изменение сохранено.','success')
            return redirect(url_for('admin_manage',entity=entity),code=303)
        raw_id=request.args.get('edit','')
        if raw_id and (not raw_id.isascii() or not raw_id.isdigit() or len(raw_id)>9): abort(400)
        with db() as conn:
            listing=conn.execute(sql.SQL('SELECT {},{} FROM {} ORDER BY {} LIMIT 100').format(sql.Identifier(id_field),
                sql.SQL(',').join(map(sql.Identifier,names)),sql.Identifier(table),sql.Identifier(id_field))).fetchall()
            roles=conn.execute('SELECT role_id,name FROM roles ORDER BY role_id').fetchall() if entity=='users' else []
        selected=next((row for row in listing if row[id_field]==int(raw_id)),None) if raw_id else None
        if raw_id and not selected: abort(404)
        return render_template('admin_manage.html',entity=entity,title=title,fields=fields,names=names,
                               id_field=id_field,listing=listing,selected=selected,roles=roles)

    def require_trainer():
        if not g.user:
            return False
        if g.user['role'] != 'trainer':
            abort(403)
        return True

    def analyst_report():
        if not g.user:
            abort(401)
        if g.user['role'] != 'analyst':
            abort(403)
        try:
            end=date.fromisoformat(request.args.get('end') or date.today().isoformat())
            start=date.fromisoformat(request.args.get('start') or end.replace(day=1).isoformat())
        except ValueError:
            abort(400)
        if start>end:
            abort(400)
        with db() as conn:
            revenue=conn.execute('''SELECT created_at::date AS day,
                COALESCE(sum(CASE WHEN type='refund' THEN -amount ELSE amount END)
                    FILTER (WHERE subscription_id IS NOT NULL),0) AS subscriptions
                FROM payments WHERE subscription_id IS NOT NULL AND status='succeeded' AND created_at::date BETWEEN %s AND %s
                GROUP BY created_at::date ORDER BY day''',(start,end)).fetchall()
            popular=conn.execute('''SELECT c.title,c.access_level,u.full_name AS trainer,count(wp.progress_id) AS completed
                FROM courses c JOIN users u ON u.user_id=c.author_id LEFT JOIN workouts w USING(course_id)
                LEFT JOIN workout_progress wp ON wp.workout_id=w.workout_id
                    AND wp.completed_at::date BETWEEN %s AND %s
                WHERE c.is_published GROUP BY c.course_id,u.full_name ORDER BY completed DESC,c.title LIMIT 10''',(start,end)).fetchall()
            engagement=conn.execute('''SELECT count(*) AS users,
                count(*) FILTER (WHERE EXISTS(SELECT 1 FROM workout_progress wp WHERE wp.user_id=u.user_id
                    AND wp.completed_at::date BETWEEN %s AND %s)) AS active_users,
                COALESCE((SELECT count(*) FROM workout_progress WHERE completed_at::date BETWEEN %s AND %s),0) AS completions
                FROM users u JOIN roles r USING(role_id) WHERE u.is_active AND r.name='user' ''',
                (start,end,start,end)).fetchone()
            conversion=conn.execute('''WITH numbered AS (
                SELECT wp.user_id,wp.completed_at,row_number() OVER(PARTITION BY wp.user_id ORDER BY wp.completed_at,wp.progress_id) AS n
                FROM workout_progress wp JOIN workouts w USING(workout_id) JOIN courses c USING(course_id)
                WHERE c.access_level='free'), exhausted AS (
                SELECT user_id,completed_at FROM numbered WHERE n=(SELECT COALESCE(max(free_workout_limit),3)
                    FROM subscription_plans WHERE price=0))
                SELECT count(*) AS exhausted, count(*) FILTER (WHERE EXISTS(SELECT 1 FROM subscriptions s
                    JOIN subscription_plans p USING(plan_id) WHERE s.user_id=e.user_id AND p.price>0
                    AND s.payment_status='paid' AND s.created_at>=e.completed_at)) AS converted
                FROM exhausted e WHERE e.completed_at::date BETWEEN %s AND %s''',(start,end)).fetchone()
            depth=conn.execute('''SELECT avg((SELECT count(*) FROM workout_progress wp
                    JOIN workouts w USING(workout_id) JOIN courses c USING(course_id)
                    WHERE wp.user_id=s.user_id AND c.access_level='free' AND wp.completed_at<=s.created_at)) AS before_purchase
                FROM subscriptions s JOIN subscription_plans p USING(plan_id)
                WHERE p.price>0 AND s.payment_status='paid' AND s.created_at::date BETWEEN %s AND %s''',(start,end)).fetchone()
            content=conn.execute('''SELECT count(*) AS total,count(*) FILTER (WHERE c.access_level='premium') AS premium
                FROM workout_progress wp JOIN workouts w USING(workout_id) JOIN courses c USING(course_id)
                WHERE wp.completed_at::date BETWEEN %s AND %s''',(start,end)).fetchone()
            engagement.update(depth); engagement.update(content)
            impact={'premium':content['premium'],'free':content['total']-content['premium']}
        return start,end,revenue,popular,engagement,conversion,impact

    @app.get('/analytics')
    def analytics():
        if not g.user:
            return redirect(url_for('login'),code=303)
        start,end,revenue,popular,engagement,conversion,impact=analyst_report()
        return render_template('analytics.html',start=start,end=end,revenue=revenue,popular=popular,
                               engagement=engagement,conversion=conversion,impact=impact)

    @app.get('/analytics/revenue.csv')
    def analytics_csv():
        start,end,revenue,*_=analyst_report()
        output=io.StringIO(newline=''); writer=csv.writer(output,delimiter=';')
        writer.writerow(['Дата','Подписки'])
        for item in revenue:
            writer.writerow([item['day'].isoformat(),item['subscriptions']])
        response=make_response('\ufeff'+output.getvalue())
        response.headers['Content-Type']='text/csv; charset=utf-8'
        response.headers['Content-Disposition']='attachment; filename="fitflow-revenue.csv"'
        return response

    @app.get('/analytics/revenue.png')
    def analytics_png():
        from PIL import Image,ImageDraw
        start,end,revenue,*_=analyst_report()
        image=Image.new('RGB',(900,400),'#1c1629'); draw=ImageDraw.Draw(image)
        draw.text((25,20),f'Revenue: {start.isoformat()} - {end.isoformat()}',fill='white')
        data=revenue[-30:]; max_value=max((float(max(0,r['subscriptions'])) for r in data),default=0) or 1
        for i,row in enumerate(data):
            value=float(max(0,row['subscriptions'])); width=830/max(len(data),1)
            x=40+i*width; height=280*value/max_value
            draw.rectangle((x,350-height,x+max(1,width-3),350),fill='#ffbf94')
        output=io.BytesIO(); image.save(output,format='PNG'); output.seek(0)
        return send_file(output,mimetype='image/png',download_name='fitflow-revenue.png')

    @app.get('/analytics/figure/<string:kind>.png')
    def analytics_figure(kind):
        from PIL import Image,ImageDraw
        if kind not in ('line','share'): abort(404)
        start,end,revenue,_,_,_,impact=analyst_report()
        image=Image.new('RGB',(900,400),'#1c1629'); draw=ImageDraw.Draw(image)
        if kind=='line':
            draw.text((25,20),f'Revenue trend: {start.isoformat()} - {end.isoformat()}',fill='white')
            values=[float(r['subscriptions']) for r in revenue[-30:]]
            if values:
                low=min(values+[0]); high=max(values+[0]); span=high-low or 1
                points=[(40+i*820/max(len(values)-1,1),350-(v-low)*280/span) for i,v in enumerate(values)]
                if len(points)>1: draw.line(points,fill='#ffbf94',width=4)
                for x,y in points: draw.ellipse((x-4,y-4,x+4,y+4),fill='#ff9ebd')
        else:
            draw.text((25,20),'Workouts: premium / free',fill='white')
            premium=impact['premium']; free=impact['free']; total=premium+free
            if total:
                angle=360*premium/total
                draw.pieslice((280,55,590,365),0,angle,fill='#ff9ebd')
                draw.pieslice((280,55,590,365),angle,360,fill='#ffbf94')
            else: draw.ellipse((280,55,590,365),outline='#a998ae',width=3)
            draw.text((620,150),f'Premium: {premium}',fill='#ff9ebd')
            draw.text((620,180),f'Free: {free}',fill='#ffbf94')
        output=io.BytesIO(); image.save(output,format='PNG'); output.seek(0)
        return send_file(output,mimetype='image/png',download_name=f'fitflow-{kind}.png')

    @app.get('/exports/<string:kind>')
    def export_csv(kind):
        if not g.user: return redirect(url_for('login'),code=303)
        roles={'users':'admin','exercises':'trainer','statistics':'analyst'}
        if kind not in roles: abort(404)
        if g.user['role']!=roles[kind]: abort(403)
        with db() as conn:
            if kind=='users':
                fields=('user_id','full_name','email','phone','role','created_at')
                data=conn.execute('''SELECT u.user_id,u.full_name,u.email,u.phone,r.name AS role,u.created_at
                    FROM users u JOIN roles r USING(role_id) ORDER BY u.user_id''').fetchall()
            elif kind=='exercises':
                fields=('name','muscle_group','technique','equipment','difficulty')
                data=conn.execute('''SELECT name,muscle_group,technique,equipment,difficulty FROM exercises
                    WHERE author_id=%s ORDER BY exercise_id''',(g.user['user_id'],)).fetchall()
            else:
                fields=('user_id','workout_id','completed_at')
                data=conn.execute('SELECT user_id,workout_id,completed_at FROM workout_progress ORDER BY progress_id').fetchall()
            conn.execute('SELECT write_audit(%s,0,%s,NULL,NULL,NULL,%s)',('csv_'+kind,'EXPORT',g.user['user_id']))
        output=io.StringIO(newline=''); writer=csv.writer(output)
        writer.writerow(fields)
        for row in data:
            values=[]
            for name in fields:
                value=str(row[name] if row[name] is not None else '')
                if value.lstrip().startswith(('=','+','-','@')): value="'"+value
                values.append(value)
            writer.writerow(values)
        response=make_response('\ufeff'+output.getvalue())
        response.headers['Content-Type']='text/csv; charset=utf-8'
        response.headers['Content-Disposition']='attachment; filename="fitflow-'+kind+'.csv"'
        return response

    @app.get('/imports/<string:kind>/example.csv')
    def import_example(kind):
        if not g.user: return redirect(url_for('login'),code=303)
        if kind not in IMPORT_ROLES: abort(404)
        if g.user['role']!=IMPORT_ROLES[kind]: abort(403)
        examples={'exercises':['Пример','Ноги','Плавно и под контролем','','easy'],
                  'statements':['2025-01-02','490.00','Пример назначения'],
                  'statistics':['1','1','2025-01-02T10:00:00']}
        output=io.StringIO(newline=''); writer=csv.writer(output)
        writer.writerow(IMPORT_HEADERS[kind]); writer.writerow(examples[kind])
        response=make_response('\ufeff'+output.getvalue())
        response.headers['Content-Type']='text/csv; charset=utf-8'
        response.headers['Content-Disposition']='attachment; filename="fitflow-'+kind+'-example.csv"'
        return response
    @app.route('/imports/<string:kind>',methods=['GET','POST'])
    def csv_import(kind):
        if not g.user:
            return redirect(url_for('login'),code=303)
        if kind not in IMPORT_ROLES:
            abort(404)
        if g.user['role'] != IMPORT_ROLES[kind]:
            abort(403)
        folder=Path(app.config['IMPORT_DIR'])
        rows=[]; problems=[]; preview=False
        if request.method == 'POST':
            action=request.form.get('action')
            if action=='preview':
                upload=request.files.get('file')
                try:
                    if not upload or not upload.filename:
                        raise ValueError('Выбери CSV-файл.')
                    content=upload.stream.read(IMPORT_MAX_BYTES+1)
                    rows,problems=parse_csv(content,kind)
                    if kind=='exercises' and rows:
                        with db() as conn:
                            existing=conn.execute('SELECT lower(name) AS name FROM exercises WHERE lower(name)=ANY(%s)',([row['name'].lower() for _,row in rows],)).fetchall()
                        duplicates={item['name'] for item in existing}
                        problems.extend((line,'Упражнение с таким названием уже существует.') for line,row in rows if row['name'].lower() in duplicates)
                    if kind=='statistics' and rows:
                        with db() as conn:
                            user_ids=list({row['user_id'] for _,row in rows}); workout_ids=list({row['workout_id'] for _,row in rows})
                            users={row['user_id'] for row in conn.execute("SELECT u.user_id FROM users u JOIN roles r USING(role_id) WHERE u.is_active AND r.name='user' AND u.user_id=ANY(%s)",(user_ids,)).fetchall()}
                            workouts={row['workout_id'] for row in conn.execute('SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id) WHERE c.is_published AND w.workout_id=ANY(%s)',(workout_ids,)).fetchall()}
                            existing=conn.execute('''SELECT p.user_id,p.workout_id FROM workout_progress p
                                JOIN unnest(%s::integer[],%s::integer[]) AS x(uid,wid) ON p.user_id=x.uid AND p.workout_id=x.wid''',
                                ([row['user_id'] for _,row in rows],[row['workout_id'] for _,row in rows])).fetchall()
                        duplicates={(item['user_id'],item['workout_id']) for item in existing}
                        for line,row in rows:
                            if row['user_id'] not in users or row['workout_id'] not in workouts: problems.append((line,'Пользователь или опубликованная тренировка не найдены.'))
                            elif (row['user_id'],row['workout_id']) in duplicates: problems.append((line,'Выполнение уже записано.'))
                    if not problems:
                        folder.mkdir(parents=True,exist_ok=True)
                        pending=uuid4().hex
                        (folder/(pending+'.csv')).write_bytes(content)
                        session['pending_import']={'id':pending,'kind':kind,'user_id':g.user['user_id']}
                        preview=True
                except ValueError as error:
                    flash(str(error),'error')
            elif action=='confirm':
                pending=session.get('pending_import',{})
                name=pending.get('id','')
                if (pending.get('kind')!=kind or pending.get('user_id')!=g.user['user_id'] or
                    not re.fullmatch(r'[0-9a-f]{32}',name)):
                    abort(400)
                path=folder/(name+'.csv')
                try:
                    rows,problems=parse_csv(path.read_bytes(),kind)
                    if problems:
                        raise ValueError('Файл содержит ошибки; повтори предварительную проверку.')
                    with db() as conn:
                        if kind=='exercises':
                            conn.execute("SELECT pg_advisory_xact_lock(hashtext('fitflow_exercise_import'))")
                            existing=conn.execute('SELECT lower(name) AS name FROM exercises WHERE lower(name)=ANY(%s)',([row['name'].lower() for _,row in rows],)).fetchall()
                            duplicates={item['name'] for item in existing}
                            problems=[(line,'Упражнение с таким названием уже существует.') for line,row in rows if row['name'].lower() in duplicates]
                            if problems: raise ValueError('Найдены существующие упражнения; импорт отменён.')
                            values=[(r['name'],r['muscle_group'],r['technique'],r['equipment'] or None,r['difficulty'],g.user['user_id']) for _,r in rows]
                            with conn.cursor() as cur:
                                cur.executemany('INSERT INTO exercises(name,muscle_group,technique,equipment,difficulty,author_id) VALUES(%s,%s,%s,%s,%s,%s)',values)
                        elif kind=='statistics':
                            conn.execute("SELECT pg_advisory_xact_lock(hashtext('fitflow_statistics_import'))")
                            for line,row in rows:
                                allowed_user=conn.execute("SELECT 1 FROM users u JOIN roles r USING(role_id) WHERE u.user_id=%s AND u.is_active AND r.name='user'",(row['user_id'],)).fetchone()
                                if not allowed_user:
                                    problems.append((line,'Активный пользователь не найден.'))
                                    raise ValueError('Проверка пользователя не пройдена; импорт отменён.')
                                existing=conn.execute('SELECT 1 FROM workout_progress WHERE user_id=%s AND workout_id=%s',
                                    (row['user_id'],row['workout_id'])).fetchone()
                                if existing:
                                    problems.append((line,'Выполнение уже записано.'))
                                    raise ValueError('Найдены повторные результаты; импорт отменён.')
                                done=conn.execute('SELECT complete_workout(%s,%s) AS done',(row['user_id'],row['workout_id'])).fetchone()['done']
                                if not done:
                                    problems.append((line,'Нет доступа к тренировке или исчерпан лимит.'))
                                    raise ValueError('Проверка доступа не пройдена; импорт отменён.')
                                conn.execute('UPDATE workout_progress SET completed_at=%s WHERE user_id=%s AND workout_id=%s',
                                    (row['completed_at'],row['user_id'],row['workout_id']))
                        else:
                            values=[(r['statement_date'],r['amount'],r['purpose'] or None) for _,r in rows]
                            with conn.cursor() as cur:
                                cur.executemany('INSERT INTO bank_statement_lines(statement_date,amount,purpose) VALUES(%s,%s,%s)',values)
                            conn.execute('SELECT match_bank_statement()')
                    session.pop('pending_import',None)
                    path.unlink(missing_ok=True)
                    flash(f'Импортировано строк: {len(rows)}.', 'success')
                    return redirect(url_for('csv_import',kind=kind),code=303)
                except (ValueError,OSError,DatabaseError) as error:
                    g.audit_failed=True
                    flash(str(error) if isinstance(error,ValueError) else 'Импорт отменён: проверь данные и повторы.', 'error')
            else:
                abort(400)
        unmatched=[]
        if kind=='statements':
            with db() as conn:
                unmatched=conn.execute('''SELECT statement_date,amount,purpose,match_status FROM bank_statement_lines
                    WHERE match_status<>'matched' ORDER BY line_id DESC LIMIT 50''').fetchall()
        return render_template('csv_import.html',kind=kind,headers=IMPORT_HEADERS[kind],rows=rows[:10],
                               count=len(rows),problems=problems,preview=preview,unmatched=unmatched)

    @app.route('/trainer/equipment',methods=['GET','POST'])
    def trainer_equipment():
        if not require_trainer(): return redirect(url_for('login'),code=303)
        if request.method=='POST':
            raw=request.form.get('id','')
            if raw and (not raw.isascii() or not raw.isdigit() or len(raw)>9): abort(400)
            ident=int(raw) if raw else None
            action=request.form.get('action','save')
            if action=='archive':
                if not ident: abort(400)
                with db() as conn:
                    result=conn.execute('UPDATE equipment_items SET archived=true WHERE equipment_id=%s AND author_id=%s RETURNING equipment_id', (ident,g.user['user_id'])).fetchone()
                    if not result: abort(404)
                flash('Тренажёр перенесён в архив.','success')
                return redirect(url_for('trainer_equipment'),code=303)
            if action!='save': abort(400)
            name=request.form.get('name','').strip(); purpose=request.form.get('purpose','').strip()
            muscles=request.form.get('muscles','').strip(); instructions=request.form.get('instructions','').strip()
            unit=request.form.get('unit','kg'); raw_load=request.form.get('max_load','').strip()
            try:
                load=money(raw_load) if raw_load else None
                if not (1<=len(name)<=100 and 1<=len(purpose)<=3000 and 1<=len(muscles)<=200 and 1<=len(instructions)<=3000 and unit in ('kg','lb') and (load is None or load>0)):
                    raise ValueError('Проверь данные тренажёра.')
                photo=request.files.get('photo'); uploaded=store_photo(photo) if photo and photo.filename else None
            except ValueError as error:
                flash(str(error),'error'); return redirect(url_for('trainer_equipment'),code=303)
            try:
                with db() as conn:
                    if ident:
                        current=conn.execute('SELECT photo FROM equipment_items WHERE equipment_id=%s AND author_id=%s FOR UPDATE',(ident,g.user['user_id'])).fetchone()
                        if not current: abort(404)
                        conn.execute('''UPDATE equipment_items SET name=%s,purpose=%s,muscle_groups=%s,max_load=%s,
                            load_unit=%s,instructions=%s,photo=COALESCE(%s,photo) WHERE equipment_id=%s AND author_id=%s''',
                            (name,purpose,muscles,load,unit,instructions,uploaded,ident,g.user['user_id']))
                    else:
                        conn.execute('''INSERT INTO equipment_items(author_id,name,purpose,muscle_groups,max_load,load_unit,instructions,photo)
                            VALUES(%s,%s,%s,%s,%s,%s,%s,%s)''',(g.user['user_id'],name,purpose,muscles,load,unit,instructions,uploaded))
            except Exception:
                if uploaded: (WORKOUT_MEDIA_ROOT/uploaded).unlink(missing_ok=True)
                raise
            if ident and uploaded and current['photo'] and Path(current['photo']).name==current['photo']:
                (WORKOUT_MEDIA_ROOT/current['photo']).unlink(missing_ok=True)
            flash('Тренажёр сохранён.','success')
            return redirect(url_for('trainer_equipment'),code=303)
        raw=request.args.get('edit','')
        if raw and (not raw.isascii() or not raw.isdigit() or len(raw)>9): abort(400)
        with db() as conn:
            items=conn.execute('SELECT * FROM equipment_items ORDER BY archived,name,equipment_id').fetchall()
        selected=next((x for x in items if x['equipment_id']==int(raw) and x['author_id']==g.user['user_id']),None) if raw else None
        if raw and not selected: abort(404)
        return render_template('trainer_equipment.html',items=items,selected=selected)

    @app.get('/equipment/<int:equipment_id>/photo')
    def equipment_photo(equipment_id):
        with db() as conn:
            item=conn.execute('SELECT photo FROM equipment_items WHERE equipment_id=%s',(equipment_id,)).fetchone()
            if not item or not item['photo'] or Path(item['photo']).name!=item['photo']: abort(404)
            permitted=bool(g.user and g.user['role'] in ('trainer','admin'))
            if not permitted:
                courses=conn.execute('''SELECT DISTINCT c.* FROM courses c JOIN workouts w USING(course_id)
                    JOIN workout_exercises we USING(workout_id) JOIN exercises e USING(exercise_id)
                    WHERE c.is_published AND e.equipment_id=%s''',(equipment_id,)).fetchall()
                permitted=any(can_view_program(conn,course) for course in courses)
            if not permitted: abort(403)
        return send_from_directory(WORKOUT_MEDIA_ROOT,item['photo'],mimetype='image/png')

    def selected_equipment(conn, current_id=None):
        raw=request.form.get('equipment_id','').strip()
        if not raw: return None,None
        if not raw.isascii() or not raw.isdigit() or len(raw)>9: abort(400)
        item=conn.execute('SELECT equipment_id,name FROM equipment_items WHERE equipment_id=%s AND (NOT archived OR equipment_id=%s)',(int(raw),current_id)).fetchone()
        if not item: abort(400)
        return item['equipment_id'],item['name']

    @app.route('/trainer', methods=['GET','POST'])
    def trainer_home():
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        if request.method == 'POST':
            title = request.form.get('title','').strip()
            level = request.form.get('level','beginner')
            access = request.form.get('access_level','free')
            if not 1 <= len(title) <= 150 or level not in ('beginner','intermediate','advanced') or access not in ('free','premium'):
                flash('Проверь название и параметры курса.', 'error')
            else:
                with db() as conn:
                    course = conn.execute('''INSERT INTO courses(author_id,course_code,title,level,access_level,is_published)
                        VALUES(%s,%s,%s,%s,%s,FALSE) RETURNING course_id''',
                        (g.user['user_id'],'TR-' + uuid4().hex[:12].upper(),title,level,access)).fetchone()
                return redirect(url_for('trainer_course',course_id=course['course_id']),code=303)
        with db() as conn:
            courses = conn.execute('''SELECT course_id,title,is_published,access_level FROM courses
                WHERE author_id=%s ORDER BY course_id DESC''', (g.user['user_id'],)).fetchall()
            exercises = conn.execute('''SELECT exercise_id,name,muscle_group FROM exercises
                WHERE author_id=%s ORDER BY name''',(g.user['user_id'],)).fetchall()
            equipment_list=conn.execute('SELECT equipment_id,name FROM equipment_items WHERE NOT archived ORDER BY name').fetchall()
        return render_template('trainer_home.html',courses=courses,exercises=exercises,equipment_list=equipment_list)

    @app.post('/trainer/exercises')
    def trainer_add_exercise():
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        name=request.form.get('name','').strip()
        group=request.form.get('muscle_group','').strip()
        technique=request.form.get('technique','').strip()
        equipment=request.form.get('equipment','').strip()
        difficulty=request.form.get('difficulty','easy')
        if not (1<=len(name)<=100 and 1<=len(group)<=50 and technique and len(technique)<=3000 and len(equipment)<=100 and difficulty in ('easy','medium','hard')):
            flash('Проверь данные упражнения.', 'error')
        else:
            with db() as conn:
                equipment_id,equipment_name=selected_equipment(conn)
                conn.execute('''INSERT INTO exercises(name,muscle_group,technique,equipment,difficulty,author_id,equipment_id)
                    VALUES(%s,%s,%s,%s,%s,%s,%s)''', (name,group,technique,equipment_name or equipment or None,difficulty,g.user['user_id'],equipment_id))
            flash('Упражнение создано.', 'success')
        return redirect(url_for('trainer_home'),code=303)

    @app.route('/trainer/exercises/<int:exercise_id>', methods=['GET','POST'])
    def trainer_edit_exercise(exercise_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        with db() as conn:
            exercise=conn.execute('SELECT * FROM exercises WHERE exercise_id=%s AND author_id=%s',
                                  (exercise_id,g.user['user_id'])).fetchone()
            if not exercise:
                abort(404)
        if request.method == 'POST':
            name=request.form.get('name','').strip(); group=request.form.get('muscle_group','').strip()
            technique=request.form.get('technique','').strip(); equipment=request.form.get('equipment','').strip()
            difficulty=request.form.get('difficulty','')
            if not (1<=len(name)<=100 and 1<=len(group)<=50 and technique and len(technique)<=3000 and len(equipment)<=100 and difficulty in ('easy','medium','hard')):
                flash('Проверь данные упражнения.', 'error')
            else:
                try:
                    with db() as conn:
                        equipment_id,equipment_name=selected_equipment(conn,exercise['equipment_id'])
                        conn.execute('''UPDATE exercises SET name=%s,muscle_group=%s,technique=%s,equipment=%s,difficulty=%s,equipment_id=%s
                            WHERE exercise_id=%s AND author_id=%s''',(name,group,technique,equipment_name or equipment or None,difficulty,equipment_id,exercise_id,g.user['user_id']))
                except errors.RaiseException:
                    flash('Упражнению бесплатного курса нельзя назначить оборудование.', 'error')
                else:
                    flash('Упражнение сохранено.', 'success')
                    return redirect(url_for('trainer_home'),code=303)
        with db() as conn:
            equipment_list=conn.execute('SELECT equipment_id,name FROM equipment_items WHERE NOT archived OR equipment_id=%s ORDER BY name',(exercise['equipment_id'],)).fetchall()
        return render_template('trainer_exercise.html',exercise=exercise,equipment_list=equipment_list)

    @app.post('/trainer/exercises/<int:exercise_id>/delete')
    def trainer_delete_exercise(exercise_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        try:
            with db() as conn:
                deleted=conn.execute('DELETE FROM exercises WHERE exercise_id=%s AND author_id=%s RETURNING exercise_id',
                                     (exercise_id,g.user['user_id'])).fetchone()
                if not deleted:
                    abort(404)
        except errors.ForeignKeyViolation:
            flash('Нельзя удалить упражнение, которое используется в тренировке.', 'error')
        else:
            flash('Упражнение удалено.', 'success')
        return redirect(url_for('trainer_home'),code=303)

    @app.route('/trainer/courses/<int:course_id>', methods=['GET','POST'])
    def trainer_course(course_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        with db() as conn:
            course = conn.execute('SELECT * FROM courses WHERE course_id=%s AND author_id=%s',
                                  (course_id,g.user['user_id'])).fetchone()
            if not course:
                abort(404)
            if request.method == 'POST':
                title=request.form.get('title','').strip()
                goal=request.form.get('goal','').strip()
                description=request.form.get('description','').strip()
                access=request.form.get('access_level','')
                level=request.form.get('level','')
                threshold=request.form.get('threshold','')
                attempts=request.form.get('attempts','')
                if not (1<=len(title)<=150 and len(goal)<=100 and len(description)<=3000 and
                        access in ('free','premium') and level in ('beginner','intermediate','advanced') and
                        len(threshold)<=3 and threshold.isascii() and threshold.isdigit() and 0<=int(threshold)<=100 and
                        len(attempts)<=3 and attempts.isascii() and attempts.isdigit() and 1<=int(attempts)<=100):
                    flash('Проверь параметры курса.', 'error')
                else:
                    try:
                        conn.execute('''UPDATE courses SET title=%s,goal=%s,description=%s,level=%s,access_level=%s,
                            passing_threshold_pct=%s,max_attempts=%s,is_published=%s WHERE course_id=%s AND author_id=%s''',
                            (title,goal or None,description or None,level,access,int(threshold),int(attempts),
                             request.form.get('is_published')=='yes',course_id,g.user['user_id']))
                    except errors.RaiseException:
                        flash('В бесплатном курсе нельзя использовать оборудование.', 'error')
                    else:
                        flash('Курс сохранён.', 'success')
                    return redirect(url_for('trainer_course',course_id=course_id),code=303)
            workouts = conn.execute('SELECT * FROM workouts WHERE course_id=%s ORDER BY position',(course_id,)).fetchall()
            exercises = conn.execute('SELECT exercise_id,name,equipment FROM exercises ORDER BY name').fetchall()
            details = conn.execute('''SELECT we.workout_id,we.exercise_id,e.name,we.sets,we.reps,we.rest_seconds
                FROM workout_exercises we JOIN exercises e USING(exercise_id) JOIN workouts w USING(workout_id)
                WHERE w.course_id=%s ORDER BY we.position''',(course_id,)).fetchall()
            progress = conn.execute('''SELECT count(*) AS completed, (SELECT count(*) FROM certificates WHERE course_id=%s) AS certificates
                FROM workout_progress wp JOIN workouts w USING(workout_id) WHERE w.course_id=%s''',(course_id,course_id)).fetchone()
        return render_template('trainer_course.html',course=course,workouts=workouts,exercises=exercises,details=details,progress=progress)

    @app.post('/trainer/courses/<int:course_id>/workouts')
    def trainer_add_workout(course_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        title=request.form.get('title','').strip()
        if not 1<=len(title)<=150:
            flash('Укажи название тренировки.', 'error')
            return redirect(url_for('trainer_course',course_id=course_id),code=303)
        with db() as conn:
            owner=conn.execute('SELECT course_id FROM courses WHERE course_id=%s AND author_id=%s FOR UPDATE',
                               (course_id,g.user['user_id'])).fetchone()
            if not owner:
                abort(404)
            pos=conn.execute('SELECT COALESCE(max(position),0)+1 AS pos FROM workouts WHERE course_id=%s',(course_id,)).fetchone()['pos']
            conn.execute('INSERT INTO workouts(course_id,title,day_number,position) VALUES(%s,%s,%s,%s)',(course_id,title,pos,pos))
        flash('Тренировка добавлена.', 'success')
        return redirect(url_for('trainer_course',course_id=course_id),code=303)

    @app.post('/trainer/workouts/<int:workout_id>/exercises')
    def trainer_add_workout_exercise(workout_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        fields=[request.form.get(k,'') for k in ('exercise_id','sets','reps','rest_seconds')]
        if not all(v.isascii() and v.isdigit() and len(v)<=6 for v in fields):
            abort(400)
        exercise_id,sets,reps,rest=map(int,fields)
        if not (exercise_id>0 and 1<=sets<=100 and 1<=reps<=10000 and 0<=rest<=3600):
            abort(400)
        try:
            with db() as conn:
                workout=conn.execute('''SELECT w.course_id FROM workouts w JOIN courses c USING(course_id)
                    WHERE w.workout_id=%s AND c.author_id=%s FOR UPDATE OF w''',(workout_id,g.user['user_id'])).fetchone()
                if not workout:
                    abort(404)
                pos=conn.execute('SELECT COALESCE(max(position),0)+1 AS pos FROM workout_exercises WHERE workout_id=%s',(workout_id,)).fetchone()['pos']
                conn.execute('''INSERT INTO workout_exercises(workout_id,exercise_id,sets,reps,rest_seconds,position)
                    VALUES(%s,%s,%s,%s,%s,%s)''',(workout_id,exercise_id,sets,reps,rest,pos))
        except (errors.RaiseException,errors.UniqueViolation,errors.ForeignKeyViolation):
            flash('Упражнение нельзя добавить: проверь оборудование и повторы.', 'error')
        else:
            flash('Упражнение добавлено.', 'success')
        return redirect(url_for('trainer_course',course_id=workout['course_id']),code=303)

    @app.post('/trainer/workouts/<int:workout_id>/rename')
    def trainer_rename_workout(workout_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        title=request.form.get('title','').strip()
        if not 1<=len(title)<=150:
            abort(400)
        with db() as conn:
            row=conn.execute('''UPDATE workouts w SET title=%s FROM courses c
                WHERE w.workout_id=%s AND w.course_id=c.course_id AND c.author_id=%s RETURNING w.course_id''',
                (title,workout_id,g.user['user_id'])).fetchone()
        if not row:
            abort(404)
        flash('Тренировка сохранена.', 'success')
        return redirect(url_for('trainer_course',course_id=row['course_id']),code=303)

    @app.post('/trainer/workouts/<int:workout_id>/exercises/<int:exercise_id>/remove')
    def trainer_remove_exercise(workout_id,exercise_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        with db() as conn:
            row=conn.execute('''SELECT w.course_id FROM workouts w JOIN courses c USING(course_id)
                WHERE w.workout_id=%s AND c.author_id=%s''',(workout_id,g.user['user_id'])).fetchone()
            if not row:
                abort(404)
            removed=conn.execute('DELETE FROM workout_exercises WHERE workout_id=%s AND exercise_id=%s RETURNING exercise_id',
                                 (workout_id,exercise_id)).fetchone()
            if not removed:
                abort(404)
        flash('Упражнение удалено из тренировки.', 'success')
        return redirect(url_for('trainer_course',course_id=row['course_id']),code=303)

    @app.post('/trainer/workouts/<int:workout_id>/delete')
    def trainer_delete_workout(workout_id):
        if not require_trainer():
            return redirect(url_for('login'),code=303)
        try:
            with db() as conn:
                row=conn.execute('''DELETE FROM workouts w USING courses c WHERE w.workout_id=%s
                    AND w.course_id=c.course_id AND c.author_id=%s RETURNING w.course_id''',
                    (workout_id,g.user['user_id'])).fetchone()
                if not row:
                    abort(404)
        except errors.ForeignKeyViolation:
            flash('Сначала удали прикреплённые материалы тренировки.', 'error')
            return redirect(url_for('trainer_home'),code=303)
        flash('Тренировка удалена.', 'success')
        return redirect(url_for('trainer_course',course_id=row['course_id']),code=303)

    @app.get("/")
    def home():
        raw_filters=g.user.get('saved_filters') if g.user else None
        saved=raw_filters.get('catalog',{}) if isinstance(raw_filters,dict) else {}
        if not isinstance(saved,dict): saved={}
        default_query=saved.get('q','') if isinstance(saved.get('q',''),str) else ''
        default_level=saved.get('level','') if isinstance(saved.get('level',''),str) else ''
        query=request.args.get('q',default_query).strip()[:100]
        level=request.args.get('level',default_level)
        if level not in ('','beginner','intermediate','advanced'): level=''
        access=request.args.get('access','')
        if access not in ('','free','premium'): access=''
        sort=request.args.get('sort','default')
        if sort not in ('default','title','newest'): sort='default'
        raw_page=request.args.get('page','1')
        page=int(raw_page) if raw_page.isascii() and raw_page.isdigit() and len(raw_page)<=5 and int(raw_page)>0 else 1
        size=g.user.get('page_size',50) if g.user else 50
        with db() as conn:
            courses = conn.execute(
                """SELECT c.*, ARRAY(
                       SELECT first_seen.name FROM (
                           SELECT DISTINCT ON (e.exercise_id) e.name, w.position AS workout_position,
                                  we.position AS exercise_position
                           FROM workouts w JOIN workout_exercises we USING (workout_id)
                           JOIN exercises e USING (exercise_id)
                           WHERE w.course_id = c.course_id
                           ORDER BY e.exercise_id, w.position, we.position
                       ) first_seen ORDER BY workout_position, exercise_position
                       LIMIT 4
                   ) AS exercise_names
                   FROM courses c WHERE c.is_published
                     AND (%s OR c.course_code = ANY(%s))
                     AND (%s='' OR strpos(lower(c.title||' '||coalesce(c.goal,'')),lower(%s))>0)
                     AND (%s='' OR c.level=%s) AND (%s='' OR c.access_level=%s)
                   ORDER BY CASE WHEN %s='title' THEN c.title END,
                            CASE WHEN %s='newest' THEN c.created_at END DESC,c.course_id
                   LIMIT %s OFFSET %s"""
                , (g.user is not None, list(GUEST_VISIBLE_COURSE_CODES),query,query,level,level,access,access,sort,sort,size+1,(page-1)*size)).fetchall()
        more=len(courses)>size
        return render_template("home.html", courses=courses[:size],filters={'q':query,'level':level,'access':access,'sort':sort},page=page,more=more)

    @app.get("/courses/<int:course_id>")
    def course(course_id):
        with db() as conn:
            current = conn.execute(
                "SELECT * FROM courses WHERE is_published AND course_id = %s", (course_id,)
            ).fetchone()
            if current is None:
                abort(404)
            if not g.user and current['course_code'] not in GUEST_VISIBLE_COURSE_CODES:
                return redirect(url_for('login', next_course=course_id), code=303)
            entitled = can_view_program(conn, current)
            rows = conn.execute(
                """SELECT w.workout_id, w.title, w.day_number, e.exercise_id, e.name, e.technique, COALESCE(eq.name,e.equipment) AS equipment,
                          eq.equipment_id,eq.purpose AS equipment_purpose,eq.muscle_groups AS equipment_muscles,eq.max_load,eq.load_unit,eq.instructions AS equipment_instructions,eq.photo AS equipment_photo,
                          we.sets, we.reps, we.rest_seconds
                   FROM workouts w LEFT JOIN workout_exercises we USING (workout_id)
                   LEFT JOIN exercises e USING (exercise_id)
                   LEFT JOIN equipment_items eq ON eq.equipment_id=e.equipment_id
                   WHERE w.course_id = %s ORDER BY w.position, we.position""",
                (course_id,),
            ).fetchall() if entitled else []
            materials = conn.execute('''SELECT video_id,workout_id,title,video_url,cover_image
                FROM blog_videos WHERE course_id=%s AND workout_id IS NOT NULL ORDER BY video_id''',
                (course_id,)).fetchall() if entitled else []
            workout_ids=list({row['workout_id'] for row in rows})
            ratings=conn.execute('''SELECT workout_id,avg(score) AS average,count(*) AS count,
                max(score) FILTER (WHERE user_id=%s) AS mine FROM workout_ratings
                WHERE workout_id=ANY(%s) GROUP BY workout_id''',(g.user['user_id'] if g.user else None,workout_ids)).fetchall() if workout_ids else []
            completed=conn.execute('''SELECT workout_id FROM workout_progress WHERE user_id=%s AND workout_id=ANY(%s)''',(g.user['user_id'],workout_ids)).fetchall() if g.user and workout_ids else []
            sessions=conn.execute('''SELECT s.workout_id,es.exercise_id,es.started_at,es.finished_at,es.actual_sets,es.actual_reps,es.weight_kg
                FROM workout_sessions s JOIN exercise_sessions es USING(session_id)
                WHERE s.user_id=%s AND s.workout_id=ANY(%s) ORDER BY es.started_at DESC''',(g.user['user_id'],workout_ids)).fetchall() if g.user and workout_ids else []
        rating_map={item['workout_id']:item for item in ratings}
        completed_ids={item['workout_id'] for item in completed}
        exercise_results={}
        for item in sessions: exercise_results.setdefault((item['workout_id'],item['exercise_id']),item)
        minimum=request.args.get('rating_min','')
        ordering=request.args.get('rating_sort','')
        if minimum not in ('','1','2','3','4','5') or ordering not in ('','rating'): abort(400)
        workouts = {}
        for row in rows:
            workout = workouts.setdefault(row["workout_id"], {
                "workout_id": row["workout_id"], "title": row["title"], "day_number": row["day_number"], "exercises": [],
            })
            if row["name"] is not None:
                row['result']=exercise_results.get((row['workout_id'],row.get('exercise_id')))
                workout["exercises"].append(row)
        for item in materials:
            if item['workout_id'] in workouts:
                workouts[item['workout_id']].setdefault('materials', []).append(item)
        for workout in workouts.values():
            workout['rating']=rating_map.get(workout['workout_id'])
            workout['can_rate']=workout['workout_id'] in completed_ids
        displayed=list(workouts.values())
        if minimum: displayed=[w for w in displayed if w['rating'] and w['rating']['average']>=int(minimum)]
        if ordering=='rating': displayed.sort(key=lambda w:float(w['rating']['average']) if w['rating'] else -1,reverse=True)
        return render_template("course.html", course=current, workouts=displayed, entitled=entitled, rating_min=minimum, rating_sort=ordering)

    @app.post('/workouts/<int:workout_id>/rating')
    def rate_workout(workout_id):
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role']!='user': abort(403)
        raw=request.form.get('score','')
        if raw not in ('1','2','3','4','5'): abort(400)
        with db() as conn:
            course=conn.execute('''SELECT c.* FROM courses c JOIN workouts w USING(course_id)
                WHERE w.workout_id=%s AND c.is_published''',(workout_id,)).fetchone()
            if not course: abort(404)
            if not can_view_program(conn,course): abort(403)
            if not conn.execute('SELECT 1 FROM workout_progress WHERE workout_id=%s AND user_id=%s',(workout_id,g.user['user_id'])).fetchone(): abort(403)
            conn.execute('''INSERT INTO workout_ratings(workout_id,user_id,score) VALUES(%s,%s,%s)
                ON CONFLICT(workout_id,user_id) DO UPDATE SET score=EXCLUDED.score,updated_at=now()''',(workout_id,g.user['user_id'],int(raw)))
        flash('Оценка тренировки сохранена.','success')
        return redirect(url_for('course',course_id=course['course_id']),code=303)

    @app.post('/workouts/<int:workout_id>/start')
    def start_workout(workout_id):
        if not g.user:
            return redirect(url_for('login'), code=303)
        if g.user['role'] != 'user':
            abort(403)
        with db() as conn:
            workout = conn.execute('''SELECT c.* FROM workouts w JOIN courses c USING(course_id)
                WHERE w.workout_id=%s AND c.is_published''', (workout_id,)).fetchone()
            if not workout:
                abort(404)
            allowed = conn.execute('SELECT check_workout_access(%s,%s) AS allowed',
                                   (g.user['user_id'],workout_id)).fetchone()['allowed']
            if allowed:
                created=conn.execute('''INSERT INTO workout_sessions(user_id,workout_id) VALUES(%s,%s)
                    ON CONFLICT(user_id,workout_id) WHERE finished_at IS NULL DO NOTHING RETURNING session_id''',(g.user['user_id'],workout_id)).fetchone()
                if not created: g.skip_audit=True
        if not allowed:
            g.audit_failed=True
            flash('Нет доступа: исчерпан лимит тренировок или нужна оплаченная подписка.', 'error')
        else:
            started = set(session.get('started_workouts', []))
            started.add(workout_id)
            session['started_workouts'] = sorted(started)
            flash('Тренировка начата. После выполнения отметь её завершение.', 'success')
        return redirect(url_for('course', course_id=workout['course_id']), code=303)

    @app.post('/workouts/<int:workout_id>/complete')
    def finish_workout(workout_id):
        if not g.user:
            return redirect(url_for('login'), code=303)
        if g.user['role'] != 'user':
            abort(403)
        with db() as conn:
            workout = conn.execute('''SELECT c.course_id FROM workouts w JOIN courses c USING(course_id)
                WHERE w.workout_id=%s AND c.is_published''', (workout_id,)).fetchone()
            if not workout:
                abort(404)
            if workout_id not in session.get('started_workouts', []):
                g.audit_failed=True
                flash('Сначала начни тренировку.', 'error')
            else:
                feeling=request.form.get('wellbeing','')
                comment=request.form.get('comment','').strip()
                if (feeling and feeling not in ('1','2','3','4','5')) or len(comment)>1000: abort(400)
                session_row=conn.execute('SELECT session_id FROM workout_sessions WHERE user_id=%s AND workout_id=%s AND finished_at IS NULL FOR UPDATE',(g.user['user_id'],workout_id)).fetchone()
                if not session_row:
                    g.audit_failed=True
                    flash('Сначала начни тренировку.','error')
                    return redirect(url_for('course',course_id=workout['course_id']),code=303)
                active=conn.execute('''SELECT EXISTS(SELECT 1 FROM exercise_sessions e JOIN workout_sessions s USING(session_id)
                    WHERE s.user_id=%s AND s.workout_id=%s AND s.finished_at IS NULL AND e.finished_at IS NULL) AS active''',(g.user['user_id'],workout_id)).fetchone()['active']
                if active:
                    g.audit_failed=True
                    flash('Сначала заверши начатые упражнения.','error')
                    return redirect(url_for('course',course_id=workout['course_id']),code=303)
                completed = conn.execute('SELECT complete_workout(%s,%s) AS done',
                                         (g.user['user_id'],workout_id)).fetchone()['done']
                if not completed: g.audit_failed=True
                if completed:
                    conn.execute('''UPDATE workout_sessions SET finished_at=now(),wellbeing=%s,comment=%s
                        WHERE user_id=%s AND workout_id=%s AND finished_at IS NULL''',
                        (int(feeling) if feeling else None,comment or None,g.user['user_id'],workout_id))
                session['started_workouts'] = [i for i in session.get('started_workouts', []) if i != workout_id]
                flash('Тренировка завершена.' if completed else 'Доступ к тренировке недоступен.',
                      'success' if completed else 'error')
        return redirect(url_for('course', course_id=workout['course_id']), code=303)

    @app.post('/workouts/<int:workout_id>/exercises/<int:exercise_id>/<action>')
    def exercise_timer(workout_id,exercise_id,action):
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role']!='user': abort(403)
        if action not in ('start','finish'): abort(404)
        with db() as conn:
            workout=conn.execute('''SELECT c.course_id FROM workouts w JOIN courses c USING(course_id)
                JOIN workout_exercises we USING(workout_id) WHERE w.workout_id=%s AND we.exercise_id=%s AND c.is_published''',(workout_id,exercise_id)).fetchone()
            if not workout: abort(404)
            if not conn.execute('SELECT check_workout_access(%s,%s) AS allowed',(g.user['user_id'],workout_id)).fetchone()['allowed']: abort(403)
            active=conn.execute('SELECT session_id FROM workout_sessions WHERE user_id=%s AND workout_id=%s AND finished_at IS NULL FOR UPDATE',(g.user['user_id'],workout_id)).fetchone()
            if not active: abort(409)
            if action=='start':
                created=conn.execute('''INSERT INTO exercise_sessions(session_id,exercise_id) VALUES(%s,%s)
                    ON CONFLICT(session_id,exercise_id) WHERE finished_at IS NULL DO NOTHING RETURNING exercise_session_id''',(active['session_id'],exercise_id)).fetchone()
                if not created: g.skip_audit=True
            else:
                sets=request.form.get('sets',''); reps=request.form.get('reps',''); raw_weight=request.form.get('weight','').strip()
                if not (sets.isascii() and sets.isdigit() and reps.isascii() and reps.isdigit() and 1<=int(sets)<=10000 and 1<=int(reps)<=10000): abort(400)
                try:
                    weight=money(raw_weight) if raw_weight else None
                    if weight is not None and weight>10000: abort(400)
                except ValueError: abort(400)
                result=conn.execute('''UPDATE exercise_sessions SET finished_at=now(),actual_sets=%s,actual_reps=%s,weight_kg=%s
                    WHERE session_id=%s AND exercise_id=%s AND finished_at IS NULL RETURNING exercise_session_id''',(int(sets),int(reps),weight,active['session_id'],exercise_id)).fetchone()
                if not result: abort(409)
        return redirect(url_for('course',course_id=workout['course_id']),code=303)

    @app.get('/history')
    def workout_history():
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role']!='user': abort(403)
        with db() as conn:
            entries=conn.execute('''SELECT s.*,w.title,c.title AS course_title,
                extract(epoch FROM (s.finished_at-s.started_at))::integer AS seconds
                FROM workout_sessions s JOIN workouts w USING(workout_id) JOIN courses c USING(course_id)
                WHERE s.user_id=%s AND s.finished_at IS NOT NULL ORDER BY s.finished_at DESC LIMIT 200''',(g.user['user_id'],)).fetchall()
        return render_template('workout_history.html',entries=entries,details=None)

    @app.get('/history/<int:session_id>')
    def workout_history_detail(session_id):
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role']!='user': abort(403)
        with db() as conn:
            entry=conn.execute('''SELECT s.*,w.title,c.title AS course_title,
                extract(epoch FROM (s.finished_at-s.started_at))::integer AS seconds
                FROM workout_sessions s JOIN workouts w USING(workout_id) JOIN courses c USING(course_id)
                WHERE s.session_id=%s AND s.user_id=%s AND s.finished_at IS NOT NULL''',(session_id,g.user['user_id'])).fetchone()
            if not entry: abort(404)
            details=conn.execute('''SELECT e.name,es.*,extract(epoch FROM (es.finished_at-es.started_at))::integer AS seconds
                FROM exercise_sessions es JOIN exercises e USING(exercise_id)
                WHERE es.session_id=%s AND es.finished_at IS NOT NULL ORDER BY es.started_at''',(session_id,)).fetchall()
        return render_template('workout_history.html',entries=[entry],details=details)

    @app.route('/courses/<int:course_id>/test', methods=['GET', 'POST'])
    def final_test(course_id):
        if not g.user:
            return redirect(url_for('login'), code=303)
        if g.user['role'] != 'user':
            abort(403)
        with db() as conn:
            course = conn.execute('SELECT * FROM courses WHERE course_id=%s AND is_published', (course_id,)).fetchone()
            if not course:
                abort(404)
            if not can_view_program(conn, course):
                abort(403)
            eligible = conn.execute('SELECT final_test_eligibility(%s,%s) AS eligible',
                                    (g.user['user_id'],course_id)).fetchone()['eligible']
            if not eligible:
                g.audit_failed=True
                flash('Тест недоступен: выполни не менее 80% тренировок и проверь число попыток.', 'error')
                return redirect(url_for('course',course_id=course_id), code=303)
            if request.method == 'POST':
                answers = [request.form.get(f'q{i}', '') for i in range(len(FINAL_QUESTIONS))]
                if any(answer not in ('0', '1') for answer in answers):
                    g.audit_failed=True
                    flash('Ответь на все вопросы.', 'error')
                else:
                    score = round(100 * sum(int(answer) == question[2]
                                            for answer,question in zip(answers,FINAL_QUESTIONS)) / len(FINAL_QUESTIONS))
                    try:
                        passed = conn.execute('SELECT submit_test_attempt(%s,%s,%s) AS passed',
                            (g.user['user_id'],course_id,score)).fetchone()['passed']
                    except errors.RaiseException:
                        g.audit_failed=True
                        flash('Тест больше недоступен.', 'error')
                    else:
                        flash(f'Результат: {score}%. ' + ('Тест сдан, сертификат выдан.' if passed else 'Тест не сдан.'),
                              'success' if passed else 'error')
                        return redirect(url_for('certificates' if passed else 'course', **({} if passed else {'course_id':course_id})), code=303)
        return render_template('final_test.html', course=course,
                               questions=[(text, choices) for text,choices,_ in FINAL_QUESTIONS])

    @app.get('/certificates')
    def certificates():
        if not g.user:
            return redirect(url_for('login'), code=303)
        if g.user['role'] != 'user':
            abort(403)
        with db() as conn:
            records = conn.execute('''SELECT k.number,k.status,k.issued_at,c.title FROM certificates k
                JOIN courses c USING(course_id) WHERE k.user_id=%s ORDER BY k.issued_at DESC''',
                (g.user['user_id'],)).fetchall()
        return render_template('certificates.html', records=records)

    @app.route('/certificates/verify', methods=['GET'])
    def verify_certificate():
        number = request.args.get('number', '').strip()
        result = None
        if number:
            with db() as conn:
                result = conn.execute('SELECT * FROM verify_certificate(%s)', (number,)).fetchone()
        return render_template('verify_certificate.html', number=number, result=result)

    @app.get('/courses/<int:course_id>/clips/<path:filename>')
    def exercise_clip(course_id, filename):
        # mp4 из media/ не публикуются Flask как /static/.
        if filename not in {item[1] for item in EXERCISE_VIDEOS.values() if item[0] == 'local'}:
            abort(404)
        with db() as conn:
            current = conn.execute('SELECT * FROM courses WHERE course_id=%s AND is_published',
                                   (course_id,)).fetchone()
            if not current:
                abort(404)
            if not g.user and current['course_code'] not in GUEST_VISIBLE_COURSE_CODES:
                return redirect(url_for('login', next_course=course_id), code=303)
            if not can_view_program(conn, current):
                abort(403)
            names = conn.execute('''SELECT DISTINCT e.name, w.workout_id FROM exercises e
                JOIN workout_exercises we USING (exercise_id)
                JOIN workouts w USING (workout_id)
                WHERE w.course_id=%s''', (course_id,)).fetchall()
            candidates = [item for item in names if EXERCISE_VIDEOS.get(item['name'], (None, None))[1] == filename]
            if not candidates:
                abort(404)
            reviewer = bool(g.user and (g.user['role']=='admin' or
                (g.user['role']=='trainer' and g.user['user_id']==current['author_id'])))
            if g.user and not reviewer and not any(item['workout_id'] in session.get('started_workouts', []) and
                    conn.execute('SELECT check_workout_access(%s,%s) AS allowed',
                                 (g.user['user_id'],item['workout_id'])).fetchone()['allowed']
                    for item in candidates):
                abort(403)
        return send_from_directory(LOCAL_VIDEO_DIRECTORY, filename, mimetype='video/mp4')

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("home"))
        email = request.form.get("email", "").strip().lower()
        if request.method == "POST":
            with db() as conn:
                user = conn.execute(
                    "SELECT user_id, password_hash FROM users WHERE email_hmac = %s AND is_active", (personal_cipher.email_digest(email),)
                ).fetchone()
            valid = verify_password(
                user["password_hash"] if user else DUMMY_PASSWORD_HASH, request.form.get("password", "")
            )
            if user and valid:
                if needs_upgrade(user['password_hash']):
                    with db() as conn:
                        conn.execute('UPDATE users SET password_hash=%s WHERE user_id=%s AND password_hash=%s',
                                     (hash_password(request.form.get('password', '')), user['user_id'], user['password_hash']))
                session.clear()
                session["user_id"] = user["user_id"]
                next_course = request.form.get('next_course', '')
                if next_course.isdecimal() and 0 < int(next_course) < 2147483648:
                    return redirect(url_for('course', course_id=int(next_course)))
                destinations = {"plans": "plans"}
                return redirect(url_for(destinations.get(request.form.get("continue_to"), "home")))
            return render_template("login.html", email=email, error="Неверная почта или пароль."), 401
        return render_template("login.html", email=email)

    @app.route('/register', methods=['GET', 'POST'])
    def register():
        if g.user:
            return redirect(url_for('home'))
        values = {"full_name": "", "email": ""}
        errors_map = {}
        if request.method == 'POST':
            values['full_name'] = request.form.get('full_name', '').strip()
            values['email'] = request.form.get('email', '').strip().lower()
            password = request.form.get('password', '')
            confirmation = request.form.get('confirm_password', '')
            if not 2 <= len(values['full_name']) <= 100:
                errors_map['full_name'] = 'Имя должно содержать от 2 до 100 символов.'
            if len(values['email']) > 100 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', values['email']):
                errors_map['email'] = 'Введите действительный адрес электронной почты.'
            if not (8 <= len(password) <= 128 and any(c.isalpha() for c in password)
                    and any(c.isdigit() for c in password)):
                errors_map['password'] = 'Пароль: 8–128 символов, минимум одна буква и одна цифра.'
            if confirmation != password:
                errors_map['confirm_password'] = 'Пароли не совпадают.'
            if request.form.get('pd_consent') != 'yes':
                errors_map['pd_consent'] = 'Для регистрации требуется согласие на обработку данных.'
            if not errors_map:
                try:
                    with db() as conn:
                        user = conn.execute('''INSERT INTO users
                            (role_id, email, email_hmac, password_hash, full_name, pd_consent)
                            SELECT role_id, %s, %s, %s, %s, TRUE FROM roles WHERE name='user'
                            RETURNING user_id''',
                            (personal_cipher.encrypt(values['email']),personal_cipher.email_digest(values['email']),hash_password(password),personal_cipher.encrypt(values['full_name']))).fetchone()
                        if not user:
                            raise RuntimeError('Не найдена роль пользователя.')
                        conn.execute("INSERT INTO user_settings(user_id,theme) VALUES (%s,'dark') ON CONFLICT DO NOTHING",
                                     (user['user_id'],))
                except errors.UniqueViolation:
                    errors_map['email'] = 'Этот адрес уже зарегистрирован.'
                else:
                    session.clear()
                    session['user_id'] = user['user_id']
                    flash('Аккаунт создан. Добро пожаловать!', 'success')
                    return redirect(url_for('home', _anchor='courses'), code=303)
        return render_template('register.html', values=values, errors=errors_map), 422 if errors_map else 200

    @app.post('/activity')
    def activity():
        if not g.user or g.api_token_scopes is not None:
            abort(401)
        key=session.get('activity_session')
        if not key:
            key=str(uuid4())
            session['activity_session']=key
        try:
            key=str(uuid4()) if len(key)>36 else str(__import__('uuid').UUID(key))
        except (ValueError,TypeError,AttributeError):
            abort(400)
        with db() as conn:
            row=conn.execute('''INSERT INTO user_activity_sessions(session_id,user_id,last_activity)
                VALUES(%s,%s,now()) ON CONFLICT(session_id) DO UPDATE SET last_activity=now()
                WHERE user_activity_sessions.user_id=EXCLUDED.user_id AND user_activity_sessions.ended_at IS NULL
                RETURNING session_id''',(key,g.user['user_id'])).fetchone()
            if not row: abort(403)
            conn.execute('INSERT INTO user_activity_days(user_id,activity_date) VALUES(%s,CURRENT_DATE) ON CONFLICT DO NOTHING',(g.user['user_id'],))
        return '',204

    @app.post("/logout")
    def logout():
        key=session.get('activity_session')
        if key and g.user:
            with db() as conn:
                conn.execute('UPDATE user_activity_sessions SET ended_at=now() WHERE session_id=%s AND user_id=%s AND ended_at IS NULL', (key,g.user['user_id']))
        session.clear()
        return redirect(url_for("home"))

    @app.get("/subscription")
    def plans():
        with db() as conn:
            tariffs = conn.execute("SELECT * FROM subscription_plans ORDER BY price, plan_id").fetchall()
            personal = []
            if g.user:
                personal = conn.execute(
                    """SELECT p.name, p.price, s.subscription_number, s.start_date, s.end_date, s.status,
                              s.pause_start,s.pause_end,
                              (s.status='paused' AND s.pause_end IS NOT NULL AND CURRENT_DATE<s.pause_end OR
                               s.pause_start IS NOT NULL AND CURRENT_DATE>=s.pause_start AND CURRENT_DATE<s.pause_end) AS is_paused
                       FROM subscriptions s JOIN subscription_plans p USING (plan_id)
                       WHERE s.user_id = %s AND s.status IN ('active','paused')
                         AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
                         AND (p.price=0 OR s.payment_status='paid')
                       ORDER BY p.price DESC, s.end_date DESC LIMIT 1""",
                    (g.user["user_id"],),
                ).fetchall()
        active = personal[0] if personal else None
        available = [plan for plan in tariffs if not active or (active['price'] == 0 and plan['price'] > 0)]
        return render_template("plans.html", plans=available, active=active)

    @app.post('/subscription/renew')
    def renew_my_subscription():
        if not g.user: return redirect(url_for('login',continue_to='plans'),code=303)
        if g.user['role']!='user': abort(403)
        with db() as conn:
            active=conn.execute('SELECT subscription_id,plan_id FROM active_subscriptions WHERE user_id=%s ORDER BY end_date DESC LIMIT 1',(g.user['user_id'],)).fetchone()
        if not active:
            flash('Для продления нужна действующая платная подписка.','error')
            return redirect(url_for('plans'),code=303)
        session['pending_plan']=active['plan_id']
        session['pending_renewal']=active['subscription_id']
        session['pending_renewal_token']=uuid4().hex
        return redirect(url_for('checkout'),code=303)

    @app.post('/subscription/pause')
    def pause_my_subscription():
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role'] != 'user': abort(403)
        try:
            start=date.fromisoformat(request.form.get('pause_start',''))
            end=date.fromisoformat(request.form.get('pause_end',''))
            with db() as conn:
                subscription=conn.execute('''SELECT s.subscription_id FROM subscriptions s JOIN subscription_plans p USING(plan_id)
                    WHERE s.user_id=%s AND s.status='active' AND s.payment_status='paid' AND p.price>0
                    AND CURRENT_DATE BETWEEN s.start_date AND s.end_date FOR UPDATE OF s''',(g.user['user_id'],)).fetchone()
                if not subscription: raise ValueError('Активная оплаченная подписка не найдена.')
                conn.execute("SELECT pause_subscription(%s,%s,%s,'Пауза пользователем')",(subscription['subscription_id'],start,end))
        except ValueError as error:
            flash(str(error) if str(error) else 'Проверь даты паузы.','error')
        except errors.RaiseException:
            flash('Проверь даты: пауза не должна пересекаться с действующей.','error')
        else:
            flash('Пауза подписки сохранена.','success')
        return redirect(url_for('plans'),code=303)

    @app.post('/subscription/refund')
    def refund_my_subscription():
        if not g.user: return redirect(url_for('login'),code=303)
        if g.user['role'] != 'user': abort(403)
        reason=request.form.get('reason','').strip()
        if not 1<=len(reason)<=200:
            flash('Укажи причину возврата.','error')
            return redirect(url_for('plans'),code=303)
        try:
            with db() as conn:
                payment=conn.execute('''SELECT p.payment_id FROM payments p JOIN subscriptions s USING(subscription_id)
                    WHERE s.user_id=%s AND s.status IN ('active','paused') AND s.payment_status='paid'
                    AND p.type='payment' AND p.status='succeeded' ORDER BY p.payment_id DESC LIMIT 1''',(g.user['user_id'],)).fetchone()
                if not payment: raise ValueError('Оплаченная подписка не найдена.')
                conn.execute('SELECT refund_payment(%s,%s)',(payment['payment_id'],reason))
        except (ValueError,errors.RaiseException):
            flash('Возврат недоступен или уже выполнен.','error')
        else:
            flash('Демонстрационный возврат оформлен.','success')
        return redirect(url_for('plans'),code=303)

    @app.post("/subscription/<int:plan_id>")
    def subscribe(plan_id):
        if not g.user:
            return redirect(url_for("login", continue_to="plans"), code=303)
        if g.user['role'] != 'user':
            abort(403)
        with db() as conn:
            plan = conn.execute('SELECT * FROM subscription_plans WHERE plan_id=%s', (plan_id,)).fetchone()
            active = conn.execute('''SELECT p.price, s.payment_status FROM subscriptions s JOIN subscription_plans p USING(plan_id)
                WHERE s.user_id=%s AND s.status='active' AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
                ORDER BY p.price DESC LIMIT 1''', (g.user['user_id'],)).fetchone()
        if not plan:
            abort(404)
        if active and ((active['price'] > 0 and active['payment_status'] == 'paid') or (active['price'] == 0 and plan['price'] == 0)):
            flash('Подписка уже оформлена.', 'error')
            return redirect(url_for('plans'), code=303)
        session.pop('pending_renewal',None)
        session.pop('pending_renewal_token',None)
        session['pending_plan'] = plan_id
        return redirect(url_for('checkout'), code=303)

    @app.route('/checkout', methods=['GET', 'POST'])
    def checkout():
        if not g.user:
            return redirect(url_for('login', continue_to='plans'), code=303)
        if g.user['role'] != 'user':
            abort(403)
        plan_id = session.get('pending_plan')
        if not plan_id:
            return redirect(url_for('plans'))
        with db() as conn:
            selected = conn.execute('SELECT * FROM subscription_plans WHERE plan_id=%s', (plan_id,)).fetchone()
        if not selected:
            session.pop('pending_plan', None)
            return redirect(url_for('plans'))
        if request.method == 'GET':
            return render_template('checkout.html', plan=selected)
        try:
            with db() as conn:
                conn.execute('SELECT user_id FROM users WHERE user_id=%s FOR UPDATE', (g.user['user_id'],))
                plan = conn.execute(
                    "SELECT duration_days, price FROM subscription_plans WHERE plan_id = %s", (plan_id,)
                ).fetchone()
                if not plan:
                    abort(404)
                renewal=session.get('pending_renewal')
                if renewal:
                    renewal_token=session.get('pending_renewal_token','')
                    if not re.fullmatch(r'[0-9a-f]{32}',renewal_token) or conn.execute('SELECT 1 FROM payments WHERE external_code=%s',(renewal_token,)).fetchone():
                        session.pop('pending_plan',None); session.pop('pending_renewal',None); session.pop('pending_renewal_token',None)
                        flash('Продление уже оформлено или недоступно.','error')
                        return redirect(url_for('plans'),code=303)
                    current=conn.execute('SELECT subscription_id FROM active_subscriptions WHERE subscription_id=%s AND user_id=%s AND plan_id=%s',
                        (renewal,g.user['user_id'],plan_id)).fetchone()
                    if not current:
                        session.pop('pending_plan',None); session.pop('pending_renewal',None)
                        flash('Подписка больше недоступна для продления.','error')
                        return redirect(url_for('plans'),code=303)
                    last=conn.execute('''SELECT max(end_date) AS last_end FROM subscriptions
                        WHERE user_id=%s AND status IN ('active','paused') AND end_date>=CURRENT_DATE''',(g.user['user_id'],)).fetchone()['last_end']
                    renewed=conn.execute("SELECT activate_subscription(%s,%s,'sbp',%s::date+1) AS id",(g.user['user_id'],plan_id,last)).fetchone()['id']
                    conn.execute("UPDATE payments SET external_code=%s WHERE subscription_id=%s AND type='payment'",(renewal_token,renewed))
                else:
                    active = conn.execute('''SELECT s.subscription_id,p.price,s.payment_status FROM subscriptions s
                        JOIN subscription_plans p USING(plan_id) WHERE s.user_id=%s AND s.status='active'
                        AND CURRENT_DATE BETWEEN s.start_date AND s.end_date ORDER BY p.price DESC LIMIT 1''',
                        (g.user['user_id'],)).fetchone()
                    if active:
                        if (active['price'] > 0 and active['payment_status'] == 'paid') or (active['price'] == 0 and plan['price'] == 0):
                            session.pop('pending_plan', None)
                            flash('Подписка уже оформлена.', 'error')
                            return redirect(url_for('plans'), code=303)
                        conn.execute("UPDATE subscriptions SET status='cancelled' WHERE subscription_id=%s", (active['subscription_id'],))
                    conn.execute("SELECT activate_subscription(%s, %s, 'sbp')", (g.user['user_id'], plan_id))
        except errors.ExclusionViolation:
            flash("У тебя уже есть подписка на этот период.", "error")
        else:
            flash("Продление оформлено." if session.get('pending_renewal') else "Подписка оформлена.", "success")
        session.pop('pending_renewal',None)
        session.pop('pending_renewal_token',None)
        session.pop('pending_plan', None)
        return redirect(url_for("profile"), code=303)

    @app.route('/profile', methods=['GET', 'POST'])
    def profile():
        if not g.user:
            return redirect(url_for('login'), code=303)
        user_id = g.user['user_id']
        if request.method == 'POST':
            name = request.form.get('full_name', '').strip()
            email = request.form.get('email', '').strip().lower()
            phone = request.form.get('phone', '').strip()
            birthday = request.form.get('birth_date', '').strip()
            current = request.form.get('current_password', '')
            new_password = request.form.get('new_password', '')
            try:
                parsed_date = date.fromisoformat(birthday) if birthday else None
                if not name or len(name) > 100 or len(email) > 100 or '@' not in email or len(phone) > 30 or (parsed_date and parsed_date > date.today()):
                    raise ValueError()
                with db() as conn:
                    existing = conn.execute('SELECT email, password_hash FROM users WHERE user_id=%s', (user_id,)).fetchone()
                    if (new_password or email != existing['email']) and not verify_password(existing['password_hash'], current):
                        raise ValueError('Для смены почты или пароля укажи текущий пароль.')
                    if new_password and len(new_password) < 8:
                        raise ValueError('Новый пароль должен содержать не менее 8 символов.')
                    conn.execute('UPDATE users SET full_name=%s, email=%s, email_hmac=%s, phone=%s, birth_date=%s WHERE user_id=%s',
                                 (personal_cipher.encrypt(name),personal_cipher.encrypt(email),personal_cipher.email_digest(email),personal_cipher.encrypt(phone or None),parsed_date,user_id))
                    if new_password:
                        conn.execute('UPDATE users SET password_hash=%s WHERE user_id=%s', (hash_password(new_password), user_id))
                flash('Профиль сохранён.', 'success')
                return redirect(url_for('profile'), code=303)
            except (ValueError, errors.CheckViolation, errors.UniqueViolation) as error:
                flash(str(error) if isinstance(error, ValueError) and str(error) else 'Проверь данные профиля: почту, дату рождения и телефон.', 'error')
        with db() as conn:
            person = conn.execute('SELECT full_name,email,phone,birth_date FROM users WHERE user_id=%s', (user_id,)).fetchone()
            subscription = conn.execute('''SELECT p.name,s.start_date,s.end_date FROM subscriptions s
                JOIN subscription_plans p USING(plan_id) WHERE s.user_id=%s AND s.status='active'
                AND CURRENT_DATE BETWEEN s.start_date AND s.end_date
                AND (p.price=0 OR s.payment_status='paid')
                AND NOT (s.pause_start IS NOT NULL AND CURRENT_DATE >= s.pause_start AND CURRENT_DATE < s.pause_end)
                ORDER BY s.end_date DESC LIMIT 1''', (user_id,)).fetchone()
        age = None
        if person['birth_date']:
            born = person['birth_date']; today = date.today()
            age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
        return render_template('profile.html', person=person, subscription=subscription, age=age)

    @app.route('/settings',methods=['GET','POST'])
    def settings():
        if not g.user:
            return redirect(url_for('login'),code=303)
        defaults={'theme':'dark','language':'ru','date_format':'DD.MM.YYYY','currency':'RUB',
                  'decimal_sep':',','units':'kg','page_size':50,'saved_filters':{}}
        with db() as conn:
            current=conn.execute('SELECT * FROM user_settings WHERE user_id=%s',(g.user['user_id'],)).fetchone()
        current=current or defaults
        if request.method=='POST':
            values={key:request.form.get(key,'') for key in ('theme','language','date_format','currency','decimal_sep','units','page_size')}
            search=request.form.get('default_search','').strip()
            level=request.form.get('default_level','')
            valid=(values['theme'] in ('dark','light') and values['language'] in ('ru','en') and
                values['date_format'] in ('DD.MM.YYYY','YYYY-MM-DD') and values['currency'] in ('RUB','USD','EUR') and
                values['decimal_sep'] in (',','.') and values['units'] in ('kg','lb') and
                values['page_size'].isascii() and values['page_size'].isdigit() and len(values['page_size'])<=3 and
                10<=int(values['page_size'])<=200 and len(search)<=100 and level in ('','beginner','intermediate','advanced'))
            if not valid:
                flash('Проверь настройки.', 'error')
            else:
                filters=dict(current['saved_filters']) if isinstance(current.get('saved_filters'),dict) else {}
                filters['catalog']={'q':search,'level':level}
                with db() as conn:
                    conn.execute('''INSERT INTO user_settings(user_id,theme,language,date_format,currency,decimal_sep,units,page_size,saved_filters)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(user_id) DO UPDATE SET
                        theme=excluded.theme,language=excluded.language,date_format=excluded.date_format,currency=excluded.currency,
                        decimal_sep=excluded.decimal_sep,units=excluded.units,page_size=excluded.page_size,saved_filters=excluded.saved_filters''',
                        (g.user['user_id'],values['theme'],values['language'],values['date_format'],values['currency'],
                         values['decimal_sep'],values['units'],int(values['page_size']),Jsonb(filters)))
                flash('Настройки сохранены.', 'success')
                return redirect(url_for('settings'),code=303)
        saved=current.get('saved_filters')
        filters=saved.get('catalog',{}) if isinstance(saved,dict) else {}
        return render_template('settings.html',settings=current,filters=filters if isinstance(filters,dict) else {})

    @app.route("/admin/videos", methods=['GET','POST'])
    def admin_videos():
        if not g.user:
            return redirect(url_for("login"), code=303)
        if g.user["role"] != "admin":
            abort(403)
        if request.method == 'POST':
            abort(403)
        with db() as conn:
            materials = conn.execute('''SELECT b.video_id,b.title,w.title AS workout_title,c.title AS course_title
                FROM blog_videos b JOIN workouts w ON w.workout_id=b.workout_id
                JOIN courses c ON c.course_id=w.course_id ORDER BY b.video_id DESC''').fetchall()
        return render_template('admin_media.html', materials=materials)

    @app.post('/admin/videos/<int:media_id>/delete')
    def admin_delete_media(media_id):
        if not g.user:
            return redirect(url_for('login'),code=303)
        if g.user['role'] != 'admin':
            abort(403)
        reason = request.form.get('reason','').strip()
        if not 1 <= len(reason) <= 200:
            flash('Укажи причину удаления.', 'error')
            return redirect(url_for('admin_videos'),code=303)
        with db() as conn:
            conn.execute("SELECT set_config('app.reason',%s,true)", (reason,))
            record = conn.execute('''DELETE FROM blog_videos WHERE video_id=%s AND workout_id IS NOT NULL
                RETURNING video_url,cover_image''', (media_id,)).fetchone()
        if not record:
            abort(404)
        for name in (record['video_url'],record['cover_image']):
            if name and Path(name).name == name:
                (WORKOUT_MEDIA_ROOT / name).unlink(missing_ok=True)
        flash('Материал удалён.', 'success')
        return redirect(url_for('admin_videos'),code=303)

    @app.errorhandler(OperationalError)
    def database_unavailable(error):
        # Не раскрываем адрес, пароль, SQL или внутренний текст исключения клиенту.
        app.logger.error('Database unavailable correlation=%s', getattr(g, 'correlation_id', ''))
        message = 'База данных временно недоступна. Повторите запрос после восстановления подключения.'
        if request.path.startswith('/api/v1/'):
            return jsonify({'error': message}), 503
        return render_template('error.html', code=503, message=message), 503

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def error_page(error):
        message = {400: "Форма устарела. Открой страницу заново.", 403: "Доступ к этому разделу запрещён.",
                   404: "Такой страницы нет."}[error.code]
        if request.path.startswith('/api/v1/'):
            return jsonify({'error':message}), error.code
        return render_template("error.html", code=error.code, message=message), error.code

    return app


if __name__ == "__main__":
    from database import load_local_db_password
    load_local_db_password()
    # Пароль PostgreSQL не сохраняется в файлах проекта.
    if not os.environ.get("PGPASSWORD") and not conninfo_to_dict(database_url()).get("password") and sys.stdin.isatty():
        os.environ["PGPASSWORD"] = getpass("Пароль PostgreSQL: ")
    try:
        with connect(database_url()):
            pass
        initialize(database_url())
    except (OperationalError, errors.InsufficientPrivilege, RuntimeError) as error:
        raise SystemExit(f"Подключение PostgreSQL: {str(error).splitlines()[0]}") from None
    create_app().run(host="0.0.0.0" if os.environ.get("RAILWAY_ENVIRONMENT") else "127.0.0.1", port=int(os.environ.get("PORT", "5000")))

