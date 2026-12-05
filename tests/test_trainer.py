def test_trainer_creates_course_and_free_equipment_is_blocked(client, login, csrf, db):
    assert login('trainer@fitflow.local','FitFlowTrainer-2026').status_code == 302
    client.get('/trainer')
    payload={'csrf_token':csrf(),'title':'Мой курс','level':'beginner','access_level':'free'}
    response=client.post('/trainer',data=payload)
    assert response.status_code == 303
    with db() as conn:
        course=conn.execute("SELECT course_id FROM courses WHERE title='Мой курс'").fetchone()
        no_equipment=conn.execute("SELECT exercise_id FROM exercises WHERE name='Приседания' LIMIT 1").fetchone()
        equipment=conn.execute("SELECT exercise_id FROM exercises WHERE name='Румынская тяга' LIMIT 1").fetchone()
    ident=course['course_id']
    client.post(f'/trainer/courses/{ident}/workouts',data={'csrf_token':csrf(),'title':'Первый день'})
    with db() as conn:
        workout=conn.execute('SELECT workout_id FROM workouts WHERE course_id=%s',(ident,)).fetchone()['workout_id']
    base={'csrf_token':csrf(),'sets':'3','reps':'10','rest_seconds':'60'}
    bad=client.post(f'/trainer/workouts/{workout}/exercises',data={**base,'exercise_id':str(equipment['exercise_id'])},follow_redirects=True)
    assert 'Упражнение нельзя добавить' in bad.get_data(as_text=True)
    good=client.post(f'/trainer/workouts/{workout}/exercises',data={**base,'exercise_id':str(no_equipment['exercise_id'])},follow_redirects=True)
    assert 'Упражнение добавлено' in good.get_data(as_text=True)
    with db() as conn:
        assert conn.execute('SELECT count(*) AS n FROM workout_exercises WHERE workout_id=%s',(workout,)).fetchone()['n'] == 1


def test_trainer_cannot_change_another_trainers_course(client, login, csrf, db):
    login('trainer@fitflow.local','FitFlowTrainer-2026')
    with db() as conn:
        course=conn.execute("SELECT course_id FROM courses WHERE course_code='FREE-START'").fetchone()['course_id']
    assert client.get(f'/trainer/courses/{course}').status_code == 404
    client.get('/trainer')
    assert client.post(f'/trainer/courses/{course}/workouts',data={'csrf_token':csrf(),'title':'Чужая'}).status_code == 404
