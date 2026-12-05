from conftest import new_test_user
from uuid import uuid4
from passwords import hash_password


def test_profile_change_records_actor_and_correlation(client, csrf, db):
    with db() as conn:
        user = new_test_user(conn,f'{uuid4().hex}@test.local','Имя',hash_password('Password123'),role='user')
    with client.session_transaction() as session:
        session['user_id'] = user['user_id']
    client.get('/profile')
    response = client.post('/profile', data={'csrf_token':csrf(),'email':user['email'],'full_name':'Другое имя'})
    correlation = response.headers['X-Correlation-ID']
    with db() as conn:
        record = conn.execute("""SELECT user_id,correlation_id FROM audit_log WHERE table_name='users'
            AND record_id=%s AND action='UPDATE' ORDER BY audit_id DESC LIMIT 1""", (user['user_id'],)).fetchone()
    assert record == {'user_id':user['user_id'], 'correlation_id':correlation}
