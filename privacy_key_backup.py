"""Отдельная переносимая копия ключей, защищённая паролем пользователя."""
import argparse
import base64
import getpass
import json
import os
import secrets
from pathlib import Path
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from privacy import PersonalDataCipher, PrivacyKeysError
from privacy_keys import NAMES, _dpapi, _read_registry, _write_registry, backup_path, load_keys

def _b64(value): return base64.urlsafe_b64encode(value).decode('ascii')
def _unb64(value): return base64.b64decode(value.encode('ascii'),altchars=b'-_',validate=True)
def _key(password,salt):
    if not isinstance(password,str) or len(password)<12: raise PrivacyKeysError('Пароль копии должен содержать не менее 12 символов.')
    return PBKDF2HMAC(algorithm=hashes.SHA256(),length=32,salt=salt,iterations=600000).derive(password.encode('utf-8'))

def pack_keys(values,password):
    PersonalDataCipher(*values)
    salt=secrets.token_bytes(16); nonce=secrets.token_bytes(12)
    payload=json.dumps(dict(zip(NAMES,values))).encode('utf-8')
    encrypted=AESGCM(_key(password,salt)).encrypt(nonce,payload,b'FitFlow key backup v1')
    return json.dumps({'version':1,'salt':_b64(salt),'nonce':_b64(nonce),'ciphertext':_b64(encrypted)}).encode('utf-8')

def unpack_keys(blob,password):
    if len(blob)>16384: raise PrivacyKeysError('Файл копии ключей слишком большой.')
    try:
        obj=json.loads(blob.decode('utf-8'))
        if obj['version']!=1: raise ValueError('version')
        salt=_unb64(obj['salt']); nonce=_unb64(obj['nonce']); ciphertext=_unb64(obj['ciphertext'])
        if len(salt)!=16 or len(nonce)!=12: raise ValueError('format')
        data=json.loads(AESGCM(_key(password,salt)).decrypt(nonce,ciphertext,b'FitFlow key backup v1').decode('utf-8'))
        values=tuple(data[name] for name in NAMES)
        PersonalDataCipher(*values)
        return values
    except (ValueError,TypeError,KeyError,UnicodeError,InvalidTag) as error:
        raise PrivacyKeysError('Неверный пароль или повреждённая копия ключей.') from error

def install_keys(values):
    PersonalDataCipher(*values)
    if os.name!='nt': raise PrivacyKeysError('На этой системе задайте восстановленные ключи в переменных окружения.')
    env=tuple(os.environ.get(name) for name in NAMES); registry=_read_registry()
    if (any(env) and env!=values) or (any(registry) and registry!=values):
        raise PrivacyKeysError('Уже установлены другие или неполные ключи; замена запрещена.')
    path=backup_path(); path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        try: existing=json.loads(_dpapi(path.read_bytes(),decrypt=True).decode('utf-8'))
        except (OSError,ValueError,UnicodeError) as error: raise PrivacyKeysError('Существующая локальная копия ключей недоступна.') from error
        if tuple(existing.get(name) for name in NAMES)!=values: raise PrivacyKeysError('Существующая локальная копия содержит другие ключи.')
    else:
        with path.open('xb') as stream: stream.write(_dpapi(json.dumps(dict(zip(NAMES,values))).encode('utf-8')))
    _write_registry(values)
    for name,value in zip(NAMES,values): os.environ[name]=value

def main():
    parser=argparse.ArgumentParser(description='Отдельная защищённая копия ключей FitFlow')
    parser.add_argument('action',choices=['export','import']); parser.add_argument('path')
    args=parser.parse_args(); path=Path(args.path).resolve()
    project=Path(__file__).resolve().parent
    if path==project or project in path.parents: raise PrivacyKeysError('Храните копию ключей вне папки проекта.')
    password=getpass.getpass('Пароль копии ключей: ')
    if args.action=='export':
        if password!=getpass.getpass('Повторите пароль: '): raise PrivacyKeysError('Пароли не совпадают.')
        load_keys(allow_create=False)
        values=tuple(os.environ[name] for name in NAMES)
        with path.open('xb') as stream: stream.write(pack_keys(values,password))
        print('Защищённая копия ключей сохранена.')
    else:
        values=unpack_keys(path.read_bytes(),password)
        install_keys(values)
        print('Ключи восстановлены для текущего пользователя Windows.')

if __name__=='__main__':
    try: main()
    except (PrivacyKeysError,OSError) as error: raise SystemExit(str(error)) from None
