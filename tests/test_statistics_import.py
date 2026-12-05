from conftest import copy_password_hash, new_test_user
import io
from uuid import uuid4
from csv_imports import parse_csv


def preview(client,csrf,text):
    return client.post('/imports/statistics',data={'csrf_token':csrf(),'action':'preview','file':(io.BytesIO(text.encode()),'stats.csv')},content_type='multipart/form-data')


def test_statistics_import_role_validation_and_success(client,login,csrf,db):
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/imports/statistics').status_code==403
    with client.session_transaction() as state: state.clear()
    login('analyst@fitflow.local','FitFlowAnalyst-2026'); client.get('/imports/statistics')
    with db() as conn:
        uid=new_test_user(conn,uuid4().hex + '@test.local','Тест статистики',copy_password_hash(conn,'member@fitflow.local'))['user_id']
        workout=conn.execute("""SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id)
            WHERE c.course_code='FREE-START' ORDER BY w.position LIMIT 1""").fetchone()['workout_id']
    text=f'user_id,workout_id,completed_at\n{uid},{workout},2025-01-02T10:00:00\n'
    assert 'Импортировать 1 строк' in preview(client,csrf,text).get_data(as_text=True)
    result=client.post('/imports/statistics',data={'csrf_token':csrf(),'action':'confirm'},follow_redirects=True)
    assert 'Импортировано строк: 1' in result.get_data(as_text=True)
    with db() as conn:
        row=conn.execute('SELECT completed_at FROM workout_progress WHERE user_id=%s AND workout_id=%s',(uid,workout)).fetchone()
        assert row and row['completed_at'].year==2025
    assert 'Строка 2' in preview(client,csrf,text).get_data(as_text=True)


def test_statistics_parser_rejects_duplicate_and_future():
    text='user_id,workout_id,completed_at\n1,2,2025-01-01T10:00:00\n1,2,2025-01-01T10:00:00\n2,3,2999-01-01T00:00:00\n'
    rows,errors=parse_csv(text.encode(),'statistics')
    assert len(rows)==1 and [line for line,_ in errors]==[3,4]

def test_statistics_import_rolls_back_all_rows_on_limit(client,login,csrf,db):
    login('analyst@fitflow.local','FitFlowAnalyst-2026'); client.get('/imports/statistics')
    with db() as conn:
        uid=new_test_user(conn,uuid4().hex + '@test.local','Откат',copy_password_hash(conn,'member@fitflow.local'))['user_id']
        ids=[row['workout_id'] for row in conn.execute("""SELECT w.workout_id FROM workouts w JOIN courses c USING(course_id) WHERE c.access_level='free' AND c.is_published ORDER BY w.workout_id LIMIT 4""").fetchall()]
        for wid in ids[:2]: conn.execute('INSERT INTO workout_progress(user_id,workout_id) VALUES(%s,%s)',(uid,wid))
    text='user_id,workout_id,completed_at\n'+''.join(f'{uid},{wid},2025-01-02T10:00:00\n' for wid in ids[2:])
    assert 'Импортировать 2 строк' in preview(client,csrf,text).get_data(as_text=True)
    result=client.post('/imports/statistics',data={'csrf_token':csrf(),'action':'confirm'},follow_redirects=True)
    assert 'импорт отменён' in result.get_data(as_text=True).lower()
    with db() as conn:
        assert conn.execute('SELECT count(*) AS n FROM workout_progress WHERE user_id=%s',(uid,)).fetchone()['n']==2