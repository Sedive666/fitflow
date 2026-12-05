from query_monitor import QueryMonitor, MonitoredConnection


def test_monitor_persists_threshold_and_excludes_query_parameters(tmp_path):
    path=tmp_path/'monitor.json'; monitor=QueryMonitor(path)
    assert monitor.threshold==500
    monitor.set_threshold(25)
    monitor.record('SELECT private-secret',0.040)
    again=QueryMonitor(path)
    assert again.threshold==25 and len(again.history)==1
    assert 'private-secret' not in path.with_suffix('.jsonl').read_text(encoding='utf-8')


def test_slow_query_is_recorded_and_admin_can_set_threshold(app,client,db,login,csrf):
    login('admin@fitflow.local','FitFlowAdmin-2026')
    client.get('/admin/system')
    result=client.post('/admin/system',data={'csrf_token':csrf(),'slow_ms':'10'})
    assert result.status_code==303
    assert app.query_monitor.threshold==10
    with db() as conn:
        wrapped=MonitoredConnection(conn,app.query_monitor)
        wrapped.execute('SELECT pg_sleep(0.04), %s',('private-secret',)).fetchone()
    page=client.get('/admin/system')
    assert page.status_code==200
    body=page.get_data(as_text=True)
    assert 'Превышено допустимое время выполнения запроса' in body
    assert 'private-secret' not in body
    assert 'Размер базы' in body and 'приблизительно' in body
    assert client.post('/admin/system',data={'csrf_token':csrf(),'slow_ms':'0'}).status_code==400

def test_cursor_batches_are_measured(db):
    monitor=QueryMonitor()
    with db() as conn:
        wrapped=MonitoredConnection(conn,monitor)
        wrapped.execute('CREATE TEMP TABLE monitor_batch_test(value integer)')
        before=monitor.snapshot()['total']
        with wrapped.cursor() as cur:
            cur.executemany('INSERT INTO monitor_batch_test(value) VALUES(%s)',[(1,),(2,)])
        assert monitor.snapshot()['total']==before+1
        assert wrapped.execute('SELECT count(*) AS n FROM monitor_batch_test').fetchone()['n']==2