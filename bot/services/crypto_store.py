from bot.config import config
from cryptography.fernet import Fernet, InvalidToken


def _get_cipher() -> Fernet:
    key = config.SECRET_KEY.encode()
    return Fernet(key)


def encrypt_value(value: str) -> str:
    if not value:
        return value
    cipher = _get_cipher()
    token = cipher.encrypt(value.encode())
    return token.decode()


def decrypt_value(value: str) -> str:
    if not value:
        return value
    if not value.startswith("enc:"):
        return value
    raw = value[4:]
    cipher = _get_cipher()
    try:
        data = cipher.decrypt(raw.encode())
        return data.decode()
    except InvalidToken:
        return value
