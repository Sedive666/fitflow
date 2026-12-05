from pathlib import Path
from backup_service import create_backup_app


def test_schedule_persists_and_validates(tmp_path):
    cfg={'TESTING': True, 'TOKEN':'x'*32, 'BACKUP_DIR':str(tmp_path)}
    app=create_backup_app(cfg); client=app.test_client(); headers={'Authorization':'Bearer '+'x'*32}
    assert client.get('/schedule').status_code == 401
    initial=client.get('/schedule', headers=headers).json
    assert initial['interval_days']==3 and initial['overdue'] is True
    assert client.post('/schedule', headers=headers, json={'interval_days':0}).status_code==400
    assert client.post('/schedule', headers=headers, json={'interval_days':7}).json['interval_days']==7
    assert create_backup_app(cfg).test_client().get('/schedule',headers=headers).json['interval_days']==7


def test_scheduled_backup_is_real_and_not_duplicated(tmp_path, pg_case):
    url,_=pg_case
    app=create_backup_app({'TESTING':True,'TOKEN':'x'*32,'BACKUP_DIR':str(tmp_path),
                           'DATABASE_URL':url,'PG_BIN':r'C:\Program Files\PostgreSQL\16\bin'})
    assert app.run_scheduled_once() is True
    assert app.run_scheduled_once() is False
    dumps=list(tmp_path.glob('*.dump'))
    assert len(dumps)==1 and dumps[0].stat().st_size>100
    headers={'Authorization':'Bearer '+'x'*32}
    status=app.test_client().get('/schedule',headers=headers).json
    assert status['overdue'] is False and status['next_due']>status['last_success']

def test_parallel_schedulers_do_not_duplicate_backups(tmp_path, pg_case):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    url,_=pg_case
    config={'TESTING':True,'TOKEN':'x'*32,'BACKUP_DIR':str(tmp_path),
            'DATABASE_URL':url,'PG_BIN':r'C:\Program Files\PostgreSQL\16\bin'}
    apps=[create_backup_app(config),create_backup_app(config)]
    barrier=Barrier(2)
    def run(app):
        barrier.wait()
        return app.run_scheduled_once()
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(run,apps))
    assert sorted(result)==[False,True]
    assert len(list(tmp_path.glob('*.dump')))==1

def test_admin_sees_schedule_and_backup_metadata(client, login, monkeypatch):
    import io, json
    import urllib.request
    monkeypatch.setenv('FITFLOW_BACKUP_TOKEN','x'*32)
    def fake_open(req,timeout):
        if req.full_url.endswith('/backups/details'):
            data={'details':[{'name':'fitflow-20261203T100000Z-123456789abc.dump','size':1024,'created':1796292000}]}
        else:
            data={'interval_days':3,'last_success':1796292000,'next_due':1796551200,'overdue':True}
        return io.BytesIO(json.dumps(data).encode())
    monkeypatch.setattr(urllib.request,'urlopen',fake_open)
    login('admin@fitflow.local','FitFlowAdmin-2026')
    page=client.get('/admin/backups')
    assert page.status_code==200
    html=page.get_data(as_text=True)
    assert 'Резервная копия устарела' in html and '1024 байт' in html
    assert 'Следующая:' in html and 'interval_days' in html

def test_automatic_backup_writes_database_audit(tmp_path,pg_case):
    from database import connect
    url,schema=pg_case
    app=create_backup_app({'TESTING':True,'TOKEN':'x'*32,'BACKUP_DIR':str(tmp_path),
                           'DATABASE_URL':url,'AUDIT_SCHEMA':schema,'PG_BIN':r'C:\Program Files\PostgreSQL\16\bin'})
    assert app.run_scheduled_once() is True
    with connect(url,schema) as conn:
        event=conn.execute("SELECT action,role_snapshot FROM audit_log WHERE table_name='backup_service' ORDER BY audit_id DESC LIMIT 1").fetchone()
        assert event and event['action']=='BACKUP' and event['role_snapshot'] is None