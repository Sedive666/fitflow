import io
from uuid import uuid4


def preview(client, csrf, kind, text):
    client.get('/imports/'+kind)
    return client.post('/imports/'+kind,data={'csrf_token':csrf(),'action':'preview',
        'file':(io.BytesIO(text.encode('utf-8')),'data.csv')},content_type='multipart/form-data')


def test_import_10000_exercises(client,login,csrf,db):
    login('trainer@fitflow.local','FitFlowTrainer-2026')
    prefix=uuid4().hex[:8]
    text='name,muscle_group,technique,equipment,difficulty\n'+''.join(
        f'{prefix}-{i},Ноги,Движение под контролем,,easy\n' for i in range(10000))
    response=preview(client,csrf,'exercises',text)
    assert 'Импортировать 10000 строк' in response.get_data(as_text=True)
    result=client.post('/imports/exercises',data={'csrf_token':csrf(),'action':'confirm'},follow_redirects=True)
    assert 'Импортировано строк: 10000.' in result.get_data(as_text=True)
    with db() as conn:
        assert conn.execute('SELECT count(*) AS n FROM exercises WHERE name LIKE %s',(prefix+'-%',)).fetchone()['n']==10000


def test_statement_matches_order_or_subscription_number(client,login,csrf,db):
    login('analyst@fitflow.local','FitFlowAnalyst-2026')
    with db() as conn:
        payment=conn.execute('''SELECT s.subscription_number,p.amount,p.payment_id FROM payments p
            JOIN subscriptions s USING(subscription_id) WHERE p.status='succeeded' LIMIT 1''').fetchone()
    text=f"statement_date,amount,purpose\n2026-01-01,{payment['amount']},{payment['subscription_number']}\n"
    assert 'Импортировать 1 строк' in preview(client,csrf,'statements',text).get_data(as_text=True)
    result=client.post('/imports/statements',data={'csrf_token':csrf(),'action':'confirm'},follow_redirects=True)
    assert 'Импортировано строк: 1.' in result.get_data(as_text=True)
    with db() as conn:
        line=conn.execute('SELECT payment_id,match_status FROM bank_statement_lines WHERE purpose=%s ORDER BY line_id DESC LIMIT 1',
                          (payment['subscription_number'],)).fetchone()
    assert line == {'payment_id':payment['payment_id'],'match_status':'matched'}
