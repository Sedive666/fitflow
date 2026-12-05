from conftest import email_hash, new_test_user
def test_settings_save_theme_and_default_catalog_filter(client,login,csrf,db):
    from uuid import uuid4
    from passwords import hash_password
    email=uuid4().hex+'@test.local'
    with db() as conn:
        new_test_user(conn,email,'Проверка',hash_password('Password123'),role='user')
    login(email,'Password123')
    client.get('/settings')
    data={'csrf_token':csrf(),'theme':'light','language':'ru','date_format':'DD.MM.YYYY',
          'currency':'RUB','decimal_sep':',','units':'kg','page_size':'10',
          'default_search':'Мобильность','default_level':'beginner'}
    result=client.post('/settings',data=data,follow_redirects=True)
    assert 'Настройки сохранены' in result.get_data(as_text=True)
    home=client.get('/').get_data(as_text=True)
    assert 'theme-light' in home and 'Мобильность и баланс' in home and 'Домашние тренировки' not in home
    with db() as conn:
        row=conn.execute('SELECT us.page_size,us.saved_filters FROM user_settings us JOIN users u USING(user_id)\n            WHERE u.email_hmac=%s', (email_hash(email),)).fetchone()
    assert row['page_size']==10 and row['saved_filters']['catalog']['q']=='Мобильность'


def test_catalog_search_is_parameterized_and_guest_policy_holds(client):
    result=client.get('/',query_string={'q':"' OR 1=1 --"})
    assert result.status_code==200
    assert 'Курсы не найдены' in result.get_data(as_text=True)
