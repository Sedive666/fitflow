"""Локальные ключи: переменные среды пользователя и отдельная DPAPI-копия Windows."""
import base64
import json
import os
import secrets
from pathlib import Path
from cryptography.fernet import Fernet
from privacy import PersonalDataCipher, PrivacyKeysError

NAMES=('FITFLOW_PII_KEY','FITFLOW_EMAIL_HMAC_KEY')

def _dpapi(data, decrypt=False):
    if os.name!='nt': raise PrivacyKeysError('На этой системе задайте оба ключа в переменных окружения.')
    import ctypes
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_=[('size',wintypes.DWORD),('data',ctypes.POINTER(ctypes.c_ubyte))]
    buffer=ctypes.create_string_buffer(data)
    source=Blob(len(data),ctypes.cast(buffer,ctypes.POINTER(ctypes.c_ubyte)))
    output=Blob()
    crypt=ctypes.windll.crypt32
    if decrypt:
        ok=crypt.CryptUnprotectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(output))
    else:
        ok=crypt.CryptProtectData(ctypes.byref(source),None,None,None,None,1,ctypes.byref(output))
    if not ok: raise PrivacyKeysError('Не удалось защитить или открыть резервную копию ключей Windows.')
    try: return ctypes.string_at(output.data,output.size)
    finally:
        free=ctypes.windll.kernel32.LocalFree
        free.argtypes=[ctypes.c_void_p]
        free.restype=ctypes.c_void_p
        free(output.data)

def backup_path():
    base=os.environ.get('LOCALAPPDATA')
    if not base: raise PrivacyKeysError('Не найдена папка локальных данных Windows.')
    return Path(base)/'FitFlow'/'privacy-keys.dpapi'

def _read_registry():
    if os.name!='nt': return (None,None)
    import winreg
    values=[]
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment',0,winreg.KEY_READ) as key:
            for name in NAMES:
                try: values.append(winreg.QueryValueEx(key,name)[0])
                except FileNotFoundError: values.append(None)
    except FileNotFoundError: return (None,None)
    return tuple(values)

def _write_registry(values):
    if os.name!='nt': raise PrivacyKeysError('Задайте оба ключа в переменных окружения.')
    import winreg
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,'Environment',0,winreg.KEY_SET_VALUE) as key:
        for name,value in zip(NAMES,values): winreg.SetValueEx(key,name,0,winreg.REG_SZ,value)

def load_keys(allow_create=False):
    values=tuple(os.environ.get(name) for name in NAMES)
    if any(values) and not all(values): raise PrivacyKeysError('Заданы не оба ключа персональных данных.')
    if not any(values):
        values=_read_registry()
        if any(values) and not all(values): raise PrivacyKeysError('В окружении Windows отсутствует один из ключей.')
    if not any(values) and os.name=='nt':
        path=backup_path()
        if path.exists():
            try:
                data=json.loads(_dpapi(path.read_bytes(),decrypt=True).decode('utf-8'))
                values=tuple(data[name] for name in NAMES)
            except (OSError,ValueError,KeyError,UnicodeError) as error:
                raise PrivacyKeysError('Не удалось прочитать резервную копию ключей.') from error
            PersonalDataCipher(*values)
            _write_registry(values)
    if not any(values):
        if not allow_create: raise PrivacyKeysError('Ключи персональных данных отсутствуют; нельзя открывать зашифрованную базу.')
        if os.name!='nt': raise PrivacyKeysError('Задайте оба ключа в переменных окружения.')
        values=(Fernet.generate_key().decode('ascii'),base64.urlsafe_b64encode(secrets.token_bytes(32)).decode('ascii'))
        path=backup_path(); path.parent.mkdir(parents=True,exist_ok=True)
        blob=_dpapi(json.dumps(dict(zip(NAMES,values))).encode('utf-8'))
        try:
            with path.open('xb') as stream: stream.write(blob)
        except FileExistsError as error:
            raise PrivacyKeysError('Резервная копия ключей уже существует; новые ключи не создаются.') from error
        _write_registry(values)
    cipher=PersonalDataCipher(*values)
    for name,value in zip(NAMES,values): os.environ[name]=value
    return cipher
