from conftest import copy_password_hash, new_test_user
from uuid import uuid4


def test_timer_repeat_history_and_private_wellbeing(client,db,csrf):
    with db() as conn:
        u=new_test_user(conn,uuid4().hex + '@test.local','Сессия',copy_password_hash(conn,'member@fitflow.local'))['user_id']
        w=conn.execute("""SELECT w.workout_id,c.course_id,we.exercise_id FROM workouts w JOIN courses c USING(course_id)
            JOIN workout_exercises we USING(workout_id) WHERE c.course_code='FREE-START' ORDER BY w.position,we.position LIMIT 1""").fetchone()
    with client.session_transaction() as state: state['user_id']=u
    client.get('/'); token=csrf(); workout=w['workout_id']; exercise=w['exercise_id']
    start=f'/workouts/{workout}/exercises/{exercise}/start'; finish=f'/workouts/{workout}/exercises/{exercise}/finish'
    assert client.post(start,data={'csrf_token':token}).status_code==409
    assert client.post(f'/workouts/{workout}/start',data={'csrf_token':token}).status_code==303
    assert client.post(start,data={'csrf_token':token}).status_code==303
    assert client.post(start,data={'csrf_token':token}).status_code==303
    with db() as conn:
        assert conn.execute("SELECT count(*) AS n FROM audit_log WHERE table_name='exercise_timer' AND action='START' AND user_id=%s AND record_id=%s",(u,workout)).fetchone()['n']==1
    assert 'data-exercise-start' in client.get(f"/courses/{w['course_id']}").get_data(as_text=True)
    assert client.post(f'/workouts/{workout}/complete',data={'csrf_token':token}).status_code==303
    with db() as conn:
        assert conn.execute('SELECT finished_at FROM workout_sessions WHERE user_id=%s AND workout_id=%s',(u,workout)).fetchone()['finished_at'] is None
        assert conn.execute("SELECT action FROM audit_log WHERE table_name='finish_workout' AND user_id=%s ORDER BY audit_id DESC LIMIT 1",(u,)).fetchone()['action']=='FAILED'
    assert client.post(finish,data={'csrf_token':token,'sets':'-1','reps':'10'}).status_code==400
    assert client.post(finish,data={'csrf_token':token,'sets':'3','reps':'10','weight':'20.5'}).status_code==303
    assert client.post(finish,data={'csrf_token':token,'sets':'3','reps':'10'}).status_code==409
    assert client.post(f'/workouts/{workout}/complete',data={'csrf_token':token,'wellbeing':'4','comment':'Хорошо'}).status_code==303
    assert client.post(f'/workouts/{workout}/start',data={'csrf_token':token}).status_code==303
    assert client.post(f'/workouts/{workout}/complete',data={'csrf_token':token,'wellbeing':'3'}).status_code==303
    with db() as conn:
        sessions=conn.execute('SELECT session_id,wellbeing,comment FROM workout_sessions WHERE user_id=%s ORDER BY session_id',(u,)).fetchall()
        assert len(sessions)==2 and sessions[0]['wellbeing']==4 and sessions[0]['comment']=='Хорошо'
        assert conn.execute('SELECT count(*) AS n FROM workout_progress WHERE user_id=%s AND workout_id=%s',(u,workout)).fetchone()['n']==1
        result=conn.execute('SELECT actual_sets,actual_reps,weight_kg,finished_at-started_at AS duration FROM exercise_sessions WHERE session_id=%s',(sessions[0]['session_id'],)).fetchone()
        assert result['actual_sets']==3 and result['actual_reps']==10 and float(result['weight_kg'])==20.5 and result['duration'].total_seconds()>=0
    history=client.get('/history').get_data(as_text=True)
    assert 'Хорошо' in history
    assert '20.50' in client.get(f"/history/{sessions[0]['session_id']}").get_data(as_text=True)
    with client.session_transaction() as state: state.clear()
    assert client.get(f"/history/{sessions[0]['session_id']}").status_code==303