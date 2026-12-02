from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class ErrorCifrado(Exception):
    pass


def cifrar(texto):
    return Fernet(settings.CLAVE_MAESTRA).encrypt(texto.encode()).decode()


def descifrar(cifrado):
    try:
        return Fernet(settings.CLAVE_MAESTRA).decrypt(cifrado.encode()).decode()
    except InvalidToken as e:
        raise ErrorCifrado("No se puede descifrar: la CLAVE_MAESTRA no es la original") from e
