import io
from uuid import uuid4
from csv_imports import parse_csv


def test_duplicate_names_report_row():
    text='name,muscle_group,technique,equipment,difficulty\nТест,Ноги,Контроль,,easy\nтест,Ноги,Контроль,,easy\n'
    rows,errors=parse_csv(text.encode(),'exercises')
    assert len(rows)==1 and [line for line,_ in errors]==[3]


def test_import_rolls_back_if_name_appeared_after_preview(client,login,csrf,db):
    login('trainer@fitflow.local','FitFlowTrainer-2026'); client.get('/imports/exercises')
    prefix=uuid4().hex; first=prefix+'-one'; second=prefix+'-two'
    text='name,muscle_group,technique,equipment,difficulty\n'+f'{first},Ноги,Контроль,,easy\n{second},Ноги,Контроль,,easy\n'
    preview=client.post('/imports/exercises',data={'csrf_token':csrf(),'action':'preview','file':(io.BytesIO(text.encode()),'test.csv')},content_type='multipart/form-data')
    assert 'Импортировать 2 строк' in preview.get_data(as_text=True)
    with db() as conn:
        conn.execute("INSERT INTO exercises(name,muscle_group,technique,difficulty) VALUES(%s,'Ноги','Контроль','easy')",(second,))
    result=client.post('/imports/exercises',data={'csrf_token':csrf(),'action':'confirm'},follow_redirects=True)
    assert 'импорт отменён' in result.get_data(as_text=True).lower()
    with db() as conn:
        assert not conn.execute('SELECT 1 FROM exercises WHERE name=%s',(first,)).fetchone()