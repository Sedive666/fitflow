import base64, os
import pytest
from cryptography.fernet import Fernet
from database import connect, database_url, test_schema as isolated_schema
from privacy import PersonalDataCipher, PrivacyKeysError
from privacy_migration import migrate_personal_data,verify_keys


def new_cipher():
    return PersonalDataCipher(Fernet.generate_key(),base64.urlsafe_b64encode(os.urandom(32)))


def test_real_migration_preserves_accounts_and_rejects_wrong_keys():
    url=database_url(test=True); cipher=new_cipher()
    with isolated_schema(url) as schema:
        with connect(url,schema) as conn:
            # В отдельной тестовой схеме воспроизводим состояние до миграции.
            current=PersonalDataCipher.from_environment()
            encrypted=conn.execute('SELECT user_id,email,full_name,phone FROM users').fetchall()
            conn.execute('DROP TABLE pii_key_metadata')
            conn.execute('ALTER TABLE users ALTER COLUMN email_hmac DROP NOT NULL')
            for row in encrypted:
                conn.execute('UPDATE users SET email=%s,full_name=%s,phone=%s,email_hmac=NULL WHERE user_id=%s',
                    (current.decrypt(row['email']),current.decrypt(row['full_name']),current.decrypt(row['phone']),row['user_id']))
            before=conn.execute('SELECT user_id,email,full_name,phone,password_hash FROM users ORDER BY user_id').fetchall()
            assert migrate_personal_data(conn,cipher) is True
            after=conn.execute('SELECT user_id,email,full_name,phone,password_hash,email_hmac FROM users ORDER BY user_id').fetchall()
            assert len(before)==len(after)
            for old,new in zip(before,after):
                assert new['email'] != old['email'] and new['full_name'] != old['full_name']
                assert cipher.decrypt(new['email'])==old['email'] and cipher.decrypt(new['full_name'])==old['full_name']
                assert cipher.decrypt(new['phone'])==old['phone'] and new['password_hash']==old['password_hash']
                assert new['email_hmac']==cipher.email_digest(old['email'])
            verify_keys(conn,cipher)
            assert migrate_personal_data(conn,cipher) is False
            with pytest.raises(PrivacyKeysError): verify_keys(conn,new_cipher())