import os
from pathlib import Path

DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
DB_PATH = DATA_DIR / "fireflycuotas.db"
SECRET_FILE = DATA_DIR / "secret.key"

# URL que se sugiere en el asistente (no es obligatoria ni se usa sin login)
DEFAULT_FIREFLY_URL = os.environ.get("FIREFLY_DEFAULT_URL", "")

COOKIE_NAME = "fc_session"
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "true").lower() != "false"
SESSION_HOURS = int(os.environ.get("SESSION_HOURS", "12"))

LOGIN_MAX_FAILS = int(os.environ.get("LOGIN_MAX_FAILS", "5"))
LOGIN_LOCK_MINUTES = int(os.environ.get("LOGIN_LOCK_MINUTES", "15"))

DIA_PAGO_DEFAULT = 10
MAX_CUOTAS = 120
