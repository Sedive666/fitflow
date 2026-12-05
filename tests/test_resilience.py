"""Отказ соединения и повторный запрос. Рабочая БД не отключается."""
import socket
from psycopg.conninfo import make_conninfo

from app import create_app
from database import connect


def test_database_outage_and_recovery(pg_case):
    url, schema = pg_case
    app = create_app({'TESTING': True, 'DATABASE_URL': url, 'DATABASE_SCHEMA': schema})
    client = app.test_client()
    assert client.get('/').status_code == 200
    with connect(url, schema) as db:
        count = db.execute('SELECT count(*) AS n FROM courses').fetchone()['n']
    # Занимаем свободный порт, но не слушаем его: реальная ошибка TCP-подключения.
    # Не останавливаем PostgreSQL и не меняем данные.
    with socket.socket() as unavailable:
        unavailable.bind(('127.0.0.1', 0))
        bad = make_conninfo(url, host='127.0.0.1', port=unavailable.getsockname()[1], connect_timeout=2)
        app.config['DATABASE_URL'] = bad
        try:
            response = client.get('/')
            assert response.status_code == 503
            assert 'База данных временно недоступна' in response.get_data(as_text=True)
            api = client.get('/api/v1/courses')
            assert api.status_code == 503 and api.is_json
            assert api.headers['X-Correlation-ID']
        finally:
            app.config['DATABASE_URL'] = url
    assert client.get('/').status_code == 200
    with connect(url, schema) as db:
        assert db.execute('SELECT count(*) AS n FROM courses').fetchone()['n'] == count


def test_admin_system_and_rbac(client, login):
    login('admin@fitflow.local', 'FitFlowAdmin-2026')
    response = client.get('/admin/system')
    assert response.status_code == 200
    assert 'PostgreSQL: доступна' in response.get_data(as_text=True)
    with client.session_transaction() as state:
        state.clear()
    login('member@fitflow.local', 'FitFlowUser-2026')
    assert client.get('/admin/system').status_code == 403
