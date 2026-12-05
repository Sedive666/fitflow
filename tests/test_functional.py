from conftest import email_hash, decrypt_test_value
from uuid import uuid4

import pytest
from psycopg.errors import CheckViolation

from database import ADMIN_EMAIL, ADMIN_PASSWORD, MEMBER_EMAIL, MEMBER_PASSWORD


@pytest.mark.parametrize("duration,valid", [(0,False),(1,True),(30,True),(60,True),(61,False)])
def test_legacy_video_duration_constraint(db, duration, valid):
    def insert(conn):
        return conn.execute("INSERT INTO blog_videos(author_id,title,video_url,duration_seconds)\n            SELECT user_id,%s,'https://example.org/fitflow',%s FROM users WHERE email_hmac=%s\n            RETURNING video_id", (str(uuid4()), duration, email_hash(ADMIN_EMAIL))).fetchone()
    if valid:
        with db() as conn:
            assert insert(conn)['video_id']
    else:
        with pytest.raises(CheckViolation), db() as conn:
            insert(conn)


def test_admin_cannot_create_training_media(client, login, csrf):
    login(ADMIN_EMAIL, ADMIN_PASSWORD)
    client.get('/admin/videos')
    assert client.post('/admin/videos', data={'csrf_token':csrf()}).status_code == 403

def test_duration_constraint_in_postgres(db):
    with pytest.raises(CheckViolation) as violation, db() as conn:
        conn.execute("INSERT INTO blog_videos (author_id, title, video_url, duration_seconds)\n               SELECT user_id, 'Некорректная длительность', 'https://example.org/fitflow', 61\n               FROM users WHERE email_hmac=%s", (email_hash(ADMIN_EMAIL),))
    assert violation.value.diag.constraint_name == "ck_video_duration"


def test_subscription_belongs_to_current_user(client, login, csrf, db):
    assert login(MEMBER_EMAIL, MEMBER_PASSWORD).status_code == 302
    assert client.get("/subscription").status_code == 200
    with db() as conn:
        plan = conn.execute("SELECT plan_id FROM subscription_plans ORDER BY plan_id LIMIT 1").fetchone()
    target = f"/subscription/{plan['plan_id']}"
    payload = {"csrf_token": csrf()}
    checkout = client.post(target, data=payload, follow_redirects=True).get_data(as_text=True)
    assert "QR-код" in checkout
    first = client.post('/checkout', data=payload, follow_redirects=True).get_data(as_text=True)
    assert "Подписка оформлена." in first
    assert "Моя подписка" in first
    second = client.post(target, data=payload, follow_redirects=True).get_data(as_text=True)
    assert "Подписка уже оформлена." in second
    with db() as conn:
        matches = conn.execute('SELECT u.email, s.amount_paid, s.status, s.payment_status\n               FROM subscriptions s JOIN users u USING (user_id)\n               WHERE s.plan_id = %s AND u.email_hmac=%s', (plan['plan_id'], email_hash(MEMBER_EMAIL))).fetchall()
    for row in matches: row["email"]=decrypt_test_value(row["email"])
    assert matches == [{"email": MEMBER_EMAIL, "amount_paid": 0, "status": "active", "payment_status": "paid"}]
