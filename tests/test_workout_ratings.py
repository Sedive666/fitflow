from conftest import copy_password_hash, new_test_user
from uuid import uuid4


def test_only_completed_workout_can_be_rated_once_and_filtered(client,csrf,db):
    with db() as conn:
        user=new_test_user(conn,uuid4().hex + '@test.local','Рейтинг',copy_password_hash(conn,'member@fitflow.local'))
        workout=conn.execute("""SELECT w.workout_id,c.course_id FROM workouts w JOIN courses c USING(course_id)
            WHERE c.course_code='FREE-START' ORDER BY w.position LIMIT 1""").fetchone()
    with client.session_transaction() as state: state['user_id']=user['user_id']
    client.get('/'); path=f"/workouts/{workout['workout_id']}/rating"; token=csrf()
    assert client.post(path,data={'csrf_token':token,'score':'5'}).status_code==403
    assert client.post(f"/workouts/{workout['workout_id']}/start",data={'csrf_token':token}).status_code==303
    assert client.post(f"/workouts/{workout['workout_id']}/complete",data={'csrf_token':token}).status_code==303
    assert client.post(path,data={'csrf_token':token,'score':'2'}).status_code==303
    assert client.post(path,data={'csrf_token':token,'score':'5'}).status_code==303
    assert client.post(path,data={'csrf_token':token,'score':'6'}).status_code==400
    with db() as conn:
        result=conn.execute('SELECT count(*) AS n,max(score) AS score FROM workout_ratings WHERE user_id=%s AND workout_id=%s',(user['user_id'],workout['workout_id'])).fetchone()
        assert result=={'n':1,'score':5}
    response=client.get(f"/courses/{workout['course_id']}?rating_min=5&rating_sort=rating")
    assert response.status_code==200
    assert 'Рейтинг: 5.0 / 5' in response.get_data(as_text=True)
    assert client.get(f"/courses/{workout['course_id']}?rating_min=9").status_code==400