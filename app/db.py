import sqlite3
from contextlib import contextmanager

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    is_admin      INTEGER NOT NULL DEFAULT 0,
    firefly_url   TEXT,
    token_enc     BLOB,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf       TEXT NOT NULL,
    expires_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS card_settings (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    account_id TEXT NOT NULL,
    cierre     INTEGER,
    pago       INTEGER,
    PRIMARY KEY (user_id, account_id)
);
CREATE TABLE IF NOT EXISTS topes (
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    moneda  TEXT NOT NULL,
    monto   TEXT NOT NULL,
    PRIMARY KEY (user_id, moneda)
);
CREATE TABLE IF NOT EXISTS batches (
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    batch_id    TEXT NOT NULL,
    n           INTEGER NOT NULL,
    firefly_id  TEXT,
    fecha       TEXT,
    monto       TEXT,
    descripcion TEXT,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, batch_id, n)
);
CREATE TABLE IF NOT EXISTS compras (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    batch_id      TEXT NOT NULL,
    descripcion   TEXT NOT NULL,
    cuenta_id     TEXT NOT NULL,
    cuenta_nombre TEXT NOT NULL,
    moneda        TEXT NOT NULL,
    total         TEXT NOT NULL,
    fecha_compra  TEXT NOT NULL,
    n_cuotas      INTEGER NOT NULL,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, batch_id)
);
"""

# Columnas agregadas después de la primera versión: (tabla, columna, tipo)
MIGRACIONES = [
    ("batches", "fecha", "TEXT"),
    ("batches", "monto", "TEXT"),
    ("batches", "descripcion", "TEXT"),
    ("batches", "estado", "TEXT"),      # NULL = coincide con Firefly; 'borrada' | 'modificada'
    ("batches", "ff_fecha", "TEXT"),    # fecha que tiene Firefly cuando la cuota está modificada
    ("batches", "ff_monto", "TEXT"),
    ("compras", "importada", "INTEGER NOT NULL DEFAULT 0"),  # 1 = cargada a mano en Firefly e importada    # monto que tiene Firefly cuando la cuota está modificada
]


def init_db():
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with conexion() as db:
        db.executescript(SCHEMA)
        for tabla, columna, tipo in MIGRACIONES:
            existentes = {r["name"] for r in db.execute(f"PRAGMA table_info({tabla})")}
            if columna not in existentes:
                db.execute(f"ALTER TABLE {tabla} ADD COLUMN {columna} {tipo}")


@contextmanager
def conexion():
    db = sqlite3.connect(config.DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA journal_mode = WAL")
    try:
        yield db
        db.commit()
    finally:
        db.close()
