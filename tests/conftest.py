from threading import Thread

import pytest
from werkzeug.serving import make_server

from app import create_app
from database import connect, database_url, test_schema


def email_hash(email):
    from privacy import PersonalDataCipher
    return PersonalDataCipher.from_environment().email_digest(email)


def new_test_user(conn,email,full_name,password_hash,role='user',phone=None):
    from privacy import PersonalDataCipher
    cipher=PersonalDataCipher.from_environment()
    row=conn.execute("""INSERT INTO users(role_id,email,email_hmac,password_hash,full_name,phone,pd_consent)
        SELECT role_id,%s,%s,%s,%s,%s,TRUE FROM roles WHERE name=%s RETURNING user_id""",
        (cipher.encrypt(email),cipher.email_digest(email),password_hash,cipher.encrypt(full_name),cipher.encrypt(phone),role)).fetchone()
    if row is None: raise RuntimeError('Test role missing')
    return {'user_id':row['user_id'],'email':email}


def copy_password_hash(conn,email):
    row=conn.execute('SELECT password_hash FROM users WHERE email_hmac=%s',(email_hash(email),)).fetchone()
    if row is None: raise RuntimeError('Test account missing')
    return row['password_hash']


def decrypt_test_value(value):
    from privacy import PersonalDataCipher
    return PersonalDataCipher.from_environment().decrypt(value)

def member_password_hash(conn):
    return conn.execute('SELECT password_hash FROM users WHERE email_hmac=%s',(email_hash('member@fitflow.local'),)).fetchone()['password_hash']

@pytest.fixture(scope="session",autouse=True)
def isolated_privacy_keys():
    import base64, os
    from cryptography.fernet import Fernet
    names=('FITFLOW_PII_KEY','FITFLOW_EMAIL_HMAC_KEY')
    previous={name:os.environ.get(name) for name in names}
    os.environ[names[0]]=Fernet.generate_key().decode('ascii')
    os.environ[names[1]]=base64.urlsafe_b64encode(os.urandom(32)).decode('ascii')
    try:
        yield
    finally:
        for name,value in previous.items():
            if value is None: os.environ.pop(name,None)
            else: os.environ[name]=value

@pytest.fixture(scope="session",autouse=True)
def isolate_uploads(tmp_path_factory):
    import app as app_module
    import workout_media
    folder=tmp_path_factory.mktemp('workout_uploads')
    old_app,old_media=app_module.WORKOUT_MEDIA_ROOT,workout_media.ROOT
    app_module.WORKOUT_MEDIA_ROOT=folder
    workout_media.ROOT=folder
    try:
        yield
    finally:
        app_module.WORKOUT_MEDIA_ROOT=old_app
        workout_media.ROOT=old_media

@pytest.fixture(scope="session")
def pg_case():
    url = database_url(test=True)
    with test_schema(url) as schema:
        yield url, schema


@pytest.fixture
def db(pg_case):
    return lambda: connect(*pg_case)


@pytest.fixture(scope="session")
def app(pg_case,tmp_path_factory):
    url, schema = pg_case
    return create_app({"TESTING": True, "DATABASE_URL": url, "DATABASE_SCHEMA": schema, "IMPORT_DIR": str(tmp_path_factory.mktemp('imports'))})


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def csrf(client):
    def token():
        with client.session_transaction() as state:
            return state["csrf_token"]

    return token


@pytest.fixture
def login(client, csrf):
    def sign_in(email, password):
        client.get("/login")
        return client.post("/login", data={"email": email, "password": password, "csrf_token": csrf()})

    return sign_in


@pytest.fixture(scope="session")
def live_url(app):
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()
