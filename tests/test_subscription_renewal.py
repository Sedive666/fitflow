from conftest import new_test_user
from werkzeug.security import generate_password_hash


def test_renewal_and_replay(client, login, csrf, db):
    with db() as conn:
        user = new_test_user(conn, 'renew@test.local', 'Тест', generate_password_hash('password123'), role='user')
        plan = conn.execute("SELECT plan_id FROM subscription_plans WHERE name='Стандарт'").fetchone()['plan_id']
        conn.execute("SELECT activate_subscription(%s,%s,'sbp')", (user['user_id'], plan))
    login('renew@test.local', 'password123')
    assert 'Продлить подписку' in client.get('/subscription').get_data(as_text=True)
    assert client.post('/subscription/renew', data={'csrf_token': csrf()}).status_code == 303
    with client.session_transaction() as session:
        pending = {key: session[key] for key in ('pending_plan', 'pending_renewal', 'pending_renewal_token')}
    assert client.post('/checkout', data={'csrf_token': csrf()}).status_code == 303
    with client.session_transaction() as session:
        session.update(pending)
    assert client.post('/checkout', data={'csrf_token': csrf()}).status_code == 303
    with db() as conn:
        rows = conn.execute('SELECT start_date,end_date FROM subscriptions WHERE user_id=%s ORDER BY start_date', (user['user_id'],)).fetchall()
        assert len(rows) == 2
        assert (rows[1]['start_date'] - rows[0]['end_date']).days == 1
        assert conn.execute("SELECT count(*) AS n FROM payments p JOIN subscriptions s USING(subscription_id) WHERE s.user_id=%s AND p.type='payment'", (user['user_id'],)).fetchone()['n'] == 2
