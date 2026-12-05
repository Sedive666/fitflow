from conftest import new_test_user
from werkzeug.security import generate_password_hash


def make_user(db, email, plan_name):
    with db() as conn:
        user = new_test_user(conn,email,'Тест',generate_password_hash('password123'),role='user')
        plan = conn.execute('SELECT plan_id FROM subscription_plans WHERE name=%s', (plan_name,)).fetchone()
        conn.execute("""INSERT INTO subscriptions(user_id,plan_id,subscription_number,start_date,end_date,status,payment_status)
            VALUES (%s,%s,%s,CURRENT_DATE,CURRENT_DATE+30,'active','paid')""", (user['user_id'], plan['plan_id'], email))
        return user['user_id']


def test_paid_plan_hides_options_and_blocks_direct_checkout(client, login, csrf, db):
    make_user(db, 'paid@test.local', 'Стандарт')
    login('paid@test.local', 'password123')
    page = client.get('/subscription').get_data(as_text=True)
    assert 'Подписка уже оформлена' in page
    assert 'class="panel tariff"' not in page
    with db() as conn:
        plan_id = conn.execute("SELECT plan_id FROM subscription_plans WHERE name='Премиум'").fetchone()['plan_id']
    response = client.post(f'/subscription/{plan_id}', data={'csrf_token': csrf()}, follow_redirects=True)
    assert 'Подписка уже оформлена' in response.get_data(as_text=True)


def test_free_plan_can_upgrade_after_confirmation(client, login, csrf, db):
    user_id = make_user(db, 'free@test.local', 'Бесплатный')
    login('free@test.local', 'password123')
    page = client.get('/subscription').get_data(as_text=True)
    assert 'Подписка уже оформлена' in page and 'Улучшить подписку' in page
    assert page.count('class="panel tariff"') == 2
    with db() as conn:
        plan_id = conn.execute("SELECT plan_id FROM subscription_plans WHERE name='Премиум'").fetchone()['plan_id']
    assert client.post(f'/subscription/{plan_id}', data={'csrf_token': csrf()}).status_code == 303
    assert client.get('/checkout').status_code == 200
    assert client.post('/checkout', data={'csrf_token': csrf()}).status_code == 303
    with db() as conn:
        rows = conn.execute('''SELECT p.name,s.status FROM subscriptions s JOIN subscription_plans p USING(plan_id)
            WHERE s.user_id=%s ORDER BY s.subscription_id''', (user_id,)).fetchall()
    assert rows == [{'name': 'Бесплатный', 'status': 'cancelled'}, {'name': 'Премиум', 'status': 'active'}]
    with db() as conn:
        length = conn.execute("""SELECT s.end_date - s.start_date + 1 AS days, p.duration_days
            FROM subscriptions s JOIN subscription_plans p USING(plan_id)
            WHERE s.user_id=%s AND s.status='active'""", (user_id,)).fetchone()
    assert length['days'] == length['duration_days'] == 90
