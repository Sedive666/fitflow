import base64, os
import pytest
from cryptography.fernet import Fernet
from privacy import PersonalDataCipher, PrivacyKeysError


def test_cipher_hides_personal_data_and_search_is_normalized():
    cipher=PersonalDataCipher(Fernet.generate_key(),base64.urlsafe_b64encode(os.urandom(32)))
    encrypted=cipher.encrypt('Иван Иванов')
    assert 'Иван' not in encrypted and cipher.decrypt(encrypted)=='Иван Иванов'
    assert cipher.encrypt('Иван Иванов')!=encrypted
    assert cipher.email_digest(' USER@Example.COM ') == cipher.email_digest('user@example.com')
    assert cipher.email_digest('user@example.com') != cipher.email_digest('other@example.com')
    assert cipher.encrypt(None) is None and cipher.decrypt(None) is None


def test_wrong_or_missing_keys_fail_closed():
    a=PersonalDataCipher(Fernet.generate_key(),base64.urlsafe_b64encode(os.urandom(32)))
    b=PersonalDataCipher(Fernet.generate_key(),base64.urlsafe_b64encode(os.urandom(32)))
    with pytest.raises(PrivacyKeysError): b.decrypt(a.encrypt('секрет'))
    with pytest.raises(PrivacyKeysError): PersonalDataCipher('','')
    with pytest.raises(PrivacyKeysError): a.decrypt('открытый текст')