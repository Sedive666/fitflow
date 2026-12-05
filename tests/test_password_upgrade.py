from conftest import email_hash, new_test_user
from uuid import uuid4
from werkzeug.security import generate_password_hash
from passwords import verify_password


def test_legacy_password_rehashed_after_successful_login(client, csrf, db):
    email = f'{uuid4().hex}@test.local'
    with db() as conn:
        new_test_user(conn,email,'Тест',generate_password_hash('Password123'),role='user')
    client.get('/login')
    assert client.post('/login', data={'csrf_token':csrf(),'email':email,'password':'Password123'}).status_code == 302
    with db() as conn:
        stored = conn.execute('SELECT password_hash FROM users WHERE email_hmac=%s', (email_hash(email),)).fetchone()['password_hash']
    assert stored.startswith('$argon2') and verify_password(stored,'Password123')
