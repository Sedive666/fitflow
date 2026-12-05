from conftest import email_hash
"""Проверки изменения 8 курсов, регистрации, безопасных ссылок."""
from uuid import uuid4

import pytest
from passwords import verify_password as check_password_hash

from app import EXERCISE_VIDEOS
from database import MEMBER_EMAIL, MEMBER_PASSWORD, PREMIUM_EMAIL, PREMIUM_PASSWORD

NEW_FREE = {'FREE-ENERGY', 'FREE-CORE', 'FREE-LEGS'}
NEW_PAID = {'GYM-BACK', 'GYM-PROGRESS'}
ALL_NEW = NEW_FREE | NEW_PAID
OLD_FREE = {'FREE-START', 'MOVE-BETTER'}
OLD_PAID = {'GYM-POWER'}
GUEST_VISIBLE = OLD_FREE | OLD_PAID


def list_courses(db):
    with db() as conn:
        return conn.execute('''SELECT course_id, course_code,title,access_level,cover_image, description
            FROM courses WHERE is_published ORDER BY course_id''').fetchall()


def test_exact_course_counts_and_five_new(db):
    courses = list_courses(db)
    assert len(courses) == 8
    assert sum(c['access_level'] == 'free' for c in courses) == 5
    assert sum(c['access_level'] == 'premium' for c in courses) == 3
    assert ALL_NEW <= {c['course_code'] for c in courses}
    for c in courses:
        if c['course_code'] in ALL_NEW:
            assert c['description'] and len(c['description']) > 45
            assert c['cover_image'] and c['cover_image'].endswith('.webp')


def test_new_course_days_exercises_media_and_free_equipment(db):
    with db() as conn:
        rows = conn.execute('''SELECT c.course_code,c.access_level,w.position,w.title AS day_title,
            e.name,e.equipment,e.technique,we.sets,we.reps,we.rest_seconds
            FROM courses c JOIN workouts w USING (course_id)
            JOIN workout_exercises we USING (workout_id)
            JOIN exercises e USING (exercise_id)
            WHERE c.course_code = ANY(%s)
            ORDER BY c.course_code,w.position,we.position''', (list(ALL_NEW),)).fetchall()
    for code in ALL_NEW:
        group = [r for r in rows if r['course_code'] == code]
        assert {r['position'] for r in group} == {1, 2, 3}
        assert all(r['sets'] > 0 and r['reps'] > 0 and r['rest_seconds'] >= 0 and r['technique'] for r in group)
        assert all(r['name'] in EXERCISE_VIDEOS for r in group)
        assert all(len([r for r in group if r['position'] == i]) >= 3 for i in (1, 2, 3))
        if code in NEW_FREE:
            assert all(not r['equipment'] for r in group)


def test_guest_sees_original_three_courses_but_not_five_new(client, db):
    home = client.get('/').get_data(as_text=True)
    assert home.count('class="course-card"') == 3
    for c in list_courses(db):
        detail = client.get(f"/courses/{c['course_id']}", follow_redirects=False)
        if c['course_code'] in GUEST_VISIBLE:
            assert c['title'] in home
            assert detail.status_code == 200
            body = detail.get_data(as_text=True)
            if c['course_code'] in OLD_FREE:
                assert 'class="panel workout"' in body
            else:
                assert 'Программа доступна по платной подписке' in body
                assert 'class="panel workout"' not in body
        else:
            assert c['course_code'] in ALL_NEW
            assert c['title'] not in home
            assert detail.status_code == 303
            assert detail.headers['Location'].startswith('/login')
            assert 'Программа' not in detail.get_data(as_text=True)


def test_member_sees_all_free_but_not_paid_program(client, login, db):
    assert login(MEMBER_EMAIL, MEMBER_PASSWORD).status_code == 302
    home = client.get('/').get_data(as_text=True)
    assert home.count('class="course-card"') == 8
    for c in list_courses(db):
        body = client.get(f"/courses/{c['course_id']}").get_data(as_text=True)
        if c['access_level'] == 'free':
            assert 'class="panel workout"' in body
        else:
            assert 'Программа доступна по платной подписке' in body
            assert 'class="panel workout"' not in body


def test_paid_subscription_unlocks_paid_courses(client, login, db):
    assert login(PREMIUM_EMAIL, PREMIUM_PASSWORD).status_code == 302
    for c in list_courses(db):
        response = client.get(f"/courses/{c['course_id']}")
        assert response.status_code == 200
        assert 'class="panel workout"' in response.get_data(as_text=True)


def test_guest_and_member_cannot_fetch_premium_mp4(client, db, login, csrf):
    with db() as conn:
        course_id = conn.execute("SELECT course_id FROM courses WHERE course_code='GYM-BACK'").fetchone()['course_id']
    path = f'/courses/{course_id}/clips/lat-pull-down.mp4'
    assert client.get(path).status_code == 303
    assert login(MEMBER_EMAIL, MEMBER_PASSWORD).status_code == 302
    assert client.get(path).status_code == 403
    with client.session_transaction() as state:
        state.clear()
    assert login(PREMIUM_EMAIL, PREMIUM_PASSWORD).status_code == 302
    assert client.get(path).status_code == 403
    with db() as conn:
        workout = conn.execute('''SELECT w.workout_id FROM workouts w JOIN workout_exercises we USING(workout_id)
            JOIN exercises e USING(exercise_id) WHERE w.course_id=%s AND e.name='Тяга верхнего блока' LIMIT 1''', (course_id,)).fetchone()
    client.get(f'/courses/{course_id}')
    client.post(f"/workouts/{workout['workout_id']}/start", data={'csrf_token': csrf()})
    resource = client.get(path)
    assert resource.status_code == 200 and resource.mimetype == 'video/mp4'
    assert client.get('/static/videos/exercises/lat-pull-down.mp4').status_code == 404


def test_register_logs_in_and_password_is_hashed(client, csrf, db):
    email = f"new-{uuid4().hex}@example.test"
    client.get('/register')
    response = client.post('/register', data={
        'csrf_token': csrf(), 'full_name': 'Новый Пользователь', 'email': email,
        'password': 'ChangeMe12345', 'confirm_password': 'ChangeMe12345',
        'pd_consent': 'yes'}, follow_redirects=False)
    assert response.status_code == 303
    assert client.get('/profile').status_code == 200
    with db() as conn:
        row = conn.execute('SELECT u.password_hash,u.role_id,r.name\n            FROM users u JOIN roles r USING(role_id) WHERE u.email_hmac=%s', (email_hash(email),)).fetchone()
        settings = conn.execute('SELECT user_id FROM user_settings WHERE user_id = (SELECT user_id FROM users WHERE email_hmac=%s)', (email_hash(email),)).fetchone()
    assert row['name'] == 'user'
    assert row['password_hash'] != 'ChangeMe12345'
    assert check_password_hash(row['password_hash'],'ChangeMe12345')
    assert settings is not None


@pytest.mark.parametrize('bad,password,confirmation,expected',[('dup','Password123','Password123', 'уже зарегистрирован'),
    ('weak','short','short','Пароль'),('mismatch','Password123','something','не совпадают')])
def test_register_validation(client,csrf,bad,password,confirmation,expected):
    email = MEMBER_EMAIL if bad == 'dup' else f'{bad}-{uuid4().hex}@example.test'
    client.get('/register')
    response = client.post('/register',data={'csrf_token': csrf(), 'full_name':'Проверка',
          'email':email,'password':password,'confirm_password':confirmation,'pd_consent':'yes'})
    assert response.status_code == 422
    assert expected in response.get_data(as_text=True)


def test_migration_idempotent(db, pg_case):
    from database import initialize
    url, schema = pg_case
    with db() as conn:
        before = conn.execute('''SELECT count(*) AS total FROM courses''').fetchone()['total']
        progresses = conn.execute('SELECT count(*) AS total FROM workout_progress').fetchone()['total']
        subs = conn.execute('SELECT count(*) AS total FROM subscriptions').fetchone()['total']
        max_version = conn.execute('SELECT max(version) AS version FROM fitflow_demo_ready').fetchone()['version']
    from database import SCHEMA_VERSION
    assert max_version == SCHEMA_VERSION
    assert 'уже подготовлена' in initialize(url, schema)
    with db() as conn:
        assert conn.execute('SELECT count(*) AS total FROM courses').fetchone()['total'] == before
        assert conn.execute('SELECT count(*) AS total FROM workout_progress').fetchone()['total'] == progresses
        assert conn.execute('SELECT count(*) AS total FROM subscriptions').fetchone()['total'] == subs
