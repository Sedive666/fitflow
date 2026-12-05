from uuid import uuid4
from privacy import PersonalDataCipher


def test_encrypted_user_login_profile_and_normalized_uniqueness(client,db,login,csrf):
    cipher=PersonalDataCipher.from_environment()
    digest=cipher.email_digest('member@fitflow.local')
    with db() as conn:
        row=conn.execute('SELECT user_id,email,full_name,phone,password_hash FROM users WHERE email_hmac=%s',(digest,)).fetchone()
        assert row and row['email'].startswith('F1:') and row['full_name'].startswith('F1:')
        assert cipher.decrypt(row['email'])=='member@fitflow.local'
        assert 'member@fitflow.local' not in row['email'] and not row['password_hash'].startswith('F1:')
    assert login('MEMBER@FITFLOW.LOCAL','FitFlowUser-2026').status_code==302
    page=client.get('/profile'); assert page.status_code==200 and 'member@fitflow.local' in page.get_data(as_text=True)
    response=client.post('/profile',data={'csrf_token':csrf(),'full_name':'Проверка Шифрования','email':'member@fitflow.local','phone':'+79991234567'},follow_redirects=True)
    assert response.status_code==200 and 'Профиль сохранён' in response.get_data(as_text=True)
    with db() as conn:
        raw=conn.execute('SELECT email,full_name,phone FROM users WHERE email_hmac=%s',(digest,)).fetchone()
        assert all(raw[k].startswith('F1:') for k in ('email','full_name','phone'))
        assert cipher.decrypt(raw['phone'])=='+79991234567'
    with client.session_transaction() as state: state.clear()
    client.get('/register')
    duplicate=client.post('/register',data={'csrf_token':csrf(),'full_name':'Новый','email':'MEMBER@FITFLOW.LOCAL',
        'password':'Password123','confirm_password':'Password123','pd_consent':'yes'})
    assert duplicate.status_code==422