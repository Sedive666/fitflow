from conftest import email_hash
import csv, io


def test_csv_exports_enforce_roles_and_never_export_secrets(client,login,db):
    assert client.get('/exports/users').status_code==303
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/exports/users').status_code==403
    with client.session_transaction() as state: state.clear()
    login('admin@fitflow.local','FitFlowAdmin-2026')
    response=client.get('/exports/users')
    assert response.status_code==200
    rows=list(csv.DictReader(io.StringIO(response.get_data(as_text=True).lstrip('\ufeff'))))
    assert rows and 'email' in rows[0] and 'password_hash' not in rows[0] and 'token_hash' not in rows[0]
    with db() as conn:
        assert conn.execute("SELECT 1 FROM audit_log WHERE table_name='csv_users' AND action='EXPORT' ORDER BY audit_id DESC LIMIT 1").fetchone()
    assert client.get('/exports/exercises').status_code==403


def test_exercise_csv_escapes_spreadsheet_formula(client,login,db):
    login('trainer@fitflow.local','FitFlowTrainer-2026')
    with db() as conn:
        trainer=conn.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash('trainer@fitflow.local'),)).fetchone()['user_id']
        conn.execute("INSERT INTO exercises(name,muscle_group,technique,difficulty,author_id) VALUES('=FORMULA','Arms','ok','easy',%s)",(trainer,))
    content=client.get('/exports/exercises').get_data(as_text=True)
    assert "'=FORMULA" in content
    assert client.get('/exports/statistics').status_code==403