import re

import pytest
from fastapi.testclient import TestClient

from app import db, main, security
from app.firefly import FireflyError

PASS = "contraseña-larga-1"


class FalsoFirefly:
    """Reemplaza al cliente real: sin red."""
    creadas: list[dict] = []
    fallar_en: set[int] = set()
    borradas: list[str] = []
    fallar_borrado: set[str] = set()
    remotas: dict[str, dict | None] = {}   # lo que "hay" en Firefly para un id; si falta, coincide con lo creado
    fallar_lectura: set[str] = set()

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
            "tarjetas": [{"id": "5", "nombre": "BBVA", "moneda": "UYU", "decimales": 2},
                         {"id": "6", "nombre": "BBVA Dólares", "moneda": "USD", "decimales": 2}],
            "origenes": [{"id": "20", "nombre": "BROU débito", "moneda": "UYU", "decimales": 2}],
            "categorias": [{"id": "1", "nombre": "Hogar"}],
            "presupuestos": [{"id": "2", "nombre": "Mensual"}],
            "destinos": [{"id": "3", "nombre": "Tienda"}],
        }

    def crear_transaccion(self, tx):
        n = len(FalsoFirefly.creadas) + 1
        m = re.search(r"Cuota (\d+)/", tx["description"])  # las transferencias (pagos) no tienen número de cuota
        if m and int(m.group(1)) in FalsoFirefly.fallar_en:
            raise FireflyError("Firefly III respondió con error 500")
        FalsoFirefly.creadas.append(tx)
        return str(100 + n)

    gastos: list[dict] = []   # lo que "hay" cargado a mano en Firefly

    def listar_gastos(self, desde, hasta):
        FalsoFirefly.rango = (desde, hasta)
        return FalsoFirefly.gastos

    def obtener_transaccion(self, ff_id):
        if ff_id in FalsoFirefly.fallar_lectura:
            raise FireflyError("Firefly III respondió con error 500")
        if ff_id in FalsoFirefly.remotas:
            return FalsoFirefly.remotas[ff_id]
        tx = FalsoFirefly.creadas[int(ff_id) - 101]
        return {"fecha": tx["date"], "monto": tx["amount"] + "0000"}

    transferencias: list[dict] = []   # lo que "hay" cargado a mano en Firefly como transferencias

    def listar_transferencias(self, desde, hasta):
        return FalsoFirefly.transferencias

    actualizadas: list[tuple[str, dict]] = []
    fallar_actualizar: set[str] = set()
    detalles: dict[str, dict] = {}   # categoria/presupuesto/destino "de Firefly" para un id (por defecto, lo creado)

    def obtener_detalle(self, ff_id):
        if ff_id in FalsoFirefly.remotas and FalsoFirefly.remotas[ff_id] is None:
            return None
        tx = FalsoFirefly.creadas[int(ff_id) - 101]
        ref = lambda k, nombre: {"id": tx[k], "nombre": nombre} if tx.get(k) else None
        base = {"journal_id": "9" + ff_id, "fecha": tx["date"], "monto": tx["amount"], "descripcion": tx["description"],
                "categoria": ref("category_id", "Hogar"), "presupuesto": ref("budget_id", "Mensual"),
                "destino": ref("destination_id", "Tienda")}
        return base | FalsoFirefly.detalles.get(ff_id, {})

    def actualizar_transaccion(self, ff_id, journal_id, cambios):
        if ff_id in FalsoFirefly.fallar_actualizar:
            raise FireflyError("Firefly III respondió con error 500")
        FalsoFirefly.actualizadas.append((ff_id, {"journal_id": journal_id, **cambios}))

    def borrar_transaccion(self, ff_id):
        if ff_id in FalsoFirefly.fallar_borrado:
            raise FireflyError("Firefly III respondió con error 500")
        FalsoFirefly.borradas.append(ff_id)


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
    FalsoFirefly.borradas = []
    FalsoFirefly.fallar_borrado = set()
    FalsoFirefly.remotas = {}
    FalsoFirefly.fallar_lectura = set()
    FalsoFirefly.gastos = []
    FalsoFirefly.transferencias = []
    FalsoFirefly.actualizadas = []
    FalsoFirefly.fallar_actualizar = set()
    FalsoFirefly.detalles = {}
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
        "batch_id": batch, "descripcion": "TV", "cuenta_id": "5", "categoria_id": "1", "presupuesto_id": None,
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


# ── historial y anulación ─────────────────────────────────────────

OTRO = "9a1d2c3e-1111-4222-8333-444455556666"


def test_historial_lista_la_compra_cargada(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    assert client.get("/api/compras").json() == {"compras": []}
    client.post("/api/cargar", headers=h, json=payload())
    c = client.get("/api/compras").json()["compras"]
    assert len(c) == 1
    assert (c[0]["descripcion"], c[0]["tarjeta"], c[0]["moneda"]) == ("TV", "BBVA", "UYU")
    assert (c[0]["total"], c[0]["n_cuotas"], c[0]["fecha_compra"]) == ("100.00", 3, "2026-10-15")
    assert c[0]["cuenta_id"] == "5"
    assert [q["fecha"] for q in c[0]["cuotas"]] == ["2026-11-10", "2026-12-10", "2027-01-11"]
    assert c[0]["cuotas"][2]["monto"] == "33.34"
    assert client.get("/compras").status_code == 200


def test_carga_fallida_del_todo_no_aparece_en_historial(client):
    csrf = registrar(client)
    FalsoFirefly.fallar_en = {1, 2, 3}
    client.post("/api/cargar", headers={"X-CSRF-Token": csrf}, json=payload())
    assert client.get("/api/compras").json()["compras"] == []


def test_historial_marca_compra_incompleta(client):
    csrf = registrar(client)
    FalsoFirefly.fallar_en = {3}
    client.post("/api/cargar", headers={"X-CSRF-Token": csrf}, json=payload())
    c = client.get("/api/compras").json()["compras"][0]
    assert (len(c["cuotas"]), c["n_cuotas"]) == (2, 3)


def test_anular_borra_todas_las_cuotas_en_firefly(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    client.post("/api/cargar", headers=h, json=payload())
    r = client.post(f"/api/compras/{payload()['batch_id']}/anular", headers=h).json()
    assert (r["borradas"], r["completa"]) == (3, True)
    assert sorted(FalsoFirefly.borradas) == ["101", "102", "103"]
    assert client.get("/api/compras").json()["compras"] == []


def test_anular_con_fallo_parcial_y_reintento(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    client.post("/api/cargar", headers=h, json=payload())
    url = f"/api/compras/{payload()['batch_id']}/anular"
    FalsoFirefly.fallar_borrado = {"102"}
    r = client.post(url, headers=h).json()
    assert (r["borradas"], r["completa"], r["errores"][0]["n"]) == (2, False, 2)
    quedan = client.get("/api/compras").json()["compras"][0]["cuotas"]
    assert [q["n"] for q in quedan] == [2]
    FalsoFirefly.fallar_borrado = set()
    r = client.post(url, headers=h).json()
    assert (r["borradas"], r["completa"]) == (1, True)
    assert client.get("/api/compras").json()["compras"] == []


def test_anular_requiere_csrf_y_compra_existente(client):
    csrf = registrar(client)
    client.post("/api/cargar", headers={"X-CSRF-Token": csrf}, json=payload())
    url = f"/api/compras/{payload()['batch_id']}/anular"
    assert client.post(url).status_code == 403
    assert client.post(f"/api/compras/{OTRO}/anular", headers={"X-CSRF-Token": csrf}).status_code == 404
    assert client.post("/api/compras/no-es-uuid/anular", headers={"X-CSRF-Token": csrf}).status_code == 404
    assert FalsoFirefly.borradas == []


def test_un_usuario_no_ve_ni_anula_compras_de_otro(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    client.post("/api/cargar", headers=h, json=payload())
    client.post("/api/usuarios", headers=h, json={"username": "ana", "password": PASS})
    client.cookies.clear()
    client.post("/login", data={"username": "ana", "password": PASS})
    ha = {"X-CSRF-Token": csrf_de(client.get("/").text)}
    assert client.get("/api/compras").json() == {"compras": []}
    assert client.post(f"/api/compras/{payload()['batch_id']}/anular", headers=ha).status_code == 404
    assert FalsoFirefly.borradas == []


def test_migracion_de_base_anterior(client):
    import sqlite3
    from app import config, db
    config.DB_PATH.unlink()
    viejo = sqlite3.connect(config.DB_PATH)
    viejo.execute("""CREATE TABLE batches (user_id INTEGER NOT NULL, batch_id TEXT NOT NULL, n INTEGER NOT NULL,
        firefly_id TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY (user_id, batch_id, n))""")
    viejo.execute("INSERT INTO batches (user_id, batch_id, n, firefly_id) VALUES (1, 'x', 1, '7')")
    viejo.commit()
    viejo.close()
    db.init_db()
    with db.conexion() as c:
        cols = {r["name"] for r in c.execute("PRAGMA table_info(batches)")}
        assert {"fecha", "monto", "descripcion"} <= cols
        assert c.execute("SELECT firefly_id FROM batches").fetchone()["firefly_id"] == "7"
        c.execute("SELECT 1 FROM compras")


def test_proyeccion_agrupa_cuotas_pendientes(client):
    csrf = registrar(client)
    client.post("/api/cargar", headers={"X-CSRF-Token": csrf}, json=payload())
    p = client.get("/api/proyeccion?meses=3&desde=2026-11-15").json()
    assert p["meses"] == ["2026-11", "2026-12", "2027-01"]
    assert p["montos"]["2026-11"] == {}  # la cuota del 10/11 ya venció
    assert p["montos"]["2026-12"] == {"5": "33.33"}
    assert p["totales"]["2027-01"] == {"UYU": "33.34"}
    assert [(t["nombre"], t["moneda"]) for t in p["tarjetas"]] == [("BBVA", "UYU")]
    assert client.get("/proyeccion").status_code == 200


def test_liberacion_usa_valores_de_firefly_y_requiere_sesion(client):
    h = cargar_tv(client, registrar(client))
    r = client.get("/api/liberacion?desde=2026-11-01").json()
    (m,) = r["monedas"]
    assert m["compras"][0]["fin"] == m["libre"] and m["meses"][-1]["mes"] == m["libre"]
    client.post("/api/logout", headers=h)
    assert client.get("/api/liberacion").status_code == 401


def test_parecidas_avisa_de_compras_ya_cargadas(client):
    h = cargar_tv(client, registrar(client))  # TV, tarjeta 5, 15/10/2026, total 100.00
    q = "cuenta_id=5&descripcion=tv&total=100&fecha_compra=2026-10-17"
    (p,) = client.get(f"/api/parecidas?{q}").json()["parecidas"]
    assert (p["descripcion"], p["total"], p["fecha_compra"]) == ("TV", "100.00", "2026-10-15")
    assert client.get("/api/parecidas?" + q.replace("=tv", "=heladera")).json()["parecidas"] == []
    assert client.get("/api/parecidas?" + q.replace("cuenta_id=5", "cuenta_id=9")).json()["parecidas"] == []
    assert client.get("/api/parecidas?cuenta_id=5&descripcion=tv&total=0&fecha_compra=2026-10-17").status_code == 422
    client.post("/api/logout", headers=h)
    assert client.get(f"/api/parecidas?{q}").status_code == 401


def test_proyeccion_valida_meses_y_requiere_sesion(client):
    csrf = registrar(client)
    client.post("/api/cargar", headers={"X-CSRF-Token": csrf}, json=payload())
    assert client.get("/api/proyeccion?meses=0").status_code == 422
    assert client.get("/api/proyeccion?meses=99").status_code == 422
    client.post("/api/logout", headers={"X-CSRF-Token": csrf})
    assert client.get("/api/proyeccion").status_code == 401


def test_preview_informa_el_resumen_y_acepta_cierre_a_mano(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    base = {"descripcion": "TV", "cuotas": 2, "monto": "100", "fecha": "2026-10-02",
            "cierre": 3, "pago": 10, "decimales": 2}
    r = client.post("/api/preview", headers=h, json=base).json()
    assert r["resumen"] == {"cierre": "2026-10-03", "primer_pago": "2026-10-10", "manual": False}
    r = client.post("/api/preview", headers=h, json=base | {"cierre_resumen": "2026-11-03"}).json()
    assert r["resumen"] == {"cierre": "2026-11-03", "primer_pago": "2026-11-10", "manual": True}
    assert [c["fecha"] for c in r["cuotas"]] == ["2026-11-10", "2026-12-10"]
    malo = client.post("/api/preview", headers=h, json=base | {"cierre_resumen": "2027-10-03"})
    assert malo.status_code == 422 and "cierre del resumen" in malo.json()["detail"]


def test_topes_se_guardan_por_moneda_y_viajan_en_la_proyeccion(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    inicial = client.get("/api/topes").json()
    assert inicial["topes"] == {} and "UYU" in inicial["monedas"]

    r = client.put("/api/topes", headers=h, json={"topes": {"UYU": "15000.50", "USD": None}})
    assert r.status_code == 200
    assert r.json()["topes"] == {"UYU": "15000.50"}
    assert client.get("/api/proyeccion?meses=2").json()["topes"] == {"UYU": "15000.50"}

    # vacío borra el tope de esa moneda
    client.put("/api/topes", headers=h, json={"topes": {"UYU": None}})
    assert client.get("/api/topes").json()["topes"] == {}


def test_topes_rechaza_valores_invalidos_y_requiere_csrf(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    for malo in ("0", "-5", "NaN", "Infinity"):
        assert client.put("/api/topes", headers=h, json={"topes": {"UYU": malo}}).status_code in (400, 422)
    assert client.put("/api/topes", headers=h, json={"topes": {"U Y": "10"}}).status_code == 400
    assert client.put("/api/topes", json={"topes": {"UYU": "10"}}).status_code in (400, 403)


def test_topes_aislados_entre_usuarios(client):
    csrf = registrar(client)
    client.put("/api/topes", headers={"X-CSRF-Token": csrf}, json={"topes": {"UYU": "100"}})
    with db.conexion() as c:
        c.execute("INSERT INTO users (username, password_hash) VALUES ('otro', 'x')")
    assert main.topes_usuario(2) == {}


def cargar_tv(client, csrf):
    client.post("/api/cargar", headers={"X-CSRF-Token": csrf}, json=payload())
    return {"X-CSRF-Token": csrf}


def test_sincronizar_sin_cambios_no_marca_nada(client):
    h = cargar_tv(client, registrar(client))
    r = client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"}).json()
    assert (r["total"], r["revisadas"], r["borradas"], r["modificadas"], r["errores"]) == (3, 3, 0, 0, 0)
    assert all(q["estado"] is None for q in client.get("/api/compras").json()["compras"][0]["cuotas"])


def test_sincronizar_detecta_borrada_y_modificada_y_la_proyeccion_las_respeta(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.remotas = {
        "101": {"fecha": "2026-11-10", "monto": "33.330000"},   # igual
        "102": None,                                             # borrada en Firefly
        "103": {"fecha": "2027-02-10", "monto": "40.00"},        # otra fecha y monto
    }
    r = client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"}).json()
    assert (r["borradas"], r["modificadas"], r["errores"]) == (1, 1, 0)
    cuotas = {q["n"]: q for q in client.get("/api/compras").json()["compras"][0]["cuotas"]}
    assert cuotas[2]["estado"] == "borrada"
    assert (cuotas[3]["estado"], cuotas[3]["ff_fecha"], cuotas[3]["ff_monto"]) == ("modificada", "2027-02-10", "40.00")
    assert cuotas[3]["fecha"] == "2027-01-11"  # lo guardado no se toca hasta que el usuario acepte

    p = client.get("/api/proyeccion?meses=4&desde=2026-11-01").json()
    assert p["totales"]["2026-12"] == {}             # la borrada no cuenta
    assert p["totales"]["2027-01"] == {}             # la modificada ya no está en enero
    assert p["totales"]["2027-02"] == {"UYU": "40.00"}


def test_sincronizar_solo_revisa_cuotas_pendientes(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.remotas = {"101": None}
    r = client.post("/api/sincronizar", headers=h, json={"desde": "2026-12-01"}).json()
    assert (r["total"], r["borradas"]) == (2, 0)  # la cuota del 10/11 ya venció: no se consulta


def test_sincronizar_error_de_lectura_no_marca_como_borrada(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.fallar_lectura = {"102"}
    r = client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"}).json()
    assert (r["revisadas"], r["errores"], r["borradas"]) == (2, 1, 0)
    assert all(q["estado"] is None for q in client.get("/api/compras").json()["compras"][0]["cuotas"])


def test_sincronizar_se_corrige_cuando_firefly_vuelve_a_coincidir(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.remotas = {"102": None}
    client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"})
    FalsoFirefly.remotas = {}
    r = client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"}).json()
    assert (r["borradas"], r["modificadas"]) == (0, 0)


def test_aceptar_firefly_actualiza_modificadas_y_quita_borradas(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.remotas = {"102": None, "103": {"fecha": "2027-02-10", "monto": "40.00"}}
    client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"})
    r = client.post(f"/api/compras/{payload()['batch_id']}/aceptar-firefly", headers=h).json()
    assert (r["actualizadas"], r["quitadas"]) == (1, 1)
    cuotas = client.get("/api/compras").json()["compras"][0]["cuotas"]
    assert [(q["n"], q["fecha"], q["monto"], q["estado"]) for q in cuotas] == [
        (1, "2026-11-10", "33.33", None), (3, "2027-02-10", "40.00", None)]


def test_aceptar_firefly_con_todo_borrado_quita_la_compra(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.remotas = {"101": None, "102": None, "103": None}
    client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"})
    client.post(f"/api/compras/{payload()['batch_id']}/aceptar-firefly", headers=h)
    assert client.get("/api/compras").json()["compras"] == []


def test_sincronizar_requiere_csrf_y_aisla_usuarios(client):
    cargar_tv(client, registrar(client))
    assert client.post("/api/sincronizar", json={"desde": "2026-11-01"}).status_code in (400, 403)
    assert client.post(f"/api/compras/{payload()['batch_id']}/aceptar-firefly").status_code in (400, 403)


def gasto_a_mano(id_, n, total, fecha, monto="50.00", desc="Compras temu"):
    return {"id": str(id_), "fecha": fecha, "monto": monto + "0000", "cuenta_id": "5",
            "descripcion": f"{desc} - Cuota {n}/{total}"}


def test_importar_busca_agrupa_e_importa_solo_lo_marcado(client):
    h = {"X-CSRF-Token": registrar(client)}
    FalsoFirefly.gastos = [gasto_a_mano(501, 1, 2, "2026-11-10"), gasto_a_mano(502, 2, 2, "2026-12-10"),
                           gasto_a_mano(503, 3, 3, "2027-01-10", desc="Otra", monto="20.00")]
    r = client.post("/api/importar/buscar", headers=h, json={"desde": "2026-11-01"}).json()
    assert FalsoFirefly.rango == ("2026-11-01", "2036-11-01")
    assert sorted(g["clave"] for g in r["grupos"]) == ["501|502", "503"]

    r = client.post("/api/importar", headers=h, json={"desde": "2026-11-01", "claves": ["501|502"]}).json()
    assert (r["compras"], r["cuotas"]) == (1, 2)
    (c,) = client.get("/api/compras").json()["compras"]
    assert (c["descripcion"], c["importada"], c["n_cuotas"], c["total"], c["fecha_compra"]) == (
        "Compras temu", True, 2, "100.00", "2026-11-10")
    assert [(q["n"], q["fecha"], q["monto"]) for q in c["cuotas"]] == [(1, "2026-11-10", "50.00"), (2, "2026-12-10", "50.00")]
    assert client.get("/api/proyeccion?meses=3&desde=2026-11-01").json()["totales"]["2026-12"] == {"UYU": "50.00"}

    # lo ya importado no vuelve a ofrecerse
    otra = client.post("/api/importar/buscar", headers=h, json={"desde": "2026-11-01"}).json()["grupos"]
    assert [g["clave"] for g in otra] == ["503"]


def test_importar_ignora_claves_inventadas_y_no_toca_las_cargadas_por_la_app(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.gastos = [gasto_a_mano(101, 1, 3, "2026-11-10", "33.33", "TV")]  # ya es de la app
    assert client.post("/api/importar/buscar", headers=h, json={"desde": "2026-11-01"}).json()["grupos"] == []
    r = client.post("/api/importar", headers=h, json={"desde": "2026-11-01", "claves": ["999"]})
    assert r.status_code == 400
    r = client.post("/api/importar", headers=h, json={"desde": "2026-11-01", "claves": ["101"]})  # id que ya es de la app
    assert r.status_code == 400
    assert len(client.get("/api/compras").json()["compras"]) == 1


def test_importar_requiere_csrf_y_valida_fecha(client):
    h = {"X-CSRF-Token": registrar(client)}
    assert client.post("/api/importar/buscar", json={"desde": "2026-11-01"}).status_code in (400, 403)
    assert client.post("/api/importar/buscar", headers=h, json={"desde": "1990-01-01"}).status_code in (400, 422)
    assert client.post("/api/importar", headers=h, json={"desde": "2026-11-01", "claves": []}).status_code in (400, 422)


def test_importar_grupo_unido_a_mano_y_sus_validaciones(client):
    h = {"X-CSRF-Token": registrar(client)}
    FalsoFirefly.gastos = [gasto_a_mano(601, 1, 2, "2026-11-01", "225.00", "Pintura"),
                           gasto_a_mano(602, 2, 2, "2026-12-26", "400.00", "Pintura"),  # monto muy distinto: no se une sola
                           gasto_a_mano(603, 2, 3, "2026-12-26", "10.00", "Otra")]
    buscados = client.post("/api/importar/buscar", headers=h, json={"desde": "2026-11-01"}).json()["grupos"]
    assert len(buscados) == 3
    url, base = "/api/importar", {"desde": "2026-11-01"}
    # distinta cantidad de cuotas, número repetido, id inexistente y cuota repetida en dos compras
    assert client.post(url, headers=h, json=base | {"claves": ["601|603"]}).status_code == 400
    assert client.post(url, headers=h, json=base | {"claves": ["601|601"]}).status_code == 400
    assert client.post(url, headers=h, json=base | {"claves": ["601|999"]}).status_code == 400
    assert client.post(url, headers=h, json=base | {"claves": ["601", "601|602"]}).status_code == 400
    assert client.get("/api/compras").json()["compras"] == []   # nada se guardó a medias

    r = client.post(url, headers=h, json=base | {"claves": ["602|601"]})  # el orden no importa
    assert r.json() == {"compras": 1, "cuotas": 2}
    (c,) = client.get("/api/compras").json()["compras"]
    assert [(q["n"], q["monto"]) for q in c["cuotas"]] == [(1, "225.00"), (2, "400.00")]
    assert c["total"] == "625.00"


def test_importar_compras_de_una_sola_cuota_solo_si_se_pide(client):
    h = {"X-CSRF-Token": registrar(client)}
    FalsoFirefly.gastos = [{"id": "601", "fecha": "2026-11-12", "monto": "30.0000", "cuenta_id": "5", "descripcion": "Café"}]
    sin = client.post("/api/importar/buscar", headers=h, json={"desde": "2026-11-01"}).json()["grupos"]
    assert sin == []
    (g,) = client.post("/api/importar/buscar", headers=h, json={"desde": "2026-11-01", "solas": True}).json()["grupos"]
    assert g["sola"] and g["n_cuotas"] == 1
    assert client.post("/api/importar", headers=h, json={"desde": "2026-11-01", "claves": ["601"]}).status_code == 400
    r = client.post("/api/importar", headers=h, json={"desde": "2026-11-01", "solas": True, "claves": ["601"]}).json()
    assert (r["compras"], r["cuotas"]) == (1, 1)
    (c,) = client.get("/api/compras").json()["compras"]
    assert (c["descripcion"], c["n_cuotas"], c["total"], c["fecha_compra"]) == ("Café", 1, "30.00", "2026-11-12")


def test_simular_compara_opciones_sin_guardar_nada(client):
    h = {"X-CSRF-Token": registrar(client)}
    cuerpo = {"monto": "1200", "fecha": "2026-10-07", "cierre": 5, "pago": 6, "decimales": 2, "opciones": [6, 3, 3]}
    r = client.post("/api/simular", headers=h, json=cuerpo).json()
    assert r["cierre"] == "2026-11-05"
    assert [o["cuotas"] for o in r["opciones"]] == [3, 6]
    tres = r["opciones"][0]["lista"]
    assert [(c["fecha"], c["monto"]) for c in tres] == [("2026-11-06", "400.00"), ("2026-12-06", "400.00"), ("2027-01-06", "400.00")]
    assert client.get("/api/compras").json()["compras"] == []


def test_simular_valida_y_requiere_csrf(client):
    h = {"X-CSRF-Token": registrar(client)}
    base = {"monto": "100", "fecha": "2026-10-07", "cierre": 5, "pago": 6, "decimales": 2}
    assert client.post("/api/simular", headers=h, json={**base, "opciones": [0]}).status_code == 422
    assert client.post("/api/simular", headers=h, json={**base, "opciones": list(range(1, 10))}).status_code == 422
    assert client.post("/api/simular", headers=h, json={**base, "opciones": []}).status_code == 422
    assert client.post("/api/simular", json={**base, "opciones": [3]}).status_code in (400, 403)
    assert client.get("/simulador").status_code == 200


def test_proximos_pagos_usa_valores_de_firefly_y_excluye_borradas(client):
    h = cargar_tv(client, registrar(client))
    r = client.get("/api/proximos?desde=2026-11-01&dias=7").json()
    (t,) = r["tarjetas"]
    assert t["nombre"] and t["cuotas"][0]["descripcion"] and t["cuotas"][0]["n"] == 1
    primera = t["fecha"]
    FalsoFirefly.remotas = {"101": None}
    client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"})
    despues = client.get("/api/proximos?desde=2026-11-01&dias=7").json()
    assert despues["tarjetas"][0]["fecha"] > primera  # la cuota borrada en Firefly ya no cuenta
    assert client.get("/api/proximos?dias=0").status_code == 422


def batch_tv():
    return payload()["batch_id"]


def test_datos_en_firefly_muestra_como_esta_cargado_y_si_varia(client):
    cargar_tv(client, registrar(client))
    r = client.get(f"/api/compras/{batch_tv()}/firefly").json()
    assert r["categoria"] == {"igual": True, "valor": {"id": "1", "nombre": "Hogar"}}
    assert r["presupuesto"] == {"igual": True, "valor": None}
    assert r["destino"]["valor"]["nombre"] == "Tienda"
    FalsoFirefly.detalles = {"102": {"categoria": {"id": "7", "nombre": "Casa"}}}
    r = client.get(f"/api/compras/{batch_tv()}/firefly").json()
    assert r["categoria"] == {"igual": False, "valores": ["Casa", "Hogar"]}


def test_editar_cambia_datos_comunes_en_todas_y_corre_fechas_solo_de_las_pendientes(client):
    h = cargar_tv(client, registrar(client))
    r = client.put(f"/api/compras/{batch_tv()}/editar", headers=h, json={
        "hoy": "2026-12-01", "descripcion": "Televisor", "presupuesto_id": "2", "categoria_id": None, "mover": 1})
    assert r.json() == {"actualizadas": 3, "errores": [], "completa": True}
    cambios = {ff: c for ff, c in FalsoFirefly.actualizadas}
    assert cambios["101"] == {"journal_id": "9101", "description": "Televisor - Cuota 1/3", "budget_id": "2", "category_id": None}
    assert cambios["103"]["description"] == "Televisor - Cuota 3/3 (última)"
    assert "date" not in cambios["101"]                       # vencida: no se mueve
    assert cambios["102"]["date"] == "2027-01-10" and cambios["103"]["date"] == "2027-02-11"
    assert "destination_id" not in cambios["102"]             # lo que no se pidió no se toca
    (c,) = client.get("/api/compras").json()["compras"]
    assert c["descripcion"] == "Televisor"
    assert [(q["fecha"], q["descripcion"]) for q in c["cuotas"]] == [
        ("2026-11-10", "Televisor - Cuota 1/3"), ("2027-01-10", "Televisor - Cuota 2/3"), ("2027-02-11", "Televisor - Cuota 3/3 (última)")]


def test_editar_en_dias_y_hacia_atras(client):
    h = cargar_tv(client, registrar(client))
    client.put(f"/api/compras/{batch_tv()}/editar", headers=h, json={"hoy": "2026-12-01", "mover": -3, "unidad": "dias"})
    assert {ff: c["date"] for ff, c in FalsoFirefly.actualizadas} == {"102": "2026-12-07", "103": "2027-01-08"}


def test_editar_falla_a_medias_y_se_puede_reintentar(client):
    h = cargar_tv(client, registrar(client))
    FalsoFirefly.fallar_actualizar = {"102"}
    cuerpo = {"hoy": "2026-12-01", "descripcion": "Televisor"}
    r = client.put(f"/api/compras/{batch_tv()}/editar", headers=h, json=cuerpo).json()
    assert (r["actualizadas"], r["completa"], [e["n"] for e in r["errores"]]) == (2, False, [2])
    (c,) = client.get("/api/compras").json()["compras"]
    assert c["descripcion"] == "TV" and [q["descripcion"] for q in c["cuotas"]][1] == "TV - Cuota 2/3"
    FalsoFirefly.fallar_actualizar = set()
    assert client.put(f"/api/compras/{batch_tv()}/editar", headers=h, json=cuerpo).json()["completa"] is True
    assert client.get("/api/compras").json()["compras"][0]["descripcion"] == "Televisor"


def test_editar_valida_y_exige_resolver_diferencias(client):
    h = cargar_tv(client, registrar(client))
    url = f"/api/compras/{batch_tv()}/editar"
    assert client.put(url, headers=h, json={"hoy": "2026-12-01"}).status_code == 400            # nada que cambiar
    assert client.put(url, headers=h, json={"hoy": "2026-12-01", "categoria_id": "99"}).status_code == 400
    assert client.put(url, headers=h, json={"hoy": "2026-12-01", "destino_id": None}).status_code == 422
    assert client.put(url, headers=h, json={"hoy": "2026-12-01", "mover": 30}).status_code == 422
    assert client.put(url, json={"hoy": "2026-12-01", "mover": 1}).status_code in (400, 403)
    assert client.put("/api/compras/no-es-uuid/editar", headers=h, json={"hoy": "2026-12-01", "mover": 1}).status_code == 404
    FalsoFirefly.remotas = {"102": None}
    client.post("/api/sincronizar", headers=h, json={"desde": "2026-11-01"})
    assert client.put(url, headers=h, json={"hoy": "2026-12-01", "mover": 1}).status_code == 409
    assert client.get(f"/api/compras/{batch_tv()}/firefly").status_code == 409
    assert FalsoFirefly.actualizadas == []


def test_resumen_se_guarda_se_compara_con_las_cuotas_y_se_borra(client):
    h = cargar_tv(client, registrar(client))  # cuotas de la tarjeta 5: 33.33 en 2026-11, 33.33 en 2026-12, 33.34 en 2027-01
    cuerpo = {"cuenta_id": "5", "vencimiento": "2026-11-10", "total": "40.00", "minimo": "10.00"}
    assert client.put("/api/resumenes", headers=h, json=cuerpo).json() == {"ok": True, "mes": "2026-11"}
    (r,) = client.get("/api/resumenes").json()["resumenes"]
    assert (r["cuenta_nombre"], r["moneda"], r["total"], r["minimo"]) == ("BBVA", "UYU", "40.00", "10.00")
    assert (r["cuotas"], r["diferencia"]) == ("33.33", "6.67")  # 6.67 de cargos que no están en las cuotas

    # mismo mes: reemplaza, no duplica; el mínimo es opcional
    client.put("/api/resumenes", headers=h, json=cuerpo | {"total": "33.33", "minimo": None})
    (r,) = client.get("/api/resumenes").json()["resumenes"]
    assert (r["total"], r["minimo"], r["diferencia"]) == ("33.33", None, "0.00")

    assert client.delete("/api/resumenes/5/2026-11", headers=h).json() == {"ok": True}
    assert client.get("/api/resumenes").json()["resumenes"] == []
    assert client.delete("/api/resumenes/5/2026-11", headers=h).status_code == 404


def test_resumen_valida_los_datos_y_requiere_sesion(client):
    h = cargar_tv(client, registrar(client))
    ok = {"cuenta_id": "5", "vencimiento": "2026-11-10", "total": "40.00"}
    assert client.put("/api/resumenes", headers=h, json=ok | {"total": "0"}).status_code == 422
    assert client.put("/api/resumenes", headers=h, json=ok | {"minimo": "50"}).status_code == 422  # mínimo > total
    assert client.put("/api/resumenes", headers=h, json=ok | {"minimo": "-1"}).status_code == 422
    assert client.put("/api/resumenes", headers=h, json=ok | {"cuenta_id": "99"}).status_code == 400  # tarjeta desconocida
    assert client.put("/api/resumenes", json=ok).status_code in (401, 403)  # sin CSRF
    assert client.get("/resumenes").status_code == 200
    client.post("/api/logout", headers=h)
    assert client.get("/api/resumenes").status_code == 401


UUID_PAGO = "7c9e6679-7425-40de-944b-e07fc1f90ae7"


def pago(**extra):
    return {"pago_id": UUID_PAGO, "cuenta_id": "5", "mes": "2026-11", "fecha": "2026-11-09", "monto": "30.00",
            "origen_id": "20"} | extra


def cargar_resumen(client, h, cuenta="5", total="40.00", minimo="10.00", venc="2026-11-10"):
    r = client.put("/api/resumenes", headers=h, json={"cuenta_id": cuenta, "vencimiento": venc, "total": total, "minimo": minimo})
    assert r.status_code == 200, r.text


def test_pago_crea_la_transferencia_y_baja_el_saldo(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h)
    assert client.post("/api/pagos", headers=h, json=pago()).json() == {"ok": True, "ya_registrado": False}
    tx = FalsoFirefly.creadas[-1]
    assert (tx["type"], tx["source_id"], tx["destination_id"], tx["amount"], tx["date"]) == ("transfer", "20", "5", "30.00", "2026-11-09")
    assert "foreign_amount" not in tx
    (r,) = client.get("/api/resumenes").json()["resumenes"]
    assert (r["pagado"], r["saldo"]) == ("30.00", "10.00")
    assert [(p["monto"], p["origen_nombre"]) for p in r["pagos"]] == [("30.00", "BROU débito")]


def test_pago_reintentado_no_duplica_la_transferencia(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h)
    client.post("/api/pagos", headers=h, json=pago())
    antes = len(FalsoFirefly.creadas)
    assert client.post("/api/pagos", headers=h, json=pago()).json()["ya_registrado"] is True
    assert len(FalsoFirefly.creadas) == antes


def test_pago_de_tarjeta_en_dolares_desde_cuenta_en_pesos_usa_monto_extranjero(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, cuenta="6", total="100.00")
    base = pago(cuenta_id="6", monto="50.00")
    r = client.post("/api/pagos", headers=h, json=base)
    assert r.status_code == 400 and "debitó" in r.json()["detail"]  # falta el equivalente en pesos
    assert client.post("/api/pagos", headers=h, json=base | {"monto_origen": "2100.50"}).status_code == 200
    tx = FalsoFirefly.creadas[-1]
    assert (tx["amount"], tx["foreign_amount"], tx["foreign_currency_code"]) == ("2100.50", "50.00", "USD")


def test_pago_exige_resumen_y_cuentas_validas(client):
    h = cargar_tv(client, registrar(client))
    assert client.post("/api/pagos", headers=h, json=pago()).status_code == 400  # sin resumen cargado
    cargar_resumen(client, h)
    assert client.post("/api/pagos", headers=h, json=pago(origen_id="99")).status_code == 400
    assert client.post("/api/pagos", headers=h, json=pago(cuenta_id="99")).status_code == 400
    assert client.post("/api/pagos", headers=h, json=pago(monto="0")).status_code == 422
    assert client.post("/api/pagos", headers=h, json=pago(pago_id="no-es-uuid")).status_code == 422
    assert client.post("/api/pagos", json=pago()).status_code in (401, 403)
    assert not any(t["type"] == "transfer" for t in FalsoFirefly.creadas)


def test_anular_pago_borra_la_transferencia_y_el_resumen_con_pagos_no_se_borra(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h)
    client.post("/api/pagos", headers=h, json=pago())
    ff_id = str(100 + len(FalsoFirefly.creadas))
    assert client.delete("/api/resumenes/5/2026-11", headers=h).status_code == 409
    assert client.delete(f"/api/pagos/{UUID_PAGO}", headers=h).json() == {"ok": True, "firefly_borrado": True}
    assert FalsoFirefly.borradas[-1] == ff_id
    assert client.get("/api/resumenes").json()["resumenes"][0]["pagos"] == []
    assert client.delete(f"/api/pagos/{UUID_PAGO}", headers=h).status_code == 404
    assert client.delete("/api/resumenes/5/2026-11", headers=h).status_code == 200


def transferencia(id_, fecha, monto, destino="5", moneda="UYU", **extra):
    return {"id": id_, "fecha": fecha, "monto": monto, "moneda": moneda, "monto_extranjero": None,
            "moneda_extranjera": None, "origen_id": "20", "origen_nombre": "BROU débito", "destino_id": destino,
            "descripcion": "Pago tarjeta"} | extra


def test_importar_pagos_propone_el_resumen_y_no_toca_firefly(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, venc="2026-10-10")
    cargar_resumen(client, h, venc="2026-11-10")
    FalsoFirefly.transferencias = [
        transferencia("T1", "2026-11-08", "30.000000000000"),
        transferencia("T2", "2026-10-09", "12.50", destino="999"),   # no es una tarjeta: se ignora
        transferencia("T3", "2026-11-09", "2100.50", destino="6", moneda="UYU",
                      monto_extranjero="50.00", moneda_extranjera="USD"),
        transferencia("T4", "2026-11-09", "10.00", destino="6", moneda="UYU"),   # no dice cuántos dólares entraron
    ]
    antes = len(FalsoFirefly.creadas)
    pagos = client.get("/api/pagos/importables?desde=2026-09-01").json()["pagos"]
    assert [(p["firefly_id"], p["monto"], p["monto_origen"], p["mes_sugerido"]) for p in pagos] == [
        ("T1", "30.00", None, "2026-11"), ("T3", "50.00", "2100.50", None), ("T4", None, None, None)]
    assert len(FalsoFirefly.creadas) == antes  # buscar no escribe nada en Firefly


def test_importar_pagos_elegidos_los_asocia_y_no_los_repite(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, venc="2026-11-10")
    FalsoFirefly.transferencias = [transferencia("T1", "2026-11-08", "30.00"), transferencia("T9", "2026-11-09", "5.00")]
    cuerpo = {"desde": "2026-09-01", "elegidos": [{"firefly_id": "T1", "mes": "2026-11"}, {"firefly_id": "T9", "mes": "2026-12"},
                                                  {"firefly_id": "NO", "mes": "2026-11"}]}
    r = client.post("/api/pagos/importar", headers=h, json=cuerpo).json()
    assert r["importados"] == 1 and len(r["omitidos"]) == 2  # T9: resumen que no existe; NO: no está en Firefly
    (resumen,) = client.get("/api/resumenes").json()["resumenes"]
    assert (resumen["pagado"], resumen["saldo"]) == ("30.00", "10.00")
    # ya importado: no vuelve a aparecer ni se duplica
    assert [p["firefly_id"] for p in client.get("/api/pagos/importables?desde=2026-09-01").json()["pagos"]] == ["T9"]
    assert client.post("/api/pagos/importar", headers=h, json=cuerpo).json()["importados"] == 0
    assert client.get("/api/resumenes").json()["resumenes"][0]["pagado"] == "30.00"
    # anular un pago importado también lo borra de Firefly: se avisa en la interfaz (ver «Anular»)
    assert client.post("/api/pagos/importar", json=cuerpo).status_code in (401, 403)


def test_quitar_un_pago_importado_no_borra_la_transferencia_de_firefly(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, venc="2026-11-10")
    FalsoFirefly.transferencias = [transferencia("T1", "2026-11-08", "30.00")]
    client.post("/api/pagos/importar", headers=h, json={"desde": "2026-09-01", "elegidos": [{"firefly_id": "T1", "mes": "2026-11"}]})
    (pago_,) = client.get("/api/resumenes").json()["resumenes"][0]["pagos"]
    assert pago_["importado"] is True
    borradas = len(FalsoFirefly.borradas)
    assert client.delete(f"/api/pagos/{pago_['pago_id']}", headers=h).json() == {"ok": True, "firefly_borrado": False}
    assert len(FalsoFirefly.borradas) == borradas  # la transferencia que cargaste a mano sigue en Firefly
    assert client.get("/api/resumenes").json()["resumenes"][0]["pagado"] == "0"
    assert [p["firefly_id"] for p in client.get("/api/pagos/importables?desde=2026-09-01").json()["pagos"]] == ["T1"]


def test_varios_pagos_del_mismo_resumen_se_suman_y_el_estado_se_ajusta(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, total="100.00", minimo="40.00")
    pagar = lambda n, monto: client.post("/api/pagos", headers=h, json=pago(pago_id=f"7c9e6679-7425-40de-944b-e07fc1f90a0{n}", monto=monto))
    assert pagar(1, "30.00").status_code == 200
    (r,) = client.get("/api/resumenes").json()["resumenes"]
    assert (r["pagado"], r["saldo"], len(r["pagos"])) == ("30.00", "70.00", 1)  # todavía no llega al mínimo
    assert pagar(2, "25.50").status_code == 200
    FalsoFirefly.transferencias = [transferencia("T7", "2026-11-09", "44.50")]  # un tercero, ya cargado a mano en Firefly
    client.post("/api/pagos/importar", headers=h, json={"desde": "2026-09-01", "elegidos": [{"firefly_id": "T7", "mes": "2026-11"}]})
    (r,) = client.get("/api/resumenes").json()["resumenes"]
    assert (r["pagado"], r["saldo"], len(r["pagos"])) == ("100.00", "0.00", 3)  # creados e importados suman juntos


def test_arrastre_y_deuda_actual_de_la_tarjeta(client):
    h = cargar_tv(client, registrar(client))   # cuotas: 33.33 (nov), 33.33 (dic), 33.34 (ene)
    cargar_resumen(client, h, total="100.00", minimo="40.00", venc="2026-11-10")
    cargar_resumen(client, h, total="150.00", minimo="50.00", venc="2026-12-10")
    client.post("/api/pagos", headers=h, json=pago(monto="40.00"))   # del resumen de noviembre: quedan 60 sin pagar
    r = client.get("/api/resumenes").json()
    dic, nov = r["resumenes"]
    assert (nov["arrastre"], dic["arrastre"], dic["saldo"]) == (None, "60.00", "150.00")
    (t,) = r["tarjetas"]
    assert (t["nombre"], t["deuda"], t["ultimo_mes"], t["desde"], t["por_vencer"]) == ("BBVA", "150.00", "2026-12", "2026-11", "33.34")


def limite(**extra):
    return {"nombre": "BBVA", "cuentas": ["5"], "monto": "139125", "modo": "total", "desde": "2026-10-01"} | extra


def test_tarjeta_fisica_agrupa_cuentas_y_guarda_el_limite_con_historial(client):
    h = registrar(client)
    h = {"X-CSRF-Token": h}
    r = client.put("/api/limites", headers=h, json=limite(cuentas=["5", "6"], nombre="BBVA completa"))
    assert r.status_code == 200
    tid = r.json()["tarjeta_id"]
    # un límite nuevo desde otra fecha se suma al historial; el vigente depende del día
    client.put("/api/limites", headers=h, json=limite(tarjeta_id=tid, cuentas=["5", "6"], nombre="BBVA completa",
                                                       monto="160000", modo="cuota", desde="2027-02-01"))
    antes = client.get("/api/limites?hoy=2026-12-01").json()
    (t,) = antes["tarjetas"]
    assert (t["nombre"], [c["id"] for c in t["cuentas"]], len(t["limites"])) == ("BBVA completa", ["5", "6"], 2)
    assert (t["vigente"]["monto"], t["vigente"]["modo"]) == ("139125", "total")
    despues = client.get("/api/limites?hoy=2027-03-01").json()["tarjetas"][0]["vigente"]
    assert (despues["monto"], despues["modo"]) == ("160000", "cuota")
    assert antes["sin_agrupar"] == []


def test_tarjeta_fisica_valida_cuentas_modo_y_pertenencia(client):
    h = {"X-CSRF-Token": registrar(client)}
    assert client.put("/api/limites", headers=h, json=limite(cuentas=["99"])).status_code == 400   # no existe en Firefly
    assert client.put("/api/limites", headers=h, json=limite(cuentas=["5", "5"])).status_code == 400
    assert client.put("/api/limites", headers=h, json=limite(cuentas=[])).status_code == 422
    assert client.put("/api/limites", headers=h, json=limite(modo="mitad")).status_code == 422
    assert client.put("/api/limites", headers=h, json=limite(monto="0")).status_code == 422
    assert client.put("/api/limites", headers=h, json=limite(tarjeta_id=77)).status_code == 404
    assert client.put("/api/limites", headers=h, json=limite()).status_code == 200
    # una cuenta no puede estar en dos tarjetas físicas a la vez
    r = client.put("/api/limites", headers=h, json=limite(nombre="Otra", cuentas=["5", "6"]))
    assert r.status_code == 400 and "ya pertenece" in r.json()["detail"]
    assert client.get("/api/limites").json()["sin_agrupar"][0]["id"] == "6"


def test_borrar_tarjeta_fisica_borra_sus_limites_y_requiere_sesion(client):
    csrf = registrar(client)
    h = {"X-CSRF-Token": csrf}
    tid = client.put("/api/limites", headers=h, json=limite()).json()["tarjeta_id"]
    assert client.delete(f"/api/limites/{tid}", headers=h).json() == {"ok": True}
    assert client.get("/api/limites").json()["tarjetas"] == []
    assert len(client.get("/api/limites").json()["sin_agrupar"]) == 2   # las cuentas vuelven a quedar libres
    assert client.delete(f"/api/limites/{tid}", headers=h).status_code == 404
    client.post("/api/logout", headers=h)
    assert client.get("/api/limites").status_code == 401


def test_disponible_segun_el_modo_y_calibrado_con_el_banco(client):
    h = cargar_tv(client, registrar(client))   # TV: 33.33 (nov), 33.33 (dic), 33.34 (ene)
    tid = client.put("/api/limites", headers=h, json=limite(monto="1000", desde="2026-01-01")).json()["tarjeta_id"]
    hoy = "hoy=2026-10-30"
    d = client.get(f"/api/limites?{hoy}").json()["tarjetas"][0]["disponible"]
    assert (d["consumo"], d["disponible"], d["ajuste"]) == ("100.00", "900.00", None)   # sin resumen: todas las cuotas futuras

    cargar_resumen(client, h, total="40.00", minimo="10.00", venc="2026-11-10")   # sin pagos: se deben 40 del resumen de noviembre
    d = client.get(f"/api/limites?{hoy}").json()["tarjetas"][0]["disponible"]
    assert (d["deuda"], d["cuotas"], d["disponible"]) == ("40.00", "66.67", "893.33")   # + cuotas de diciembre y enero

    client.put("/api/limites", headers=h, json=limite(tarjeta_id=tid, monto="1000", modo="cuota", desde="2026-02-01"))
    d = client.get(f"/api/limites?{hoy}").json()["tarjetas"][0]["disponible"]
    assert (d["cuotas"], d["disponible"]) == ("33.33", "926.67")   # modo cuota: solo la próxima cuota de la compra

    # el banco dice que quedan 850: la diferencia (76.67) es consumo que la app no ve y queda como ajuste
    r = client.put(f"/api/limites/{tid}/calibrar", headers=h, json={"disponible_banco": "850", "hoy": "2026-10-30"})
    assert r.json() == {"ok": True, "ajuste": "76.67"}
    d = client.get(f"/api/limites?{hoy}").json()["tarjetas"][0]["disponible"]
    assert (d["ajuste"]["monto"], d["disponible"]) == ("76.67", "850.00")


def test_disponible_con_dolares_pide_tipo_cambio_o_usa_el_de_los_pagos(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, cuenta="6", total="10.00", minimo=None, venc="2026-11-10")   # tarjeta en dólares: se deben 10 USD
    tid = client.put("/api/limites", headers=h, json=limite(cuentas=["5", "6"], monto="1000", desde="2026-01-01")).json()["tarjeta_id"]
    d = client.get("/api/limites?hoy=2026-10-30").json()["tarjetas"][0]["disponible"]
    assert (d["falta_tipo_cambio"], d["tipo_cambio"]) == (True, None)
    r = client.put(f"/api/limites/{tid}/calibrar", headers=h, json={"disponible_banco": "800", "hoy": "2026-10-30"})
    assert r.status_code == 400 and "tipo de cambio" in r.json()["detail"]
    ok = client.put(f"/api/limites/{tid}/calibrar", headers=h, json={"disponible_banco": "800", "tipo_cambio": "40", "hoy": "2026-10-30"})
    assert ok.status_code == 200
    d = client.get("/api/limites?hoy=2026-10-30").json()["tarjetas"][0]["disponible"]
    assert (d["tipo_cambio"], d["tipo_cambio_origen"], d["falta_tipo_cambio"], d["disponible"]) == ("40", "manual", False, "800.00")


def test_tipo_cambio_sale_del_ultimo_pago_en_dolares_si_no_hay_uno_manual(client):
    h = cargar_tv(client, registrar(client))
    cargar_resumen(client, h, cuenta="6", total="100.00", minimo=None, venc="2026-11-10")
    client.put("/api/limites", headers=h, json=limite(cuentas=["5", "6"], monto="10000", desde="2026-01-01"))
    client.post("/api/pagos", headers=h, json=pago(cuenta_id="6", monto="50.00", monto_origen="2050.00"))   # 41 pesos por dólar
    d = client.get("/api/limites?hoy=2026-10-30").json()["tarjetas"][0]["disponible"]
    assert (d["tipo_cambio"], d["tipo_cambio_origen"], d["falta_tipo_cambio"]) == ("41.00", "pagos", False)
    assert d["deuda"] == "2050.00"   # 50 USD que quedan del resumen, a 41
