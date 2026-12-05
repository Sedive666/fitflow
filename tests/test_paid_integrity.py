from conftest import new_test_user
from uuid import uuid4
from werkzeug.security import generate_password_hash


def test_demo_payment_creates_paid_subscription_and_payment(client, csrf, db):
    email = f'{uuid4().hex}@test.local'
    with db() as conn:
        user = new_test_user(conn,email,'Тест',generate_password_hash('password123'),role='user')
        plan = conn.execute("SELECT plan_id,price FROM subscription_plans WHERE name='Стандарт'").fetchone()
    with client.session_transaction() as session:
        session['user_id'] = user['user_id']
    client.get('/subscription')
    token = csrf()
    client.post(f"/subscription/{plan['plan_id']}", data={'csrf_token': token})
    assert client.post('/checkout', data={'csrf_token': token}).status_code == 303
    with db() as conn:
        row = conn.execute('''SELECT s.payment_status,s.amount_paid,p.status,p.amount
            FROM subscriptions s JOIN payments p USING(subscription_id) WHERE s.user_id=%s''',
            (user['user_id'],)).fetchone()
    assert row == {'payment_status': 'paid', 'amount_paid': plan['price'],
                   'status': 'succeeded', 'amount': plan['price']}


def test_unpaid_subscription_does_not_allow_paid_workout(db):
    with db() as conn:
        user = new_test_user(conn,f'{uuid4().hex}@test.local','Тест',generate_password_hash('password123'),role='user')
        workout = conn.execute("""SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id)
            WHERE c.course_code='GYM-POWER' ORDER BY w.position LIMIT 1""").fetchone()
        conn.execute("""INSERT INTO subscriptions(user_id,plan_id,subscription_number,start_date,end_date,status,payment_status)
            SELECT %s,plan_id,%s,CURRENT_DATE,CURRENT_DATE+29,'active','unpaid'
            FROM subscription_plans WHERE name='Стандарт'""", (user['user_id'],uuid4().hex[:20]))
        assert not conn.execute('SELECT check_workout_access(%s,%s) AS allowed',
                                (user['user_id'],workout['workout_id'])).fetchone()['allowed']


def test_free_limit_repeat_and_server_checks(client, csrf, db):
    with db() as conn:
        user = new_test_user(conn,f'{uuid4().hex}@test.local','Тест',generate_password_hash('password123'),role='user')
        workouts = conn.execute("""SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id)
            WHERE c.access_level='free' AND c.is_published ORDER BY w.workout_id LIMIT 4""").fetchall()
    with client.session_transaction() as session:
        session['user_id'] = user['user_id']
    client.get('/')
    payload = {'csrf_token': csrf()}
    def do(workout):
        ident=workout['workout_id']
        client.post(f'/workouts/{ident}/start', data=payload)
        return client.post(f'/workouts/{ident}/complete', data=payload, follow_redirects=True).get_data(as_text=True)
    for workout in workouts[:3]:
        assert 'Тренировка завершена' in do(workout)
    assert 'Тренировка завершена' in do(workouts[0])
    assert 'Сначала начни тренировку' in do(workouts[3])
    with db() as conn:
        assert conn.execute('SELECT count(*) AS n FROM workout_progress WHERE user_id=%s',
                            (user['user_id'],)).fetchone()['n'] == 3
