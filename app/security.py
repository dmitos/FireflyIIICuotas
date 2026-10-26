import base64
import hashlib
import os
import secrets
import threading
import time
from collections import defaultdict

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.fernet import Fernet

from . import config

_hasher = PasswordHasher()
# Hash de relleno para que el login tarde igual exista o no el usuario
_DUMMY_HASH = _hasher.hash("relleno-para-igualar-tiempos")

MIN_PASSWORD = 10


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(hash_: str | None, password: str) -> bool:
    try:
        return _hasher.verify(hash_ or _DUMMY_HASH, password) and hash_ is not None
    except (VerificationError, InvalidHashError):
        return False


def validar_password(password: str) -> str | None:
    if len(password) < MIN_PASSWORD:
        return f"La contraseña debe tener al menos {MIN_PASSWORD} caracteres"
    return None


# ── clave secreta y cifrado del token de Firefly ──────────────────

def _cargar_secreto() -> bytes:
    env = os.environ.get("SECRET_KEY")
    if env:
        return env.encode()
    if config.SECRET_FILE.exists():
        return config.SECRET_FILE.read_bytes().strip()
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    secreto = secrets.token_urlsafe(48).encode()
    fd = os.open(config.SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(secreto)
    return secreto


_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        clave = hashlib.sha256(b"fireflycuotas-token-v1" + _cargar_secreto()).digest()
        _fernet = Fernet(base64.urlsafe_b64encode(clave))
    return _fernet


def cifrar(texto: str) -> bytes:
    return _get_fernet().encrypt(texto.encode())


def descifrar(datos: bytes) -> str:
    return _get_fernet().decrypt(datos).decode()


# ── sesiones ──────────────────────────────────────────────────────

def nuevo_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ── límite de intentos de login ───────────────────────────────────

class LimiteIntentos:
    """Bloquea una clave (IP o usuario) tras N fallos seguidos dentro de la ventana."""

    def __init__(self):
        self._fallos: dict[str, list[float]] = defaultdict(list)
        self._lock = threading.Lock()

    def _vigentes(self, clave: str) -> list[float]:
        ventana = config.LOGIN_LOCK_MINUTES * 60
        ahora = time.monotonic()
        vig = [t for t in self._fallos[clave] if ahora - t < ventana]
        self._fallos[clave] = vig
        return vig

    def bloqueado(self, *claves: str) -> bool:
        with self._lock:
            return any(len(self._vigentes(c)) >= config.LOGIN_MAX_FAILS for c in claves)

    def fallo(self, *claves: str):
        with self._lock:
            for c in claves:
                self._vigentes(c).append(time.monotonic())

    def exito(self, *claves: str):
        with self._lock:
            for c in claves:
                self._fallos.pop(c, None)


limite_login = LimiteIntentos()
