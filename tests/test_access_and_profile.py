from conftest import email_hash
from database import MEMBER_EMAIL, MEMBER_PASSWORD, PREMIUM_EMAIL, PREMIUM_PASSWORD


def test_paid_course_requires_paid_subscription(client, login, db):
    with db() as conn:
        course_id = conn.execute("SELECT course_id FROM courses WHERE course_code='GYM-POWER'").fetchone()['course_id']
    path = f'/courses/{course_id}'
    guest = client.get(path).get_data(as_text=True)
    assert 'Программа доступна по платной подписке' in guest and 'Румынская тяга' not in guest
    login(MEMBER_EMAIL, MEMBER_PASSWORD)
    assert 'Программа доступна по платной подписке' in client.get(path).get_data(as_text=True)
    with client.session_transaction() as session:
        session.clear()
    login(PREMIUM_EMAIL, PREMIUM_PASSWORD)
    assert 'Румынская тяга' in client.get(path).get_data(as_text=True)


def test_email_change_requires_current_password(client, login, csrf, db):
    login(MEMBER_EMAIL, MEMBER_PASSWORD)
    client.get('/profile')
    data = {'csrf_token': csrf(), 'full_name': 'Пользователь', 'email': 'changed@example.com'}
    response = client.post('/profile', data=data)
    assert 'укажи текущий пароль' in response.get_data(as_text=True)
    with db() as conn:
        assert conn.execute('SELECT email FROM users WHERE email_hmac=%s', (email_hash(MEMBER_EMAIL),)).fetchone()
