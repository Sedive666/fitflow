import base64, os
import pytest
from cryptography.fernet import Fernet
from privacy import PrivacyKeysError
from privacy_keys import load_keys, _dpapi


def test_supplied_environment_keys_and_missing_key(monkeypatch):
    monkeypatch.setenv('FITFLOW_PII_KEY',Fernet.generate_key().decode())
    monkeypatch.setenv('FITFLOW_EMAIL_HMAC_KEY',base64.urlsafe_b64encode(os.urandom(32)).decode())
    cipher=load_keys()
    assert cipher.decrypt(cipher.encrypt('данные'))=='данные'
    monkeypatch.delenv('FITFLOW_EMAIL_HMAC_KEY')
    with pytest.raises(PrivacyKeysError): load_keys()


@pytest.mark.skipif(os.name!='nt',reason='Windows DPAPI only')
def test_windows_protected_backup_roundtrip():
    secret=b'test-only-key-material'
    protected=_dpapi(secret)
    assert secret not in protected and _dpapi(protected,decrypt=True)==secret

@pytest.mark.skipif(os.name!='nt',reason='Windows DPAPI only')
def test_backup_recovers_keys_and_missing_keys_do_not_get_replaced(monkeypatch,tmp_path):
    import json
    import privacy_keys
    for name in privacy_keys.NAMES: monkeypatch.delenv(name,raising=False)
    monkeypatch.setattr(privacy_keys,'_read_registry',lambda:(None,None))
    backup=tmp_path/'privacy-keys.dpapi'
    monkeypatch.setattr(privacy_keys,'backup_path',lambda:backup)
    captured=[]
    monkeypatch.setattr(privacy_keys,'_write_registry',lambda values:captured.append(values))
    with pytest.raises(PrivacyKeysError): privacy_keys.load_keys(allow_create=False)
    expected=(Fernet.generate_key().decode(),base64.urlsafe_b64encode(os.urandom(32)).decode())
    backup.write_bytes(privacy_keys._dpapi(json.dumps(dict(zip(privacy_keys.NAMES,expected))).encode()))
    cipher=privacy_keys.load_keys(allow_create=False)
    assert tuple(os.environ[name] for name in privacy_keys.NAMES)==expected
    assert captured==[expected] and cipher.decrypt(cipher.encrypt('данные'))=='данные'