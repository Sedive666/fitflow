from conftest import email_hash
from passwords import verify_password as check_password_hash

from database import ADMIN_EMAIL, MEMBER_EMAIL, MEMBER_PASSWORD


def test_anonymous_admin_redirects_to_login(client):
    response = client.get("/admin/videos")
    assert response.status_code == 303
    assert response.headers["Location"] == "/login"


def test_member_cannot_open_or_write_admin(client, login, csrf):
    assert login(MEMBER_EMAIL, MEMBER_PASSWORD).status_code == 302
    assert client.get("/admin/videos").status_code == 403
    client.get("/subscription")
    assert client.post("/admin/videos", data={"csrf_token": csrf()}).status_code == 403


def test_wrong_password_is_rejected(client, login):
    assert login(ADMIN_EMAIL, "неверный пароль").status_code == 401
    assert client.get("/admin/videos").status_code == 303


def test_write_without_csrf_is_rejected(client):
    assert client.post("/login", data={"email": MEMBER_EMAIL, "password": MEMBER_PASSWORD}).status_code == 400


def test_password_is_hashed_and_audit_excludes_hashes(client, login, db):
    with db() as conn:
        row = conn.execute('SELECT password_hash FROM users WHERE email_hmac=%s', (email_hash(MEMBER_EMAIL),)).fetchone()
        audit = conn.execute(
            """SELECT count(*) AS leaks FROM audit_log
               WHERE table_name = 'users' AND (
                   old_values ? 'password_hash' OR new_values ? 'password_hash')"""
        ).fetchone()
    stored = row["password_hash"]
    assert stored != MEMBER_PASSWORD
    assert check_password_hash(stored, MEMBER_PASSWORD)
    assert audit["leaks"] == 0
    assert login(MEMBER_EMAIL, MEMBER_PASSWORD).status_code == 302
    response = client.get("/subscription").get_data(as_text=True)
    assert stored not in response
    assert MEMBER_PASSWORD not in response
