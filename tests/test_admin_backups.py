def test_backup_page_restricted_to_admin(client,login,monkeypatch):
    monkeypatch.delenv('FITFLOW_BACKUP_TOKEN',raising=False)
    assert client.get('/admin/backups').status_code==303
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/admin/backups').status_code==403
    with client.session_transaction() as state:
        state.clear()
    login('admin@fitflow.local','FitFlowAdmin-2026')
    page=client.get('/admin/backups')
    assert page.status_code==200
    assert 'FITFLOW_BACKUP_TOKEN' in page.get_data(as_text=True)
