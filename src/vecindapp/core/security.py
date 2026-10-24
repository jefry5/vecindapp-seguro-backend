"""Primitivas criptográficas con la biblioteca estándar, sin dependencias nuevas.

- Contraseñas: scrypt con sal aleatoria. Los parámetros viajan dentro del
  hash, así que se pueden endurecer después sin invalidar los existentes.
- Tokens y códigos (sesión, invitación, desafío, recuperación): son
  aleatorios de alta entropía y se guardan como SHA-256, que permite
  buscarlos por igualdad. El valor en claro solo lo recibe el cliente.
"""

import base64
import hashlib
import hmac
import secrets

_SCHEME = "scrypt"
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_KEY_BYTES = 32
_SALT_BYTES = 16


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(_SALT_BYTES)
    key = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_KEY_BYTES,
    )
    return "$".join(
        (_SCHEME, str(_SCRYPT_N), str(_SCRYPT_R), str(_SCRYPT_P), _b64(salt), _b64(key))
    )


def verify_password(password: str, stored: str) -> bool:
    """Compara en tiempo constante. Un hash mal formado nunca valida."""
    try:
        scheme, n, r, p, salt, key = stored.split("$")
        if scheme != _SCHEME:
            return False
        expected = base64.b64decode(key, validate=True)
        candidate = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt, validate=True),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(candidate, expected)


def new_token(nbytes: int = 32) -> str:
    """Secreto opaco para sesiones y enlaces de recuperación."""
    return secrets.token_urlsafe(nbytes)


def hash_secret(value: str) -> str:
    """SHA-256 en hexadecimal (64 caracteres), el formato de las columnas ``*_hash``."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
