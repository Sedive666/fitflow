from conftest import copy_password_hash, new_test_user
from uuid import uuid4

import pytest

from database import MEMBER_EMAIL, MEMBER_PASSWORD, PREMIUM_EMAIL, PREMIUM_PASSWORD


def test_courses_show_exercises_in_catalog_and_program(client, db, login):
    from database import MEMBER_EMAIL, MEMBER_PASSWORD
    assert login(MEMBER_EMAIL, MEMBER_PASSWORD).status_code == 302
    catalog = client.get("/").get_data(as_text=True)
    assert catalog.count('class="exercise-preview"') == 8
    assert "Гиперэкстензия лёжа" in catalog
    assert "Румынская тяга" in catalog
    assert "Повороты корпуса лёжа" in catalog
    with db() as conn:
        course = conn.execute("SELECT course_id FROM courses WHERE course_code = 'MOVE-BETTER'").fetchone()
    detail = client.get(f"/courses/{course['course_id']}")
    assert detail.status_code == 200
    body = detail.get_data(as_text=True)
    assert "Птица-собака" in body
    assert "2 × 8 · отдых 30 сек." in body


def test_demo_premium_account_can_sign_in(client, login):
    assert login(PREMIUM_EMAIL, PREMIUM_PASSWORD).status_code == 302
    subscription = client.get("/subscription").get_data(as_text=True)
    assert "Премиум" in subscription
    assert "Подписка активна" in subscription


@pytest.mark.parametrize(
    "status, start, end, payment, price, eligible",
    [("active", 0, 29, "paid", 490, True), ("active", -30, 0, "paid", 490, True),
     ("active", -30, -1, "paid", 490, False), ("active", 1, 30, "paid", 490, False),
     ("paused", -2, 29, "paid", 490, False), ("pending", 0, 29, "paid", 490, False),
     ("active", 0, 29, "unpaid", 490, False), ("active", 0, 29, "paid", 0, False)],
    ids=["active-new", "active-last-day", "expired", "not-started", "paused", "pending", "unpaid", "free"],
)
def test_premium_access_matches_current_subscription(client, db, login, status, start, end, payment, price, eligible):
    suffix = uuid4().hex[:12]
    email = f"shop-{suffix}@fitflow.local"
    with db() as conn:
        user = new_test_user(conn,email,'Проверка скидки',copy_password_hash(conn,MEMBER_EMAIL))
        conn.execute(
            """INSERT INTO subscriptions
               (user_id, plan_id, subscription_number, start_date, end_date, status, payment_status)
               SELECT %s, plan_id, %s, CURRENT_DATE + %s, CURRENT_DATE + %s, %s, %s
               FROM subscription_plans WHERE price = %s LIMIT 1""",
            (user["user_id"], suffix, start, end, status, payment, price),
        )
    assert login(email, MEMBER_PASSWORD).status_code == 302
    with db() as conn:
        course = conn.execute("SELECT course_id FROM courses WHERE course_code='GYM-POWER'").fetchone()
    response = client.get(f"/api/v1/me/courses/{course['course_id']}/access")
    assert response.status_code == (200 if eligible else 403)
