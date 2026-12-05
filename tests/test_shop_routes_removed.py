def test_shop_pages_and_api_are_not_available(client):
    for url in ('/shop','/shop/1','/cart','/orders','/orders/1',
                '/api/v1/products','/api/v1/me/orders'):
        assert client.get(url).status_code == 404


def test_catalog_and_subscription_pages_have_no_shop_links(client):
    for url in ('/','/subscription'):
        response=client.get(url)
        assert response.status_code == 200
        text=response.get_data(as_text=True).lower()
        assert 'спортпит' not in text and 'корзина' not in text


def test_analytics_keeps_subscription_revenue(client,login):
    login('analyst@fitflow.local','FitFlowAnalyst-2026')
    page=client.get('/analytics')
    assert page.status_code == 200
    text=page.get_data(as_text=True).lower()
    assert 'подписки' in text and 'магазин' not in text and 'продажи товаров' not in text
    csv=client.get('/analytics/revenue.csv')
    assert csv.status_code == 200 and 'Магазин' not in csv.get_data(as_text=True)