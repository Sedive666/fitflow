import pytest
from database import PREMIUM_EMAIL, ROOT
from conftest import email_hash


def test_repairs_only_demo_free_subscription(db):
    class Rollback(Exception):
        pass

    with pytest.raises(Rollback):
        with db() as conn:
            demo = conn.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash(PREMIUM_EMAIL),)).fetchone()['user_id']
            conn.execute("UPDATE subscriptions SET status='cancelled' WHERE user_id=%s AND status IN ('active','paused')", (demo,))
            free = conn.execute('SELECT plan_id FROM subscription_plans WHERE price=0 LIMIT 1').fetchone()['plan_id']
            conn.execute("SELECT activate_subscription(%s,%s,'sbp')", (demo, free))
            before = conn.execute('SELECT count(*) AS n FROM subscriptions WHERE user_id<>%s', (demo,)).fetchone()['n']
            conn.execute('UPDATE users SET email=%s WHERE user_id=%s',(PREMIUM_EMAIL,demo))
            conn.execute((ROOT/'db'/'16_repair_demo_subscription.sql').read_text(encoding='utf-8'),prepare=False)
            row = conn.execute('SELECT plan_name FROM active_subscriptions WHERE user_id=%s', (demo,)).fetchone()
            assert row and row['plan_name'] == 'Премиум'
            assert conn.execute("SELECT count(*) AS n FROM payments p JOIN subscriptions s USING(subscription_id) WHERE s.user_id=%s AND p.status='succeeded'", (demo,)).fetchone()['n'] >= 1
            conn.execute((ROOT/'db'/'16_repair_demo_subscription.sql').read_text(encoding='utf-8'),prepare=False)
            assert conn.execute('SELECT count(*) AS n FROM active_subscriptions WHERE user_id=%s', (demo,)).fetchone()['n'] == 1
            assert conn.execute('SELECT count(*) AS n FROM subscriptions WHERE user_id<>%s', (demo,)).fetchone()['n'] == before
            raise Rollback()