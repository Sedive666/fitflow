from conftest import new_test_user
from datetime import timedelta
from uuid import uuid4
from passwords import hash_password


def test_pause_revokes_access_resumes_and_refund_revokes(client,csrf,db):
    with db() as conn:
        user=new_test_user(conn,f'{uuid4().hex}@test.local','Проверка',hash_password('Password123'),role='user')
        plan=conn.execute("SELECT plan_id FROM subscription_plans WHERE name='Стандарт'").fetchone()
        ident=conn.execute("SELECT activate_subscription(%s,%s,'sbp') AS id",(user['user_id'],plan['plan_id'])).fetchone()['id']
        original=conn.execute('SELECT CURRENT_DATE AS today,end_date FROM subscriptions WHERE subscription_id=%s',(ident,)).fetchone()
    with client.session_transaction() as state: state['user_id']=user['user_id']
    client.get('/subscription')
    result=client.post('/subscription/pause',data={'csrf_token':csrf(),
        'pause_start':original['today'].isoformat(),'pause_end':(original['today']+timedelta(days=2)).isoformat()},follow_redirects=True)
    assert 'Подписка на паузе' in result.get_data(as_text=True)
    with db() as conn:
        assert not conn.execute('SELECT 1 FROM active_subscriptions WHERE user_id=%s',(user['user_id'],)).fetchone()
        current=conn.execute('SELECT end_date FROM subscriptions WHERE subscription_id=%s',(ident,)).fetchone()
        assert current['end_date']==original['end_date']+timedelta(days=2)
        conn.execute('UPDATE subscriptions SET pause_start=CURRENT_DATE-2,pause_end=CURRENT_DATE WHERE subscription_id=%s',(ident,))
        assert conn.execute('SELECT 1 FROM active_subscriptions WHERE user_id=%s',(user['user_id'],)).fetchone()
    result=client.post('/subscription/refund',data={'csrf_token':csrf(),'reason':'Проверка'},follow_redirects=True)
    assert 'Демонстрационный возврат оформлен' in result.get_data(as_text=True)
    with db() as conn:
        subscription=conn.execute('SELECT status,payment_status FROM subscriptions WHERE subscription_id=%s',(ident,)).fetchone()
        assert subscription=={'status':'cancelled','payment_status':'refunded'}
        assert conn.execute("SELECT 1 FROM payments WHERE subscription_id=%s AND type='refund'",(ident,)).fetchone()
        assert not conn.execute('SELECT 1 FROM active_subscriptions WHERE user_id=%s',(user['user_id'],)).fetchone()
