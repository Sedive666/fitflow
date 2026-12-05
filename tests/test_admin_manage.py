from conftest import email_hash
from uuid import uuid4


def test_admin_create_user_argon2_and_member_denied(client,login,csrf,db):
    login('admin@fitflow.local','FitFlowAdmin-2026');client.get('/admin/manage/users')
    with db() as conn:
        role=conn.execute("SELECT role_id FROM roles WHERE name='user'").fetchone()
    email=uuid4().hex+'@test.local'
    response=client.post('/admin/manage/users',data={'csrf_token':csrf(),'action':'save','full_name':'Проверка',
        'email':email,'role_id':role['role_id'],'is_active':'yes','password':'Password123'},follow_redirects=True)
    assert 'Изменение сохранено' in response.get_data(as_text=True)
    with db() as conn:
        assert conn.execute('SELECT password_hash FROM users WHERE email_hmac=%s', (email_hash(email),)).fetchone()['password_hash'].startswith('$argon2')
    with client.session_transaction() as state: state.clear()
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/admin/manage/users').status_code==403
