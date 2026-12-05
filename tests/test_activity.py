from conftest import email_hash
def test_activity_requires_login_and_tracks_logout(client, login, csrf, db):
    client.get('/login')
    assert client.post('/activity',headers={'X-CSRF-Token':csrf()}).status_code==401
    login('member@fitflow.local','FitFlowUser-2026')
    client.get('/')
    assert client.post('/activity',headers={'X-CSRF-Token':csrf()}).status_code==204
    with client.session_transaction() as state:
        key=state['activity_session']
    with db() as conn:
        row=conn.execute('SELECT ended_at FROM user_activity_sessions WHERE session_id=%s',(key,)).fetchone()
        assert row and row['ended_at'] is None
    assert client.post('/logout',data={'csrf_token':csrf()}).status_code==302
    with db() as conn:
        assert conn.execute('SELECT ended_at FROM user_activity_sessions WHERE session_id=%s',(key,)).fetchone()['ended_at'] is not None


def test_two_devices_have_distinct_sessions(app,db):
    clients=[app.test_client(),app.test_client()]
    keys=[]
    for client in clients:
        client.get('/login')
        with client.session_transaction() as state: token=state['csrf_token']
        client.post('/login',data={'email':'member@fitflow.local','password':'FitFlowUser-2026','csrf_token':token})
        client.get('/')
        with client.session_transaction() as state: token=state['csrf_token']
        assert client.post('/activity',headers={'X-CSRF-Token':token}).status_code==204
        with client.session_transaction() as state: keys.append(state['activity_session'])
    assert keys[0] != keys[1]
    with clients[0].session_transaction() as state: token=state['csrf_token']
    clients[0].post('/logout',data={'csrf_token':token})
    with db() as conn:
        assert conn.execute('SELECT ended_at FROM user_activity_sessions WHERE session_id=%s',(keys[1],)).fetchone()['ended_at'] is None

def test_admin_statistics_and_combined_filters(client, login, csrf, db):
    assert client.get('/admin/users-statistics').status_code==303
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/admin/users-statistics').status_code==403
    client.get('/')
    assert client.post('/activity',headers={'X-CSRF-Token':csrf()}).status_code==204
    with client.session_transaction() as state: key=state['activity_session']
    with db() as conn:
        conn.execute("UPDATE user_activity_sessions SET last_activity=now()-interval '6 minutes' WHERE user_id=(SELECT user_id FROM users WHERE email_hmac=%s)", (email_hash('member@fitflow.local'),))
    with client.session_transaction() as state: state.clear()
    login('admin@fitflow.local','FitFlowAdmin-2026')
    result=client.get('/admin/users-statistics?role=user&online=no&subscription=no')
    assert result.status_code==200
    assert 'member@fitflow.local' in result.get_data(as_text=True)
    assert client.get('/admin/users-statistics?online=invalid').status_code==400
    assert client.get('/admin/users-statistics?start=bad').status_code==400