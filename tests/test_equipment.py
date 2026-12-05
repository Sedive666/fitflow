import io
from uuid import uuid4
from PIL import Image


def test_trainer_equipment_create_attach_archive_and_permissions(client,login,csrf,db,monkeypatch,tmp_path):
    import app as app_module, workout_media
    monkeypatch.setattr(app_module,'WORKOUT_MEDIA_ROOT',tmp_path)
    monkeypatch.setattr(workout_media,'ROOT',tmp_path)
    assert client.get('/trainer/equipment').status_code==303
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/trainer/equipment').status_code==403
    with client.session_transaction() as state: state.clear()
    login('trainer@fitflow.local','FitFlowTrainer-2026')
    client.get('/trainer/equipment')
    name='Тренажёр '+uuid4().hex[:8]
    photo=io.BytesIO(); Image.new('RGB',(16,16),'red').save(photo,format='PNG'); photo.seek(0)
    response=client.post('/trainer/equipment',data={'csrf_token':csrf(),'name':name,'purpose':'Укрепление',
        'muscles':'Спина','max_load':'100','unit':'kg','instructions':'Двигаться плавно','photo':(photo,'photo.png')},
        content_type='multipart/form-data',follow_redirects=True)
    assert response.status_code==200 and name in response.get_data(as_text=True)
    with db() as conn:
        item=conn.execute('SELECT * FROM equipment_items WHERE name=%s',(name,)).fetchone()
    assert item['photo'] and client.get(f"/equipment/{item['equipment_id']}/photo").status_code==200
    created=client.post('/trainer/exercises',data={'csrf_token':csrf(),'name':'Упражнение '+name,
        'muscle_group':'Спина','technique':'Под контролем','difficulty':'easy','equipment_id':item['equipment_id']})
    assert created.status_code==303
    with db() as conn:
        exercise=conn.execute('SELECT equipment,equipment_id FROM exercises WHERE name=%s',('Упражнение '+name,)).fetchone()
    assert exercise['equipment']==name and exercise['equipment_id']==item['equipment_id']
    archived=client.post('/trainer/equipment',data={'csrf_token':csrf(),'id':item['equipment_id'],'action':'archive'})
    assert archived.status_code==303
    with db() as conn:
        assert conn.execute('SELECT archived FROM equipment_items WHERE equipment_id=%s',(item['equipment_id'],)).fetchone()['archived']
        assert conn.execute('SELECT equipment_id FROM exercises WHERE name=%s',('Упражнение '+name,)).fetchone()['equipment_id']==item['equipment_id']
    with client.session_transaction() as state: state.clear()
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get(f"/equipment/{item['equipment_id']}/photo").status_code==403


def test_rejects_non_image_upload(client,login,csrf,monkeypatch,tmp_path):
    import app as app_module, workout_media
    monkeypatch.setattr(app_module,'WORKOUT_MEDIA_ROOT',tmp_path)
    monkeypatch.setattr(workout_media,'ROOT',tmp_path)
    login('trainer@fitflow.local','FitFlowTrainer-2026'); client.get('/trainer/equipment')
    response=client.post('/trainer/equipment',data={'csrf_token':csrf(),'name':'Test','purpose':'Purpose',
       'muscles':'Arms','unit':'kg','instructions':'Instruction','photo':(io.BytesIO(b'not an image'),'bad.png')},
       content_type='multipart/form-data',follow_redirects=True)
    assert 'Не удалось проверить изображение' in response.get_data(as_text=True)