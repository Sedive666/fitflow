import csv, io


def test_examples_are_role_protected_and_match_headers(client,login):
    assert client.get('/imports/statistics/example.csv').status_code==303
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/imports/statistics/example.csv').status_code==403
    with client.session_transaction() as state: state.clear()
    login('analyst@fitflow.local','FitFlowAnalyst-2026')
    response=client.get('/imports/statistics/example.csv')
    assert response.status_code==200
    rows=list(csv.reader(io.StringIO(response.get_data(as_text=True).lstrip('\ufeff'))))
    assert rows[0]==['user_id','workout_id','completed_at'] and len(rows)==2
    assert client.get('/imports/exercises/example.csv').status_code==403