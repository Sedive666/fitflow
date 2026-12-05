def test_authentication_audit_and_admin_export(client,csrf,db,login):
    client.get('/login')
    failed=client.post('/login',data={'email':'nobody@example.test','password':'wrong-secret','csrf_token':csrf()})
    assert failed.status_code==401
    assert login('member@fitflow.local','FitFlowUser-2026').status_code==302
    assert client.get('/admin/audit').status_code==403
    client.get('/')
    client.post('/logout',data={'csrf_token':csrf()})
    with db() as conn:
        events=conn.execute("SELECT action,role_snapshot,old_values,new_values FROM audit_log WHERE table_name IN ('login','logout') ORDER BY audit_id DESC LIMIT 3").fetchall()
        assert {event['action'] for event in events}=={'LOGIN','LOGOUT','FAILED'}
        assert all(event['old_values'] is None and event['new_values'] is None for event in events)
        assert any(event['role_snapshot']=='user' for event in events)
        conn.execute("INSERT INTO audit_log(table_name,record_id,action) VALUES('=HARMFUL',0,'UPDATE')")
    login('admin@fitflow.local','FitFlowAdmin-2026')
    page=client.get('/admin/audit?action=LOGIN&role=user')
    assert page.status_code==200 and 'LOGIN' in page.get_data(as_text=True)
    csv=client.get('/admin/audit?format=csv').get_data(as_text=True)
    assert "'=HARMFUL" in csv and 'wrong-secret' not in csv
    assert client.get('/admin/audit?start=bad').status_code==400