import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from passwords import hash_password
from privacy_keys import load_keys
from privacy_migration import migrate_personal_data, verify_keys

ROOT = Path(__file__).resolve().parent

ADMIN_EMAIL = "admin@fitflow.local"
MEMBER_EMAIL = "member@fitflow.local"
PREMIUM_EMAIL = "premium@fitflow.local"
ADMIN_PASSWORD = "FitFlowAdmin-2026"
MEMBER_PASSWORD = "FitFlowUser-2026"
PREMIUM_PASSWORD = "FitFlowPremium-2026"
ROLE_DEMO_ACCOUNTS = (
    ('trainer', 'trainer@fitflow.local', 'FitFlowTrainer-2026', 'Тренер FitFlow'),
    ('blogger', 'blogger@fitflow.local', 'FitFlowBlogger-2026', 'Блогер FitFlow'),
    ('analyst', 'analyst@fitflow.local', 'FitFlowAnalyst-2026', 'Аналитик FitFlow'),
)
SCHEMA_VERSION = 24


def database_url(test=False):
    name = "fitflow_test" if test else "fitflow_demo"
    variable = "FITFLOW_TEST_DATABASE_URL" if test else "FITFLOW_DATABASE_URL"
    url = os.environ.get(variable, f"postgresql://postgres@localhost:5432/{name}")
    if test and conninfo_to_dict(url).get("dbname") != "fitflow_test":
        raise ValueError("Для тестов укажите базу fitflow_test.")
    return url


def load_local_db_password():
    """Use a Windows-protected local credential when one is available."""
    if os.name != 'nt' or os.environ.get('PGPASSWORD'):
        return
    params = conninfo_to_dict(database_url())
    if params.get('password') or params.get('host', 'localhost') not in ('localhost', '127.0.0.1', '::1'):
        return
    path = Path(os.environ.get('LOCALAPPDATA', '')) / 'FitFlow' / 'postgres-password.dpapi'
    if path.is_file():
        from privacy_keys import _dpapi
        os.environ['PGPASSWORD'] = _dpapi(path.read_bytes(), decrypt=True).decode('utf-8')


@contextmanager
def connect(url, schema="public", *, autocommit=False):
    with psycopg.connect(url, row_factory=dict_row, autocommit=autocommit) as db:
        db.execute(sql.SQL("SET search_path TO {}, public").format(sql.Identifier(schema)))
        yield db


def seed_premium_account(db):
    plan = db.execute(
        "SELECT plan_id, duration_days FROM subscription_plans WHERE name = %s", ("Премиум",)
    ).fetchone()
    if plan is None:
        raise RuntimeError("Для учебной подписки не найден тариф «Премиум».")

    db.execute(
        """INSERT INTO users (role_id, email, password_hash, full_name, pd_consent)
           SELECT role_id, %s, %s, %s, TRUE FROM roles WHERE name = 'user'
           ON CONFLICT (email) DO NOTHING""",
        (PREMIUM_EMAIL, hash_password(PREMIUM_PASSWORD), "Пользователь с подпиской"),
    )
    db.execute("""SELECT activate_subscription(user_id, %s, 'sbp') FROM users
                  WHERE email=%s AND NOT EXISTS
                  (SELECT 1 FROM subscriptions WHERE user_id=users.user_id)""",
               (plan['plan_id'], PREMIUM_EMAIL))


def migrate(db, version):
    if version < 2:
        db.execute((ROOT / "db" / "04_courses_and_shop.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 4:
        db.execute((ROOT / "db" / "05_profiles_workouts.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 5:
        db.execute((ROOT / "db" / "06_add_five_courses.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 6:
        db.execute((ROOT / "db" / "07_paid_access.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 7:
        db.execute((ROOT / "db" / "08_order_discount.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 8:
        db.execute((ROOT / "db" / "09_workout_media.sql").read_text(encoding="utf-8"), prepare=False)
        for role,email,password,name in ROLE_DEMO_ACCOUNTS:
            if not db.execute('SELECT 1 FROM users WHERE email=%s', (email,)).fetchone():
                db.execute('''INSERT INTO users(role_id,email,password_hash,full_name,pd_consent)
                    SELECT role_id,%s,%s,%s,TRUE FROM roles WHERE name=%s''',
                    (email,hash_password(password),name,role))
    if version < 9:
        db.execute((ROOT / "db" / "10_exercise_owner.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 10:
        db.execute((ROOT / "db" / "11_token_audit.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 11:
        db.execute((ROOT / "db" / "12_match_statements.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 12:
        db.execute((ROOT / "db" / "13_admin_audit.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 13:
        db.execute((ROOT / "db" / "14_subscription_pause.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 14:
        db.execute((ROOT / "db" / "15_order_receipt.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 15:
        db.execute((ROOT / "db" / "16_repair_demo_subscription.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 16:
        db.execute((ROOT / "db" / "17_user_activity.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 17:
        db.execute((ROOT / "db" / "18_remove_sports_nutrition.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 18:
        db.execute((ROOT / "db" / "19_audit_privacy.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 19:
        db.execute((ROOT / "db" / "20_equipment.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 20:
        db.execute((ROOT / "db" / "21_workout_ratings.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 21:
        db.execute((ROOT / "db" / "22_workout_sessions.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 22:
        db.execute((ROOT / "db" / "23_activity_history.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 23:
        db.execute((ROOT / "db" / "24_audit_events.sql").read_text(encoding="utf-8"), prepare=False)
    if version < 3:
        seed_premium_account(db)
    if version < 24:
        encrypted=db.execute("SELECT to_regclass('pii_key_metadata') IS NOT NULL AS present").fetchone()['present']
        cipher=load_keys(allow_create=not encrypted)
        db.execute((ROOT / "db" / "19_audit_privacy.sql").read_text(encoding="utf-8"), prepare=False)
        migrate_personal_data(db,cipher)
    db.execute("UPDATE fitflow_demo_ready SET version = %s", (SCHEMA_VERSION,))
    db.execute(
        """INSERT INTO fitflow_demo_ready (version)
           SELECT %s WHERE NOT EXISTS (SELECT 1 FROM fitflow_demo_ready)""",
        (SCHEMA_VERSION,),
    )


def initialize(url, schema="public"):
    # Подготовка чистой базы и обновление ранее созданной выполняются атомарно.
    with connect(url, schema) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (schema,))
        installed = db.execute(
            """SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = %s AND table_name = 'fitflow_demo_ready'
            ) AS ready""", (schema,)
        ).fetchone()["ready"]
        if installed:
            db.execute("ALTER TABLE fitflow_demo_ready ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1")
            current = db.execute("SELECT COALESCE(max(version), 1) AS version FROM fitflow_demo_ready").fetchone()
            if current["version"] >= SCHEMA_VERSION:
                verify_keys(db,load_keys(allow_create=False))
                return "Учебная база уже подготовлена."
            migrate(db, current["version"])
            return "Учебная база обновлена."
        existing = db.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_tables WHERE schemaname = %s) AS present",
            (schema,),
        ).fetchone()["present"]
        if existing:
            raise RuntimeError("Для начальной установки укажите отдельную пустую базу.")
        db.execute("CREATE EXTENSION IF NOT EXISTS btree_gist WITH SCHEMA public")
        for filename in ("01_schema.sql", "02_logic.sql", "03_seed.sql"):
            statements = (ROOT / "db" / filename).read_text(encoding="utf-8")
            statements = "\n".join(
                line for line in statements.splitlines() if line.strip() not in {"BEGIN;", "COMMIT;"}
            )
            db.execute(statements, prepare=False)

        for role, email, password, name in (
            ("admin", ADMIN_EMAIL, ADMIN_PASSWORD, "Администратор FitFlow"),
            ("user", MEMBER_EMAIL, MEMBER_PASSWORD, "Пользователь FitFlow"),
        ):
            db.execute(
                """INSERT INTO users (role_id, email, password_hash, full_name, pd_consent)
                   SELECT role_id, %s, %s, %s, TRUE FROM roles WHERE name = %s""",
                (email, hash_password(password), name, role),
            )
        db.execute(
            """INSERT INTO courses (author_id, course_code, title, goal, level, access_level, is_published)
               SELECT author_id, 'MOVE-BETTER', 'Мобильность и баланс',
                      'Подвижность суставов и контроль тела', 'beginner', 'free', TRUE
               FROM courses WHERE course_code = 'FREE-START'"""
        )
        db.execute("""CREATE TABLE fitflow_demo_ready (
            initialized_at timestamptz DEFAULT now(), version integer NOT NULL
        )""")
        migrate(db, 1)
        return "Учебная база подготовлена."


@contextmanager
def test_schema(url):
    schema = f"ff_test_{uuid4().hex}"
    with connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    try:
        initialize(url, schema)
        yield schema
    finally:
        with connect(url, autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


if __name__ == "__main__":
    try:
        message = initialize(database_url())
    except (psycopg.Error, RuntimeError) as error:
        raise SystemExit(f"Подготовка PostgreSQL: {str(error).splitlines()[0]}") from None
    print(message)
