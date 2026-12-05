"""Атомарная миграция персональных данных; вызывающий управляет транзакцией."""
import hmac
from privacy import PersonalDataCipher, PrivacyKeysError

SENTINEL='FitFlow privacy key check v1'

def verify_keys(conn,cipher):
    row=conn.execute('SELECT encrypted_check,email_check FROM pii_key_metadata WHERE singleton=true').fetchone()
    if not row: raise PrivacyKeysError('Не найдена проверка ключей персональных данных.')
    if cipher.decrypt(row['encrypted_check'])!=SENTINEL or not hmac.compare_digest(row['email_check'],cipher.email_digest(SENTINEL)):
        raise PrivacyKeysError('Ключи персональных данных не соответствуют базе.')

def migrate_personal_data(conn,cipher):
    conn.execute('''CREATE TABLE IF NOT EXISTS pii_key_metadata (
        singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton), encrypted_check text NOT NULL,
        email_check varchar(64) NOT NULL)''')
    if conn.execute('SELECT 1 FROM pii_key_metadata WHERE singleton=true').fetchone():
        verify_keys(conn,cipher)
        return False
    rows=conn.execute('SELECT user_id,email,full_name,phone FROM users ORDER BY user_id FOR UPDATE').fetchall()
    digests=[cipher.email_digest(row['email']) for row in rows]
    if len(set(digests))!=len(digests):
        raise PrivacyKeysError('Найдены совпадающие адреса почты после нормализации; миграция отменена.')
    conn.execute('ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_email')
    conn.execute('ALTER TABLE users ALTER COLUMN email TYPE text')
    conn.execute('ALTER TABLE users ALTER COLUMN full_name TYPE text')
    conn.execute('ALTER TABLE users ALTER COLUMN phone TYPE text')
    conn.execute('ALTER TABLE users ADD COLUMN IF NOT EXISTS email_hmac varchar(64)')
    for row,digest in zip(rows,digests):
        conn.execute('UPDATE users SET email=%s,full_name=%s,phone=%s,email_hmac=%s WHERE user_id=%s',
                     (cipher.encrypt(row['email']),cipher.encrypt(row['full_name']),cipher.encrypt(row['phone']),digest,row['user_id']))
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_users_email_hmac ON users(email_hmac)')
    conn.execute('ALTER TABLE users ALTER COLUMN email_hmac SET NOT NULL')
    conn.execute('INSERT INTO pii_key_metadata(singleton,encrypted_check,email_check) VALUES(true,%s,%s)',
                 (cipher.encrypt(SENTINEL),cipher.email_digest(SENTINEL)))
    return True
