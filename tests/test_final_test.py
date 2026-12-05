from conftest import new_test_user
from uuid import uuid4
from werkzeug.security import generate_password_hash


def test_course_test_requires_progress_and_issues_certificate(client, csrf, db):
    with db() as conn:
        user = new_test_user(conn,f'{uuid4().hex}@test.local','Тестовый клиент',generate_password_hash('password123'),role='user')
        course = conn.execute("SELECT course_id FROM courses WHERE course_code='FREE-START'").fetchone()
    with client.session_transaction() as session:
        session['user_id'] = user['user_id']
    path = f"/courses/{course['course_id']}/test"
    assert client.get(path).status_code == 303
    with db() as conn:
        conn.execute('''INSERT INTO workout_progress(user_id,workout_id)
            SELECT %s,workout_id FROM workouts WHERE course_id=%s''', (user['user_id'],course['course_id']))
    assert client.get(path).status_code == 200
    response = client.post(path, data={'csrf_token': csrf(), 'q0':'1', 'q1':'0', 'q2':'0'}, follow_redirects=True)
    assert 'сертификат выдан' in response.get_data(as_text=True)
    with db() as conn:
        cert = conn.execute('SELECT number FROM certificates WHERE user_id=%s', (user['user_id'],)).fetchone()
        attempt = conn.execute('SELECT score_pct,is_passed FROM test_attempts WHERE user_id=%s', (user['user_id'],)).fetchone()
    assert attempt == {'score_pct':100, 'is_passed':True}
    assert 'Сертификат действителен' in client.get('/certificates/verify', query_string={'number':cert['number']}).get_data(as_text=True)
    assert client.get(path).status_code == 303
