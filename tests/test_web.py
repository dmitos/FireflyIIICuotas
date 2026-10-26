import re

import pytest
from fastapi.testclient import TestClient

from app import main, security
from app.firefly import FireflyError

PASS = "contraseña-larga-1"


class FalsoFirefly:
    """Reemplaza al cliente real: sin red."""
    creadas: list[dict] = []
    fallar_en: set[int] = set()

    def __init__(self, url, token):
        self.base = url
        self.token = token

    def close(self): pass

    def about(self):
        if self.token == "malo":
            raise FireflyError("Firefly III rechazó el token (inválido o sin permisos)")
        return {"version": "6.0.0"}

    def lookups(self):
        return {
            "tarjetas": [{"id": "5", "nombre": "BBVA", "moneda": "UYU", "decimales": 2}],
            "categorias": [{"id": "1", "nombre": "Hogar"}],
            "presupuestos": [{"id": "2", "nombre": "Mensual"}],
            "destinos": [{"id": "3", "nombre": "Tienda"}],
        }

    def crear_transaccion(self, tx):
        n = len(FalsoFirefly.creadas) + 1
        desc_n = int(re.search(r"Cuota (\d+)/", tx["description"]).group(1))
        if desc_n in FalsoFirefly.fallar_en:
            raise FireflyError("Firefly III respondió con error 500")
        FalsoFirefly.creadas.append(tx)
        return str(100 + n)


@pytest.fixture()
def client(monkeypatch):
    import os, shutil
    from app import config, db
    shutil.rmtree(config.DATA_DIR, ignore_errors=True)
    config.DATA_DIR.mkdir(parents=True)
    security._fernet = None
    security.limite_login._fallos.clear()
    main._cache.clear()
    FalsoFirefly.creadas = []
    FalsoFirefly.fallar_en = set()
    monkeypatch.setattr(main, "Firefly", FalsoFirefly)
    with TestClient(main.app, base_url="http://testserver") as c:
        yield c


def csrf_de(html):
    return re.search(r'name="csrf" content="([^"]+)"', html).group(1)


def registrar(client, firefly=True):
    data = {"username": "diego", "password": PASS, "password2": PASS}
    if firefly:
        data |= {"firefly_url": "http://ff:8080/api/v1/", "firefly_token": "tok-secreto"}
    r = client.post("/setup", data=data, follow_redirects=False)
    assert r.status_code == 303
    return csrf_de(client.get("/").text)


def test_flujo_inicial_redirige_a_setup(client):
    assert client.get("/", follow_redirects=False).headers["location"] == "/setup"
    assert client.get("/login", follow_redirects=False).headers["location"] == "/setup"


def test_setup_solo_una_vez_y_token_cifrado(client):
    registrar(client)
    assert client.post("/setup", data={"username": "otro", "password": PASS, "password2": PASS}).status_code == 403
    from app import db
    with db.conexion() as c:
        u = c.execute("SELECT * FROM users").fetchone()
    assert u["firefly_url"] == "http://ff:8080"        # normaliza /api/v1
    assert b"tok-secreto" not in bytes(u["token_enc"])  # cifrado en disco
    assert security.descifrar(u["token_enc"]) == "tok-secreto"
    assert u["password_hash"].startswith("$argon2")


def test_setup_rechaza_token_malo_y_password_corta(client):
    r = client.post("/setup", data={"username": "diego", "password": "corta", "password2": "corta"})
    assert "al menos 10" in r.text
    r = client.post("/setup", data={"username": "diego", "password": PASS, "password2": PASS,
                                    "firefly_url": "http://ff", "firefly_token": "malo"})
    assert "rechazó el token" in r.text


def test_api_requiere_sesion(client):
    registrar(client)
    client.cookies.clear()
    assert client.get("/api/lookups").status_code == 401
    assert client.get("/ajustes", follow_redirects=False).headers["location"] == "/login"


def test_csrf_obligatorio_en_post(client):
    csrf = registrar(client)
    body = {"descripcion": "TV", "cuotas": 3, "monto": "100", "fecha": "2026-10-15",
            "cierre": 26, "pago": 10, "decimales": 2}
    assert client.post("/api/preview", json=body).status_code == 403
    assert client.post("/api/preview", json=body, headers={"X-CSRF-Token": "x"}).status_code == 403
    assert client.post("/api/preview", json=body, headers={"X-CSRF-Token": csrf}).status_code == 200


def test_origen_distinto_bloqueado(client):
    csrf = registrar(client)
    r = client.post("/api/logout", headers={"X-CSRF-Token": csrf, "Origin": "https://malo.example"})
    assert r.status_code == 403


def test_login_y_bloqueo_por_intentos(client):
    registrar(client)
    client.cookies.clear()
    for _ in range(5):
        assert "incorrectos" in client.post("/login", data={"username": "diego", "password": "x"}).text
    assert "Demasiados intentos" in client.post("/login", data={"username": "diego", "password": PASS}).text


def test_login_correcto_cookie_httponly(client):
    registrar(client)
    client.cookies.clear()
    r = client.post("/login", data={"username": "DIEGO", "password": PASS}, follow_redirects=False)
    assert r.status_code == 303
    assert "httponly" in r.headers["set-cookie"].lower()
    assert "samesite=lax" in r.headers["set-cookie"].lower()


def test_cabeceras_de_seguridad(client):
    r = client.get("/login", follow_redirects=False)
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_preview_con_decimales(client):
    csrf = registrar(client)
    r = client.post("/api/preview", headers={"X-CSRF-Token": csrf}, json={
        "descripcion": "TV", "cuotas": 3, "monto": "100.00", "fecha": "2026-10-15",
        "cierre": 26, "pago": 10, "decimales": 2})
    cuotas = r.json()["cuotas"]
    assert [c["monto"] for c in cuotas] == ["33.33", "33.33", "33.34"]
    assert [c["fecha"] for c in cuotas] == ["2026-11-10", "2026-12-10", "2027-01-10"]
    r = client.post("/api/preview", headers={"X-CSRF-Token": csrf}, json={
        "descripcion": "TV", "cuotas": 3, "monto": "100.005", "fecha": "2026-10-15",
        "cierre": 26, "pago": 10, "decimales": 2})
    assert r.status_code == 422


def payload(batch="3f2b8c1e-8f0a-4a52-9d2e-1a2b3c4d5e6f", **extra):
    base = {
        "batch_id": batch, "cuenta_id": "5", "categoria_id": "1", "presupuesto_id": None,
        "destino_id": "3", "fecha_compra": "2026-10-15", "cierre": 26, "pago": 10,
        "cuotas": [
            {"n": 1, "fecha": "2026-11-10", "monto": "33.33", "descripcion": "TV - Cuota 1/3"},
            {"n": 2, "fecha": "2026-12-10", "monto": "33.33", "descripcion": "TV - Cuota 2/3"},
            {"n": 3, "fecha": "2027-01-11", "monto": "33.34", "descripcion": "TV - Cuota 3/3 (última)"},
        ],
    }
    return base | extra


def test_cargar_envia_lo_editado_y_guarda_cierre(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    r = client.post("/api/cargar", headers=h, json=payload())
    assert r.status_code == 200 and r.json()["creadas"] == 3
    tx = FalsoFirefly.creadas
    assert tx[2]["date"] == "2027-01-11"            # fecha editada a mano
    assert tx[0]["book_date"] == "2026-10-15"
    assert tx[0]["source_id"] == "5" and tx[0]["currency_code"] == "UYU"
    assert tx[0]["category_id"] == "1" and tx[0]["destination_id"] == "3" and "budget_id" not in tx[0]
    t = client.get("/api/lookups").json()["tarjetas"][0]
    assert (t["cierre"], t["pago"]) == (26, 10)


def test_cargar_reintento_no_duplica(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    FalsoFirefly.fallar_en = {2}
    r = client.post("/api/cargar", headers=h, json=payload()).json()
    assert (r["creadas"], r["errores"]) == (2, 1)
    FalsoFirefly.fallar_en = set()
    r = client.post("/api/cargar", headers=h, json=payload()).json()
    assert (r["creadas"], r["errores"]) == (1, 0)
    assert len(FalsoFirefly.creadas) == 3
    r = client.post("/api/cargar", headers=h, json=payload()).json()   # tercera vez: nada nuevo
    assert r["creadas"] == 0 and len(FalsoFirefly.creadas) == 3


def test_cargar_valida_ids_y_decimales(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    assert client.post("/api/cargar", headers=h, json=payload(cuenta_id="999")).status_code == 400
    assert client.post("/api/cargar", headers=h, json=payload(categoria_id="999")).status_code == 400
    p = payload()
    p["cuotas"][0]["monto"] = "33.333"
    assert client.post("/api/cargar", headers=h, json=p).status_code == 400
    p = payload()
    p["cuotas"][0]["monto"] = "-1"
    assert client.post("/api/cargar", headers=h, json=p).status_code == 422
    assert FalsoFirefly.creadas == []


def test_aislamiento_entre_usuarios_y_permisos(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    assert client.post("/api/usuarios", headers=h, json={"username": "ana", "password": PASS}).status_code == 200
    client.cookies.clear()
    client.post("/login", data={"username": "ana", "password": PASS})
    csrf_ana = csrf_de(client.get("/").text)
    ha = {"X-CSRF-Token": csrf_ana}
    assert client.post("/api/usuarios", headers=ha, json={"username": "x" * 5, "password": PASS}).status_code == 403
    assert client.get("/api/lookups").status_code == 409        # ana todavía no vinculó su Firefly
    assert client.post("/api/cargar", headers=ha, json=payload()).status_code == 409
