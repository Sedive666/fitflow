def test_analyst_report_and_exports_require_role(client,login):
    assert login('analyst@fitflow.local','FitFlowAnalyst-2026').status_code == 302
    report=client.get('/analytics')
    assert report.status_code == 200 and 'Выручка за период' in report.get_data(as_text=True)
    csv=client.get('/analytics/revenue.csv')
    assert csv.status_code == 200 and csv.content_type.startswith('text/csv')
    png=client.get('/analytics/revenue.png')
    assert png.status_code == 200 and png.data.startswith(b'\x89PNG')
    for kind in ('line','share'):
        chart=client.get('/analytics/figure/'+kind+'.png')
        assert chart.status_code==200 and chart.data.startswith(b'\x89PNG')
    assert client.get('/analytics?start=bad').status_code == 400
    with client.session_transaction() as state:
        state.clear()
    login('member@fitflow.local','FitFlowUser-2026')
    assert client.get('/analytics').status_code == 403
    assert client.get('/analytics/revenue.csv').status_code == 403
