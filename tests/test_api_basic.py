from conftest import new_test_user
from uuid import uuid4
from passwords import hash_password


def test_api_public_catalog_and_private_routes(client):
    catalog = client.get('/api/v1/courses')
    assert catalog.status_code == 200
    assert {c['course_code'] for c in catalog.json['data']} == {'FREE-START','MOVE-BETTER','GYM-POWER'}
    assert client.get('/api/v1/products').status_code == 404
    assert client.get('/api/v1/me/orders').status_code == 404
    assert client.post('/api/v1/me/workouts/1/progress').status_code == 401
    assert client.get('/api/v1/certificates/DOES-NOT-EXIST').status_code == 404
    assert client.get('/api/v1/openapi.yaml').status_code == 200


def test_api_rate_limit():
    from app import create_app
    app=create_app({'TESTING':True,'API_RATE_LIMIT':2})
    client=app.test_client()
    assert client.get('/api/v1/not-found').status_code==404
    assert client.get('/api/v1/not-found').status_code==404
    response=client.get('/api/v1/not-found')
    assert response.status_code==429 and response.headers['Retry-After']=='60'


def test_api_session_csrf_and_progress(client, csrf, db):
    with db() as conn:
        user = new_test_user(conn,f'{uuid4().hex}@test.local','Клиент',hash_password('Password123'),role='user')
        workout = conn.execute("""SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id)
            WHERE c.course_code='FREE-START' ORDER BY w.position LIMIT 1""").fetchone()
    with client.session_transaction() as session:
        session['user_id'] = user['user_id']
    client.get('/')
    path = f"/api/v1/me/workouts/{workout['workout_id']}/progress"
    assert client.post(path).status_code == 400
    assert client.post(path, headers={'X-CSRF-Token':csrf()}).json == {'completed':True}
    assert len(client.get('/api/v1/courses').json['data']) == 8
    with db() as conn:
        assert conn.execute('SELECT count(*) AS n FROM workout_progress WHERE user_id=%s',
                            (user['user_id'],)).fetchone()['n'] == 1


def test_api_demo_subscription_uses_server_state(client, csrf, db):
    with db() as conn:
        user = new_test_user(conn,f'{uuid4().hex}@test.local','Клиент',hash_password('Password123'),role='user')
        plan = conn.execute("SELECT plan_id FROM subscription_plans WHERE name='Стандарт'").fetchone()
    with client.session_transaction() as session:
        session['user_id'] = user['user_id']
    client.get('/')
    headers = {'X-CSRF-Token':csrf()}
    assert client.post('/api/v1/subscriptions', json={'plan_id':plan['plan_id']},headers=headers).status_code == 201
    with db() as conn:
        subscription=conn.execute("SELECT s.subscription_id,p.status FROM subscriptions s JOIN payments p USING(subscription_id) WHERE s.user_id=%s",(user['user_id'],)).fetchone()
        assert subscription and subscription['status']=='succeeded'
