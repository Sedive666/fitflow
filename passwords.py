"""Argon2 для новых паролей; совместимость с прежними хешами Werkzeug."""
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from werkzeug.security import check_password_hash

_hasher = PasswordHasher()


def hash_password(password):
    return _hasher.hash(password)


def verify_password(encoded, password):
    if encoded.startswith('$argon2'):
        try:
            return _hasher.verify(encoded, password)
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False
    try:
        return check_password_hash(encoded, password)
    except (ValueError, TypeError):
        return False


def needs_upgrade(encoded):
    if not encoded.startswith('$argon2'):
        return True
    try:
        return _hasher.check_needs_rehash(encoded)
    except InvalidHashError:
        return False
