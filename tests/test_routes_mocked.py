"""Быстрые проверки маршрутов без PostgreSQL (имитация запросов к БД).

Не заменяют интеграционные тесты на PostgreSQL! Они полезны для проверки
логики авторизации и шаблонов в любом окружении.
"""
from contextlib import contextmanager
from datetime import date
from uuid import uuid4

import pytest
from werkzeug.security import generate_password_hash
from passwords import verify_password as check_password_hash

import app as app_module


class Result:
    def __init__(self, value=None, rows=None):
        self.value = value
        self.rows = rows if rows is not None else ([value] if value is not None else [])
    def fetchone(self):
        return self.value
    def fetchall(self):
        return self.rows


@pytest.fixture
def fake_site(monkeypatch):
    courses=[]
    for i, (code,kind) in enumerate([
        ('FREE-START','free'), ('MOVE-BETTER','free'), ('FREE-ENERGY','free'),
        ('FREE-CORE','free'), ('FREE-LEGS','free'), ('GYM-POWER','premium'),
        ('GYM-BACK','premium'), ('GYM-PROGRESS','premium')],1):
        courses.append({'course_id':i,'course_code':code,'access_level':kind,
            'title':code,'level':'beginner','goal':'Проверка', 'description':'Описание курса',
            'cover_image':None,'is_published':True,'exercise_names':['Планка']})
    accounts={
        'member@fitflow.local': {'user_id':1,'email':'member@fitflow.local',
            'role':'user','password_hash':generate_password_hash('Member1234')},
        'premium@fitflow.local': {'user_id':2,'email':'premium@fitflow.local',
            'role':'user','password_hash':generate_password_hash('Premium1234')},
    }

    class Connection:
        def execute(self, query, params=()):
            norm=' '.join(query.split()).lower()
            if "set_config('app.correlation_id'" in norm or norm.startswith('select write_audit'):
                return Result()
            if "set_config('app.user_id'" in norm:
                return Result()
            if 'select u.user_id, u.full_name, r.name as role' in norm:
                account=next((a for a in accounts.values() if a['user_id']==params[0]),None)
                return Result({'user_id':account['user_id'],'full_name':__import__('privacy').PersonalDataCipher.from_environment().encrypt('Проверка'),
                               'role':account['role']} if account else None)
            if 'select c.*, array(' in norm:
                return Result(rows=[x for x in courses if params[0] or x['course_code'] in params[1]])
            if 'select * from courses where is_published and course_id' in norm:
                return Result(next((x for x in courses if x['course_id']==params[0]),None))
            if 'from subscriptions s join subscription_plans p using (plan_id)' in norm and 'select exists' in norm:
                return Result({'allowed':params[0]==2})
            if 'from active_subscriptions where user_id' in norm and 'select exists' in norm:
                return Result({'allowed':params[0]==2})
            if 'from workouts w left join workout_exercises' in norm:
                return Result(rows=[{'workout_id':params[0], 'title':'Первый день', 'day_number':1,
                    'name':'Планка','technique':'Держите корпус прямо','equipment':None,
                    'sets':3,'reps':30,'rest_seconds':40}])
            if 'from workout_sessions s join exercise_sessions' in norm:
                return Result(rows=[])
            if 'from workout_ratings' in norm or 'select workout_id from workout_progress where user_id=' in norm:
                return Result(rows=[])
            if 'from blog_videos where course_id=' in norm:
                return Result(rows=[])
            if 'select user_id, password_hash from users where email' in norm:
                cipher=__import__('privacy').PersonalDataCipher.from_environment(); acc=next((a for email,a in accounts.items() if cipher.email_digest(email)==params[0]),None);return Result({'user_id':acc['user_id'],'password_hash':acc['password_hash']} if acc else None)
            if norm.startswith('update users set password_hash='):
                password_hash, user_id, old_hash = params
                account=next((a for a in accounts.values() if a['user_id']==user_id and a['password_hash']==old_hash),None)
                if account: account['password_hash']=password_hash
                return Result()
            if norm.startswith('insert into users'):
                encrypted_email, digest, password_hash, encrypted_name = params
                cipher=__import__('privacy').PersonalDataCipher.from_environment()
                email=cipher.decrypt(encrypted_email); name=cipher.decrypt(encrypted_name)
                if email in accounts:
                    from psycopg import errors
                    raise errors.UniqueViolation('duplicate')
                user_id=max(a['user_id'] for a in accounts.values())+1
                accounts[email]={'user_id':user_id,'email':email,'password_hash':password_hash,
                                 'role':'user'}
                return Result({'user_id':user_id})
            if norm.startswith('insert into user_settings'):
                return Result()
            if 'select distinct e.name from exercises' in norm:
                return Result(rows=[{'name':'Тяга верхнего блока', 'workout_id':1}])
            if 'select distinct e.name, w.workout_id from exercises' in norm:
                return Result(rows=[{'name':'Тяга верхнего блока', 'workout_id':1}])
            if 'select check_workout_access' in norm:
                return Result({'allowed':True})
            if norm.startswith('select * from courses where course_id='):
                return Result(next((x for x in courses if x['course_id']==params[0]),None))
            raise AssertionError('Mock does not support '+norm[:120])

    @contextmanager
    def fake_connect(*args,**kwargs):
        yield Connection()
    monkeypatch.setattr(app_module,'connect',fake_connect)
    instance=app_module.create_app({'TESTING':True,'SECRET_KEY':'mock-tests'})
    return instance, courses, accounts


def sign_in(client,email,password):
    client.get('/login')
    with client.session_transaction() as state:
        token=state['csrf_token']
    return client.post('/login',data={'csrf_token':token,'email':email,'password':password})


def test_guest_sees_three_original_courses_with_correct_access(fake_site):
    instance,courses,_=fake_site
    client=instance.test_client()
    page=client.get('/').get_data(as_text=True)
    originals={'FREE-START','MOVE-BETTER','GYM-POWER'}
    assert page.count('class="course-card"')==3
    assert 'Два бесплатных курса можно пройти без регистрации' in page
    for course in courses:
        detail=client.get(f"/courses/{course['course_id']}", follow_redirects=False)
        if course['course_code'] in originals:
            assert course['course_code'] in page
            assert detail.status_code==200
            body=detail.get_data(as_text=True)
            if course['access_level']=='free':
                assert 'Первый день' in body
            else:
                assert 'Программа доступна по платной подписке' in body
                assert 'Первый день' not in body
        else:
            assert course['course_code'] not in page
            assert detail.status_code==303
            assert detail.headers['Location'].startswith('/login')


def test_member_and_paid_access(fake_site):
    instance,courses,_=fake_site
    client=instance.test_client()
    assert sign_in(client,'member@fitflow.local','Member1234').status_code==302
    assert client.get('/').get_data(as_text=True).count('class="course-card"')==8
    for c in courses:
        page=client.get(f"/courses/{c['course_id']}").get_data(as_text=True)
        if c['access_level']=='free': assert 'Первый день' in page
        else: assert 'Программа доступна по платной подписке' in page
    with client.session_transaction() as state: state.clear()
    assert sign_in(client,'premium@fitflow.local','Premium1234').status_code==302
    for c in courses:
        assert 'Первый день' in client.get(f"/courses/{c['course_id']}").get_data(as_text=True)


def test_register_account_auto_login_and_hash(fake_site):
    instance,_,accounts=fake_site
    client=instance.test_client()
    client.get('/register')
    with client.session_transaction() as state: token=state['csrf_token']
    email=f"test-{uuid4().hex}@example.test"
    result=client.post('/register',data={'csrf_token':token,'email':email,
        'full_name':'Новый пользователь','password':'Strongpass123',
        'confirm_password':'Strongpass123','pd_consent':'yes'})
    assert result.status_code==303
    assert email in accounts
    assert accounts[email]['password_hash']!='Strongpass123'
    assert check_password_hash(accounts[email]['password_hash'],'Strongpass123')
    assert client.get('/').get_data(as_text=True).count('class="course-card"')==8


def test_register_rejects_mismatched_password(fake_site):
    instance,_,accounts=fake_site
    client=instance.test_client()
    client.get('/register')
    with client.session_transaction() as state: token=state['csrf_token']
    response=client.post('/register',data={'csrf_token':token,'email':'bad@example.test',
        'full_name':'Новичок','password':'Strongpass123',
        'confirm_password':'Wrongpass123','pd_consent':'yes'})
    assert response.status_code==422
    assert 'Пароли не совпадают' in response.get_data(as_text=True)
    assert 'bad@example.test' not in accounts


def test_protected_clip_blocks_guest_and_member(fake_site):
    instance, courses, _ = fake_site
    client = instance.test_client()
    premium_course = next(c for c in courses if c['course_code']=='GYM-BACK')
    url = f"/courses/{premium_course['course_id']}/clips/lat-pull-down.mp4"
    assert client.get(url).status_code == 303
    assert sign_in(client,'member@fitflow.local','Member1234').status_code == 302
    assert client.get(url).status_code == 403
    with client.session_transaction() as state:
        state.clear()
    assert sign_in(client,'premium@fitflow.local','Premium1234').status_code == 302
    assert client.get(url).status_code == 403
    with client.session_transaction() as state:
        state['started_workouts'] = [1]
    resp = client.get(url)
    assert resp.status_code == 200 and resp.mimetype=='video/mp4'


def test_registration_requires_csrf(fake_site):
    instance, _, accounts = fake_site
    client = instance.test_client()
    response = client.post('/register',data={'email':'csrf@example.test','password':'Strongpass123'})
    assert response.status_code == 400
    assert 'csrf@example.test' not in accounts


def test_direct_free_link_returns_to_course_after_login(fake_site):
    instance, courses, _ = fake_site
    client=instance.test_client()
    course=next(c for c in courses if c['course_code']=='FREE-ENERGY')
    initial=client.get(f"/courses/{course['course_id']}")
    assert initial.status_code==303
    signin=client.get(initial.headers['Location'])
    assert signin.status_code==200
    with client.session_transaction() as state:
        token=state['csrf_token']
    resp=client.post('/login',data={'csrf_token':token,
        'email':'member@fitflow.local','password':'Member1234',
        'next_course':str(course['course_id'])})
    assert resp.status_code==302
    assert resp.headers['Location'].endswith(f"/courses/{course['course_id']}")
    assert 'Первый день' in client.get(resp.headers['Location']).get_data(as_text=True)
