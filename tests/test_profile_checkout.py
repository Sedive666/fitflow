from conftest import decrypt_test_value
from conftest import email_hash
from database import MEMBER_EMAIL, MEMBER_PASSWORD, PREMIUM_EMAIL, PREMIUM_PASSWORD


def test_programs(client, db, login, csrf):
    with db() as conn:
        courses = conn.execute("SELECT course_id, course_code FROM courses WHERE course_code IN ('FREE-START','MOVE-BETTER','GYM-POWER')").fetchall()
    expected = {'FREE-START': 3, 'MOVE-BETTER': 3, 'GYM-POWER': 5}
    login(PREMIUM_EMAIL, PREMIUM_PASSWORD)
    for course in courses:
        client.get(f"/courses/{course['course_id']}")
        with db() as conn:
            workout = conn.execute('SELECT workout_id FROM workouts WHERE course_id=%s ORDER BY position LIMIT 1', (course['course_id'],)).fetchone()
        client.post(f"/workouts/{workout['workout_id']}/start", data={'csrf_token': csrf()})
        page = client.get(f"/courses/{course['course_id']}").get_data(as_text=True)
        assert page.count('class="panel workout"') == expected[course['course_code']]
        assert 'exercise-video' in page


def test_every_program_exercise_has_a_video(db):
    from pathlib import Path
    from app import EXERCISE_VIDEOS
    with db() as conn:
        exercises = conn.execute('''SELECT DISTINCT e.name FROM exercises e
            JOIN workout_exercises we USING(exercise_id) JOIN workouts w USING(workout_id)
            JOIN courses c USING(course_id) WHERE c.is_published''').fetchall()
    assert {e['name'] for e in exercises} <= EXERCISE_VIDEOS.keys()
    for clip in EXERCISE_VIDEOS.values():
        kind, identifier = clip[:2]
        if kind == 'local':
            assert (Path(__file__).resolve().parents[1] / 'media/exercises' / identifier).is_file()
        else:
            assert kind == 'youtube' and len(identifier) == 11


def test_profile_updates_and_checkout_requires_confirmation(client, login, csrf, db):
    login(MEMBER_EMAIL, MEMBER_PASSWORD)
    client.get('/profile')
    result = client.post('/profile', data={'csrf_token': csrf(), 'full_name': 'Тест Пользователь',
        'email': MEMBER_EMAIL, 'phone': '+79990001122', 'birth_date': '2000-01-01'}, follow_redirects=True)
    assert 'Профиль сохранён' in result.get_data(as_text=True)
    with db() as conn:
        user = conn.execute('SELECT phone, birth_date FROM users WHERE email_hmac=%s', (email_hash(MEMBER_EMAIL),)).fetchone()
        plan = conn.execute('SELECT plan_id FROM subscription_plans WHERE name=%s', ('Стандарт',)).fetchone()
        before = conn.execute("SELECT count(*) AS n FROM subscriptions WHERE subscription_number LIKE 'DEMO-%%'").fetchone()['n']
    assert decrypt_test_value(user['phone']) == '+79990001122' and str(user['birth_date']) == '2000-01-01'
    checkout = client.post(f"/subscription/{plan['plan_id']}", data={'csrf_token': csrf()}, follow_redirects=True)
    assert 'Rockstar Games' in checkout.get_data(as_text=True)
    with db() as conn:
        assert conn.execute("SELECT count(*) AS n FROM subscriptions WHERE subscription_number LIKE 'DEMO-%%'").fetchone()['n'] == before
