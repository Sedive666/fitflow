from conftest import email_hash
import hashlib
import io
from PIL import Image


def test_scoped_token_expiry_revocation_and_media(client, db):
    token='test-token-secret-12345678901234567890'
    digest=hashlib.sha256(token.encode()).hexdigest()
    with db() as conn:
        blogger=conn.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash('blogger@fitflow.local'),)).fetchone()
        workout=conn.execute('SELECT workout_id FROM workouts ORDER BY workout_id LIMIT 1').fetchone()
        ident=conn.execute('''INSERT INTO api_tokens(user_id,token_hash,scopes,expires_at)
            VALUES(%s,%s,'catalog:read workout:write',now()+interval '1 day') RETURNING token_id''',
            (blogger['user_id'],digest)).fetchone()['token_id']
    headers={'Authorization':'Bearer '+token}
    assert len(client.get('/api/v1/courses',headers=headers).json['data']) == 8
    assert client.get('/api/v1/me/orders',headers=headers).status_code == 403
    photo=io.BytesIO();Image.new('RGB',(16,16),'red').save(photo,format='PNG');photo.seek(0)
    response=client.post('/api/v1/workout-media',headers=headers,data={'title':'Фото',
        'workout_id':str(workout['workout_id']),'photo':(photo,'photo.png')},content_type='multipart/form-data')
    assert response.status_code == 201
    edited=client.put(f"/api/v1/workout-media/{response.json['media_id']}",headers=headers,
                      json={'title':'Изменённое фото','workout_id':workout['workout_id']})
    assert edited.status_code == 200
    assert client.delete(f"/api/v1/workout-media/{response.json['media_id']}",headers=headers).status_code == 204
    with db() as conn:
        conn.execute("UPDATE api_tokens SET scopes='catalog:read' WHERE token_id=%s",(ident,))
    assert client.post('/api/v1/workout-media',headers=headers).status_code == 403
    with db() as conn:
        conn.execute('UPDATE api_tokens SET is_revoked=TRUE WHERE token_id=%s',(ident,))
    assert client.get('/api/v1/courses',headers=headers).status_code == 401
    with db() as conn:
        conn.execute("UPDATE api_tokens SET is_revoked=FALSE,expires_at=now()-interval '1 day' WHERE token_id=%s",(ident,))
    assert client.get('/api/v1/courses',headers=headers).status_code == 401


def test_admin_creates_token_and_only_hash_is_stored(client,login,csrf,db):
    login('admin@fitflow.local','FitFlowAdmin-2026')
    client.get('/admin/tokens')
    with db() as conn:
        blogger=conn.execute('SELECT user_id FROM users WHERE email_hmac=%s', (email_hash('blogger@fitflow.local'),)).fetchone()
    response=client.post('/admin/tokens',data={'csrf_token':csrf(),'user_id':blogger['user_id'],
        'days':'30','scope':'catalog:read'})
    assert response.status_code == 200 and response.headers['Cache-Control']=='no-store'
    with db() as conn:
        item=conn.execute('SELECT token_hash FROM api_tokens WHERE user_id=%s ORDER BY token_id DESC LIMIT 1',
                          (blogger['user_id'],)).fetchone()
        assert len(item['token_hash']) == 64
        assert conn.execute("""SELECT count(*) AS n FROM audit_log WHERE table_name='api_tokens'
            AND (old_values ? 'token_hash' OR new_values ? 'token_hash')""").fetchone()['n'] == 0
