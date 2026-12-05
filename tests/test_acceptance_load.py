from conftest import new_test_user, member_password_hash
"""Реальная HTTP-нагрузка на отдельной схеме fitflow_test.
Запуск: python -m pytest -q -s tests/test_acceptance_load.py
Не измеряет время входа: для оформления подписок заранее создаются независимые сессии.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from threading import Barrier, Thread
from time import perf_counter
from uuid import uuid4
import json
import math
from pathlib import Path

from werkzeug.serving import make_server
from app import create_app
from database import connect, database_url, test_schema as isolated_schema

REPORT = Path(__file__).resolve().parents[1] / 'reports' / 'load_results.json'


def parallel(port, count, make_request):
    start_gate = Barrier(count, timeout=60)
    def request(i):
        conn = HTTPConnection('127.0.0.1', port, timeout=120)
        try:
            method, path, body, headers = make_request(i)
            start_gate.wait()
            start = perf_counter()
            try:
                conn.request(method, path, body=body, headers=headers)
                response = conn.getresponse()
                response.read()
                return response.status, (perf_counter()-start)*1000
            except (OSError, HTTPException) as error:
                return type(error).__name__, (perf_counter()-start)*1000
        finally:
            conn.close()
    t0 = perf_counter()
    with ThreadPoolExecutor(max_workers=count) as pool:
        results = list(pool.map(request, range(count)))
    times = sorted(t for _,t in results)
    elapsed = perf_counter()-t0
    statuses = {str(code): sum(c==code for c,_ in results) for code,_ in results}
    return {'requests':count, 'statuses':statuses, 'elapsed_seconds':round(elapsed,3),
            'requests_per_second':round(count/elapsed,2), 'mean_ms':round(sum(times)/count,2),
            'p95_ms':round(times[math.ceil(count*.95)-1],2), 'max_ms':round(times[-1],2)}


@contextmanager
def live(application):
    server = make_server('127.0.0.1', 0, application, threaded=True)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        yield server.server_port
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


def test_concurrent_course_subscriptions_and_access():
    url = database_url(test=True)
    report = {}
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text('{}', encoding='utf-8')
    # Изолированная схема уничтожается после теста; не используем общую схему public.
    with isolated_schema(url) as schema:
        # Лимит API обычно 120/мин/IP. На локальном стенде все виртуальные
        # пользователи имеют один IP; ограничение отдельно проверяется обычным тестом.
        application = create_app({'TESTING': True, 'DATABASE_URL':url, 'DATABASE_SCHEMA':schema,
                                  'API_RATE_LIMIT':10000})
        prefix = uuid4().hex[:12]
        with connect(url, schema) as db:
            course = db.execute("SELECT course_id FROM courses WHERE course_code='FREE-START'").fetchone()['course_id']
            workout = db.execute("SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id) WHERE c.course_code='GYM-POWER' ORDER BY w.position LIMIT 1").fetchone()['workout_id']
            password_hash=member_password_hash(db)
            ids=[new_test_user(db,f'{prefix}-{n}@test.local','Нагрузочный тест',password_hash)['user_id'] for n in range(1,201)]
            assert len(ids)==200
            plan = db.execute("SELECT plan_id FROM subscription_plans WHERE name='Премиум'").fetchone()['plan_id']
            for uid in ids[100:150]:
                db.execute("SELECT activate_subscription(%s,%s,'sbp')", (uid,plan))
        serializer=application.session_interface.get_signing_serializer(application)
        csrf=uuid4().hex
        cookies=[serializer.dumps({'user_id':uid,'csrf_token':csrf}) for uid in ids]
        cookie_name=application.config['SESSION_COOKIE_NAME']
        purchase_body=json.dumps({'plan_id':plan}).encode()
        with live(application) as port:
            report['course_200']=parallel(port,200,lambda _:('GET',f'/courses/{course}',None,{}))
            report['subscriptions_100']=parallel(port,100,lambda i:('POST','/api/v1/subscriptions',purchase_body,
                {'Content-Type':'application/json','Cookie':f'{cookie_name}={cookies[i]}','X-CSRF-Token':csrf}))
            report['progress_100']=parallel(port,100,lambda _:('POST',f'/api/v1/me/workouts/{workout}/progress',None,
                {'Cookie':f'{cookie_name}={cookies[0]}','X-CSRF-Token':csrf}))
        with connect(url,schema) as db:
            subscriptions=db.execute("SELECT count(*) AS n FROM subscriptions WHERE user_id=ANY(%s) AND status='active'",(ids[:100],)).fetchone()['n']
            paid=db.execute("SELECT count(*) AS n FROM payments p JOIN subscriptions s USING(subscription_id) WHERE s.user_id=ANY(%s) AND p.type='payment' AND p.status='succeeded'",(ids[:100],)).fetchone()['n']
            progress=db.execute('SELECT count(*) AS n FROM workout_progress WHERE user_id=%s AND workout_id=%s',(ids[0],workout)).fetchone()['n']
            audit=db.execute("SELECT count(*) AS n FROM audit_log WHERE table_name='workout_progress' AND action='FINISH' AND user_id=%s AND record_id=%s",(ids[0],workout)).fetchone()['n']
            t0=perf_counter()
            access=db.execute('''SELECT u.user_id, check_workout_access(u.user_id,%s) AS allowed
                FROM users u WHERE u.user_id=ANY(%s)''',(workout,ids)).fetchall()
            elapsed=perf_counter()-t0
        expected=set(ids[:150]); actual={row['user_id'] for row in access if row['allowed']}
        report['subscription_integrity']={'subscriptions':subscriptions,'payments':paid}
        report['progress_integrity']={'records':progress,'audit_events':audit}
        report['recalculate_access']={'users':len(access),'seconds':round(elapsed,4),'allowed':len(actual),'matches_expected':actual==expected}
        REPORT.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
        assert report['course_200']['statuses']=={'200':200}
        assert report['subscriptions_100']['statuses']=={'201':100}
        assert subscriptions==paid==100
        assert report['progress_100']['statuses']=={'200':100}
        assert progress==audit==1
        assert len(access)==200 and actual==expected
