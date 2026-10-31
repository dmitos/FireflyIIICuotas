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
CREATE TABLE IF NOT EXISTS resumenes (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    cuenta_id     TEXT NOT NULL,
    mes           TEXT NOT NULL,   -- AAAA-MM del vencimiento: es el mes en que caen las cuotas de ese resumen
    cuenta_nombre TEXT NOT NULL,
    moneda        TEXT NOT NULL,
    vencimiento   TEXT NOT NULL,
    total         TEXT NOT NULL,   -- total a pagar según el estado de cuenta del banco
    minimo        TEXT,            -- pago mínimo, si se conoce
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, cuenta_id, mes)
);
CREATE TABLE IF NOT EXISTS pagos (
    user_id       INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    pago_id       TEXT NOT NULL,   -- lo genera el navegador: reintentar no crea otra transferencia
    cuenta_id     TEXT NOT NULL,
    mes           TEXT NOT NULL,   -- resumen al que corresponde (AAAA-MM del vencimiento)
    fecha         TEXT NOT NULL,
    monto         TEXT NOT NULL,   -- en la moneda de la tarjeta
    origen_id     TEXT NOT NULL,
    origen_nombre TEXT NOT NULL,
    monto_origen  TEXT,            -- lo debitado de la cuenta de origen, si es de otra moneda
    firefly_id    TEXT NOT NULL,
    created_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, pago_id)
);
CREATE TABLE IF NOT EXISTS tarjetas_fisicas (
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    tarjeta_id INTEGER NOT NULL,
    nombre     TEXT NOT NULL,
    PRIMARY KEY (user_id, tarjeta_id)
);
-- una tarjeta física junta una o más cuentas de Firefly (ej. OCA en pesos y OCA en dólares)
CREATE TABLE IF NOT EXISTS tarjeta_cuentas (
    user_id    INTEGER NOT NULL,
    cuenta_id  TEXT NOT NULL,
    tarjeta_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, cuenta_id),
    FOREIGN KEY (user_id, tarjeta_id) REFERENCES tarjetas_fisicas(user_id, tarjeta_id) ON DELETE CASCADE
);
-- consumo del límite que la app no ve (cargos del banco, compras no cargadas): sale de comparar con el disponible
-- que marcaba el banco el día de la calibración. Rige el más reciente.
CREATE TABLE IF NOT EXISTS ajustes_limite (
    user_id           INTEGER NOT NULL,
    tarjeta_id        INTEGER NOT NULL,
    fecha             TEXT NOT NULL,
    disponible_banco  TEXT NOT NULL,
    ajuste            TEXT NOT NULL,
    PRIMARY KEY (user_id, tarjeta_id, fecha),
    FOREIGN KEY (user_id, tarjeta_id) REFERENCES tarjetas_fisicas(user_id, tarjeta_id) ON DELETE CASCADE
);
-- límite en pesos de la tarjeta física, con historial: rige el más reciente con «desde» anterior o igual a la fecha
CREATE TABLE IF NOT EXISTS limites (
    user_id    INTEGER NOT NULL,
    tarjeta_id INTEGER NOT NULL,
    desde      TEXT NOT NULL,
    monto      TEXT NOT NULL,
    modo       TEXT NOT NULL CHECK (modo IN ('total', 'cuota')),  -- cuánto consume una compra en cuotas
    PRIMARY KEY (user_id, tarjeta_id, desde),
    FOREIGN KEY (user_id, tarjeta_id) REFERENCES tarjetas_fisicas(user_id, tarjeta_id) ON DELETE CASCADE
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
    ("tarjetas_fisicas", "tipo_cambio", "TEXT"),  # cambio a pesos elegido a mano; si falta se usa el de los pagos
    ("pagos", "importado", "INTEGER NOT NULL DEFAULT 0"),  # 1 = la transferencia ya estaba en Firefly: anular no la borra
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
