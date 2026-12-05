import os

import pytest
from playwright.sync_api import expect, sync_playwright

from database import ADMIN_EMAIL, ADMIN_PASSWORD


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path=os.environ.get("FITFLOW_CHROMIUM_PATH"),
            headless=os.environ.get("FITFLOW_HEADED") != "1",
        )
        try:
            yield browser.new_page(viewport={"width": 1366, "height": 768})
        finally:
            browser.close()


def test_catalog_and_course(page, live_url):
    page.goto(live_url)
    expect(page.get_by_role("heading", name="FITFLOW", exact=True)).to_be_visible()
    page.get_by_role("link", name="Смотреть курсы").click()
    expect(page.get_by_role("heading", name="Курсы", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Домашние тренировки", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Мобильность и баланс", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Энергия за 20 минут", exact=True)).to_have_count(0)
    expect(page.get_by_role("heading", name="Сильная спина PRO", exact=True)).to_have_count(0)
    page.get_by_role("link", name="Подробнее: Силовые тренировки в зале").click()
    expect(page.get_by_role("heading", name="Силовые тренировки в зале", exact=True)).to_be_visible()
    page.get_by_role("link", name="Посмотреть тарифы").first.click()
    expect(page.get_by_role("heading", name="Подписка", exact=True)).to_be_visible()


def test_checkout_heading_fits_screen(page, live_url):
    from database import MEMBER_EMAIL, MEMBER_PASSWORD
    page.goto(live_url + '/login')
    page.get_by_label('Электронная почта').fill(MEMBER_EMAIL)
    page.get_by_label('Пароль', exact=True).fill(MEMBER_PASSWORD)
    page.get_by_role('button', name='Войти', exact=True).click()
    page.goto(live_url + '/subscription')
    page.locator('.tariff button').first.click()
    for width in (320, 375, 768, 1440):
        page.set_viewport_size({'width': width, 'height': 900})
        heading = page.locator('h1')
        assert heading.evaluate('(el) => el.getBoundingClientRect().height <= parseFloat(getComputedStyle(el).lineHeight) * 1.2')
        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')


def test_pages_fit_mobile_and_desktop(page, live_url, db):
    from database import MEMBER_EMAIL, MEMBER_PASSWORD
    with db() as conn:
        courses = conn.execute('SELECT course_id FROM courses WHERE is_published').fetchall()
    page.goto(live_url + '/login')
    page.get_by_label('Электронная почта').fill(MEMBER_EMAIL)
    page.get_by_label('Пароль', exact=True).fill(MEMBER_PASSWORD)
    page.get_by_role('button', name='Войти', exact=True).click()
    paths = ['/', '/subscription', '/profile']
    paths += [f"/courses/{course['course_id']}" for course in courses]
    for width in (320, 768, 1440):
        page.set_viewport_size({'width': width, 'height': 900})
        for path in paths:
            page.goto(live_url + path)
            assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), (width, path)


def test_exercise_video_players(page, live_url, db):
    from database import PREMIUM_EMAIL, PREMIUM_PASSWORD
    with db() as conn:
        course_id = conn.execute("SELECT course_id FROM courses WHERE course_code='GYM-POWER'").fetchone()['course_id']
    page.goto(live_url + '/login')
    page.get_by_label('Электронная почта').fill(PREMIUM_EMAIL)
    page.get_by_label('Пароль', exact=True).fill(PREMIUM_PASSWORD)
    page.get_by_role('button', name='Войти', exact=True).click()
    page.goto(f'{live_url}/courses/{course_id}')
    page.get_by_role('button', name='Начать тренировку').first.click()
    video = page.locator('video').first
    video.evaluate('(element) => element.load()')
    page.wait_for_function("""() => {
        const video = document.querySelector('video');
        return video && Number.isFinite(video.duration);
    }""")
    assert 0 < video.evaluate('(element) => element.duration') <= 60
    video.evaluate('(element) => { element.muted = true; return element.play(); }')
    page.wait_for_function("() => document.querySelector('video').currentTime > 0")
    container = page.locator('.video-placeholder').first
    button = container.locator('.video-play')
    expected_id = container.get_attribute('data-youtube')
    button.click()
    assert expected_id in container.locator('iframe').get_attribute('src')


def test_blogger_attaches_photo_to_training(page, live_url):
    import io
    from PIL import Image
    photo = io.BytesIO()
    Image.new('RGB',(24,24),'red').save(photo,format='PNG')
    page.goto(live_url + '/login')
    page.get_by_label('Электронная почта').fill('blogger@fitflow.local')
    page.get_by_label('Пароль', exact=True).fill('FitFlowBlogger-2026')
    page.get_by_role('button',name='Войти',exact=True).click()
    page.get_by_role('link',name='Материалы тренировок').click()
    page.get_by_label('Название материала').fill('Техника упражнения')
    page.get_by_label('Фотография (JPEG, PNG или WebP)').set_input_files(
        {'name':'photo.png','mimeType':'image/png','buffer':photo.getvalue()})
    page.get_by_role('button',name='Добавить к тренировке').click()
    expect(page.get_by_role('status')).to_have_text('Материал добавлен к тренировке.')
    expect(page.get_by_text('Техника упражнения')).to_be_visible()


@pytest.mark.parametrize('email,password,paths',[
    ('admin@fitflow.local','FitFlowAdmin-2026',['/admin','/admin/users-statistics','/admin/audit','/admin/system']),
    ('trainer@fitflow.local','FitFlowTrainer-2026',['/trainer','/trainer/equipment']),
    ('blogger@fitflow.local','FitFlowBlogger-2026',['/workout-media']),
    ('analyst@fitflow.local','FitFlowAnalyst-2026',['/analytics','/imports/statistics']),
    ('member@fitflow.local','FitFlowUser-2026',['/profile','/history','/subscription']),
])
def test_all_role_cabinets_in_browser(page,live_url,email,password,paths):
    page.goto(live_url+'/login')
    page.get_by_label('Электронная почта').fill(email)
    page.get_by_label('Пароль',exact=True).fill(password)
    page.get_by_role('button',name='Войти',exact=True).click()
    for path in paths:
        response=page.goto(live_url+path)
        assert response.status==200, (email,path,response.status)
        assert page.locator('h1').count()>0


def test_exercise_timer_survives_reload_in_browser(page,live_url,db):
    with db() as conn:
        course=conn.execute("SELECT course_id FROM courses WHERE course_code='FREE-START'").fetchone()['course_id']
    page.goto(live_url+'/login')
    page.get_by_label('Электронная почта').fill('premium@fitflow.local')
    page.get_by_label('Пароль',exact=True).fill('FitFlowPremium-2026')
    page.get_by_role('button',name='Войти',exact=True).click()
    page.goto(f'{live_url}/courses/{course}')
    page.get_by_role('button',name='Начать тренировку').first.click()
    page.get_by_role('button',name='Начать упражнение').first.click()
    timer=page.locator('[data-exercise-start]').first
    before=timer.get_attribute('data-exercise-start')
    assert before
    page.reload()
    assert page.locator('[data-exercise-start]').first.get_attribute('data-exercise-start')==before
    exercise=page.locator('form[action$="/finish"]').first
    exercise.locator('input[name="sets"]').fill('3')
    exercise.locator('input[name="reps"]').fill('10')
    exercise.get_by_role('button',name='Завершить упражнение').click()
    expect(page.get_by_text('Последний результат:',exact=False).first).to_be_visible()
    workout=page.locator('form[action$="/complete"]').first
    workout.locator('select[name="wellbeing"]').select_option('4')
    workout.get_by_role('button',name='Завершить тренировку').click()
    page.goto(live_url+'/history')
    assert 'Самочувствие: 4' in page.content()