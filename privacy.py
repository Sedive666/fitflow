"""Шифрование персональных данных и поиск почты без хранения открытого адреса."""
import base64
import hashlib
import hmac
import os
from cryptography.fernet import Fernet, InvalidToken

PREFIX='F1:'

class PrivacyKeysError(RuntimeError):
    pass

class PersonalDataCipher:
    def __init__(self, encryption_key, lookup_key):
        try:
            self.fernet=Fernet(encryption_key.encode('ascii') if isinstance(encryption_key,str) else encryption_key)
            self.lookup_key=base64.b64decode(lookup_key.encode('ascii') if isinstance(lookup_key,str) else lookup_key,altchars=b'-_',validate=True)
            if len(self.lookup_key)!=32: raise ValueError('invalid lookup key')
        except (ValueError,TypeError,UnicodeError) as error:
            raise PrivacyKeysError('Ключи персональных данных неверны или отсутствуют.') from error

    @classmethod
    def from_environment(cls):
        return cls(os.environ.get('FITFLOW_PII_KEY',''),os.environ.get('FITFLOW_EMAIL_HMAC_KEY',''))

    def encrypt(self,value):
        if value is None: return None
        if not isinstance(value,str): raise TypeError('Expected text')
        return PREFIX+self.fernet.encrypt(value.encode('utf-8')).decode('ascii')

    def decrypt(self,value):
        if value is None: return None
        if not isinstance(value,str) or not value.startswith(PREFIX):
            raise PrivacyKeysError('Данные не имеют ожидаемого формата шифрования.')
        try: return self.fernet.decrypt(value[len(PREFIX):].encode('ascii')).decode('utf-8')
        except (InvalidToken,UnicodeError,ValueError) as error:
            raise PrivacyKeysError('Не удалось расшифровать данные: проверьте ключ.') from error

    def email_digest(self,email):
        if not isinstance(email,str): raise TypeError('Expected email text')
        return hmac.new(self.lookup_key,email.strip().lower().encode('utf-8'),hashlib.sha256).hexdigest()
