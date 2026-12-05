from conftest import email_hash, new_test_user
import io
from pathlib import Path
from PIL import Image
from passwords import hash_password
from uuid import uuid4


def picture():
    stream = io.BytesIO()
    Image.new('RGB', (40, 40), 'red').save(stream, format='PNG')
    stream.seek(0)
    return stream


def test_blogger_attaches_files_and_unauthorized_users_cannot_edit(client, csrf, db):
    with db() as conn:
        blogger = conn.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash('blogger@fitflow.local'),)).fetchone()
        workout = conn.execute("""SELECT w.workout_id,c.course_id FROM workouts w JOIN courses c USING(course_id)
            WHERE c.course_code='GYM-POWER' ORDER BY w.position LIMIT 1""").fetchone()
    with client.session_transaction() as state:
        state['user_id'] = blogger['user_id']
    assert client.get('/workout-media').status_code == 200
    video = (Path(__file__).resolve().parents[1] / 'media/exercises/lat-pull-down.mp4').read_bytes()
    response = client.post('/workout-media', data={'csrf_token':csrf(),'title':'Техника',
        'workout_id':str(workout['workout_id']), 'photo':(picture(),'photo.png'),
        'video':(io.BytesIO(video),'demo.mp4')}, content_type='multipart/form-data', follow_redirects=True)
    assert 'Материал добавлен к тренировке' in response.get_data(as_text=True)
    with db() as conn:
        media = conn.execute('''SELECT video_id,video_url,cover_image,duration_seconds FROM blog_videos
            WHERE author_id=%s AND workout_id=%s''', (blogger['user_id'],workout['workout_id'])).fetchone()
    assert media['duration_seconds'] > 0 and media['video_url'] and media['cover_image']
    assert client.get(f"/workout-media/{media['video_id']}/video").status_code == 200
    assert client.get(f"/workout-media/{media['video_id']}/photo").status_code == 200
    edited = client.post(f"/workout-media/{media['video_id']}/edit", data={'csrf_token':csrf(),
        'title':'Новое название','workout_id':str(workout['workout_id'])}, follow_redirects=True)
    assert 'Материал сохранён' in edited.get_data(as_text=True)
    with db() as conn:
        assert conn.execute('SELECT title FROM blog_videos WHERE video_id=%s', (media['video_id'],)).fetchone()['title'] == 'Новое название'
        other=new_test_user(conn,f'{uuid4().hex}@test.local','Другой блогер',hash_password('Password123'),role='blogger')
    with client.session_transaction() as state:
        state['user_id'] = other['user_id']
    assert client.get(f"/workout-media/{media['video_id']}/edit").status_code == 404
    with client.session_transaction() as state:
        state.clear()
    assert client.get(f"/workout-media/{media['video_id']}/video").status_code == 403
    client.get('/login')
    response = client.post('/login', data={'csrf_token':csrf(),'email':'member@fitflow.local','password':'FitFlowUser-2026'})
    assert response.status_code == 302
    assert client.get('/workout-media').status_code == 403
    assert client.post(f"/workout-media/{media['video_id']}/delete", data={'csrf_token':csrf()}).status_code == 403


def test_blogger_rejects_invalid_upload_without_creating_record(client, csrf, db):
    with db() as conn:
        blogger = conn.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash('blogger@fitflow.local'),)).fetchone()
        workout = conn.execute('SELECT workout_id FROM workouts ORDER BY workout_id LIMIT 1').fetchone()
        before = conn.execute('SELECT count(*) AS n FROM blog_videos').fetchone()['n']
    with client.session_transaction() as state:
        state['user_id'] = blogger['user_id']
    client.get('/workout-media')
    response = client.post('/workout-media', data={'csrf_token':csrf(),'title':'Материал',
        'workout_id':str(workout['workout_id']),'video':(io.BytesIO(b'invalid'),'wrong.mp4')},
        content_type='multipart/form-data')
    assert 'Поддерживаются только файлы MP4' in response.get_data(as_text=True)
    with db() as conn:
        assert conn.execute('SELECT count(*) AS n FROM blog_videos').fetchone()['n'] == before
