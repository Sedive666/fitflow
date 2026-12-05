import base64, os
import pytest
from cryptography.fernet import Fernet
from privacy import PrivacyKeysError
from privacy_key_backup import pack_keys,unpack_keys


def test_portable_key_backup_encrypts_and_checks_password():
    keys=(Fernet.generate_key().decode(),base64.urlsafe_b64encode(os.urandom(32)).decode())
    blob=pack_keys(keys,'long secure passphrase')
    assert all(value.encode() not in blob for value in keys)
    assert unpack_keys(blob,'long secure passphrase')==keys
    with pytest.raises(PrivacyKeysError): unpack_keys(blob,'wrong secure passphrase')
    with pytest.raises(PrivacyKeysError): pack_keys(keys,'short')