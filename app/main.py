import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, Form, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, field_validator, model_validator

from . import config, cuotas, db, importar, limites, pagos, proyeccion, security, sincronizar
from .firefly import Firefly, FireflyError, normalizar_url

BASE = Path(__file__).parent
templates = Jinja2Templates(directory=BASE / "templates")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    security._get_fernet()  # crea la clave secreta si falta
    yield


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")


# ── seguridad HTTP ────────────────────────────────────────────────

CSP = (
    "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'self'"
)


@app.middleware("http")
async def cabeceras_y_origen(request: Request, call_next):
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        origen = request.headers.get("origin")
        if origen:
            host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
            if urlparse(origen).netloc != host:
                return JSONResponse({"detail": "Origen no permitido"}, status_code=403)
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(RequestValidationError)
async def validacion(request: Request, exc: RequestValidationError):
    msgs = []
    for e in exc.errors():
        campo = ".".join(str(x) for x in e["loc"] if x not in ("body", "query"))
        msgs.append(f"{campo}: {e['msg']}" if campo else e["msg"])
    return JSONResponse({"detail": "Datos inválidos — " + "; ".join(msgs)}, status_code=422)


# ── sesión y autenticación ────────────────────────────────────────

class NoAutenticado(Exception):
    pass


@app.exception_handler(NoAutenticado)
async def no_autenticado(request: Request, exc: NoAutenticado):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Sesión vencida"}, status_code=401)
    return RedirectResponse("/login", status_code=303)


def hay_usuarios() -> bool:
    with db.conexion() as c:
        return c.execute("SELECT 1 FROM users LIMIT 1").fetchone() is not None


def crear_sesion(user_id: int) -> tuple[str, str]:
    token, csrf = security.nuevo_token(), security.nuevo_token()
    vence = int(time.time()) + config.SESSION_HOURS * 3600
    with db.conexion() as c:
        c.execute("DELETE FROM sessions WHERE expires_at < ?", (int(time.time()),))
        c.execute(
            "INSERT INTO sessions (token_hash, user_id, csrf, expires_at) VALUES (?,?,?,?)",
            (security.hash_token(token), user_id, csrf, vence),
        )
    return token, csrf


def poner_cookie(resp, token: str):
    resp.set_cookie(
        config.COOKIE_NAME, token,
        max_age=config.SESSION_HOURS * 3600,
        httponly=True, secure=config.COOKIE_SECURE, samesite="lax", path="/",
    )


def usuario_actual(request: Request) -> dict:
    token = request.cookies.get(config.COOKIE_NAME)
    if not token:
        raise NoAutenticado()
    with db.conexion() as c:
        fila = c.execute(
            """SELECT u.*, s.csrf, s.token_hash FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ? AND s.expires_at > ?""",
            (security.hash_token(token), int(time.time())),
        ).fetchone()
    if not fila:
        raise NoAutenticado()
    return dict(fila)


def usuario_csrf(request: Request, user: dict = Depends(usuario_actual)) -> dict:
    """Para acciones que modifican datos: exige el token CSRF de la sesión."""
    enviado = request.headers.get("x-csrf-token", "")
    if not enviado or not secrets.compare_digest(enviado, user["csrf"]):
        raise HTTPException(403, "Token CSRF inválido; recargá la página")
    return user


def solo_admin(user: dict = Depends(usuario_csrf)) -> dict:
    if not user["is_admin"]:
        raise HTTPException(403, "Solo el administrador puede hacer esto")
    return user


def ip_cliente(request: Request) -> str:
    return request.client.host if request.client else "?"


# ── Firefly por usuario (con caché corta de listas) ───────────────

_cache: dict[int, tuple[float, dict]] = {}
_cache_lock = threading.Lock()
CACHE_SEG = 120


def cliente_firefly(user: dict) -> Firefly:
    if not user["firefly_url"] or not user["token_enc"]:
        raise HTTPException(409, "Primero vinculá tu Firefly III en Ajustes")
    try:
        return Firefly(user["firefly_url"], security.descifrar(user["token_enc"]))
    except FireflyError as e:
        raise HTTPException(400, str(e))


def lookups_usuario(user: dict, refrescar: bool = False) -> dict:
    with _cache_lock:
        hit = _cache.get(user["id"])
        if hit and not refrescar and time.monotonic() - hit[0] < CACHE_SEG:
            return hit[1]
    ff = cliente_firefly(user)
    try:
        datos = ff.lookups()
    except FireflyError as e:
        raise HTTPException(502, str(e))
    finally:
        ff.close()
    with _cache_lock:
        _cache[user["id"]] = (time.monotonic(), datos)
    return datos


def olvidar_cache(user_id: int):
    with _cache_lock:
        _cache.pop(user_id, None)


# ── páginas ───────────────────────────────────────────────────────

def render(request: Request, nombre: str, user: dict | None = None, **ctx):
    ctx.update(user=user, csrf=user["csrf"] if user else "")
    return templates.TemplateResponse(request, nombre, ctx)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


@app.get("/")
def inicio(request: Request):
    if not hay_usuarios():
        return RedirectResponse("/setup", status_code=303)
    user = usuario_actual(request)
    return render(request, "index.html", user, vinculado=bool(user["token_enc"]))


@app.get("/setup")
def setup_form(request: Request):
    if hay_usuarios():
        return RedirectResponse("/login", status_code=303)
    return render(request, "setup.html", url_sugerida=config.DEFAULT_FIREFLY_URL, error=None)


@app.post("/setup")
def setup_post(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    password2: str = Form(...),
    firefly_url: str = Form(""),
    firefly_token: str = Form(""),
):
    if hay_usuarios():
        raise HTTPException(403, "La instalación ya está configurada")

    def fallo(msg):
        return render(request, "setup.html", url_sugerida=firefly_url, error=msg)

    username = username.strip()
    if not re.fullmatch(r"[\w.@-]{3,40}", username):
        return fallo("El usuario debe tener 3 a 40 caracteres (letras, números, . _ - @)")
    if password != password2:
        return fallo("Las contraseñas no coinciden")
    if (msg := security.validar_password(password)):
        return fallo(msg)

    url = token_enc = None
    if firefly_url.strip() or firefly_token.strip():
        try:
            url = normalizar_url(firefly_url)
            ff = Firefly(url, firefly_token.strip())
            try:
                ff.about()
            finally:
                ff.close()
        except FireflyError as e:
            return fallo(str(e))
        token_enc = security.cifrar(firefly_token.strip())

    with db.conexion() as c:
        cur = c.execute(
            "INSERT INTO users (username, password_hash, is_admin, firefly_url, token_enc) VALUES (?,?,1,?,?)",
            (username, security.hash_password(password), url, token_enc),
        )
        uid = cur.lastrowid
    token, _ = crear_sesion(uid)
    resp = RedirectResponse("/", status_code=303)
    poner_cookie(resp, token)
    return resp


@app.get("/login")
def login_form(request: Request):
    if not hay_usuarios():
        return RedirectResponse("/setup", status_code=303)
    return render(request, "login.html", error=None)


@app.post("/login")
def login_post(request: Request, username: str = Form(...), password: str = Form(...)):
    ip, usuario = f"ip:{ip_cliente(request)}", f"user:{username.strip().lower()}"
    if security.limite_login.bloqueado(ip, usuario):
        return render(
            request, "login.html",
            error=f"Demasiados intentos. Esperá {config.LOGIN_LOCK_MINUTES} minutos.",
        )
    with db.conexion() as c:
        fila = c.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
    if not security.verify_password(fila["password_hash"] if fila else None, password):
        security.limite_login.fallo(ip, usuario)
        return render(request, "login.html", error="Usuario o contraseña incorrectos")
    security.limite_login.exito(ip, usuario)
    token, _ = crear_sesion(fila["id"])
    resp = RedirectResponse("/", status_code=303)
    poner_cookie(resp, token)
    return resp


@app.post("/api/logout")
def logout(user: dict = Depends(usuario_csrf)):
    with db.conexion() as c:
        c.execute("DELETE FROM sessions WHERE token_hash = ?", (user["token_hash"],))
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(config.COOKIE_NAME, path="/")
    return resp


@app.get("/compras")
def pagina_compras(request: Request, user: dict = Depends(usuario_actual)):
    return render(request, "compras.html", user, vinculado=bool(user["token_enc"]))


@app.get("/simulador")
def pagina_simulador(request: Request, user: dict = Depends(usuario_actual)):
    return render(request, "simulador.html", user, vinculado=bool(user["token_enc"]))


@app.get("/proyeccion")
def pagina_proyeccion(request: Request, user: dict = Depends(usuario_actual)):
    return render(request, "proyeccion.html", user)


@app.get("/resumenes")
def pagina_resumenes(request: Request, user: dict = Depends(usuario_actual)):
    return render(request, "resumenes.html", user, vinculado=bool(user["token_enc"]))


@app.get("/ajustes")
def ajustes(request: Request, user: dict = Depends(usuario_actual)):
    with db.conexion() as c:
        usuarios = c.execute("SELECT id, username, is_admin FROM users ORDER BY id").fetchall()
    return render(
        request, "ajustes.html", user,
        usuarios=[dict(u) for u in usuarios],
        url_actual=user["firefly_url"] or config.DEFAULT_FIREFLY_URL,
        vinculado=bool(user["token_enc"]),
        min_password=security.MIN_PASSWORD,
    )


# ── API: ajustes ──────────────────────────────────────────────────

class FireflyIn(BaseModel):
    url: str
    token: str = ""  # vacío = conservar el token guardado


@app.post("/api/ajustes/firefly")
def guardar_firefly(datos: FireflyIn, user: dict = Depends(usuario_csrf)):
    try:
        url = normalizar_url(datos.url)
    except FireflyError as e:
        raise HTTPException(400, str(e))
    if datos.token.strip():
        token = datos.token.strip()
    elif user["token_enc"]:
        token = security.descifrar(user["token_enc"])
    else:
        raise HTTPException(400, "Ingresá el token de acceso personal")
    ff = Firefly(url, token)
    try:
        info = ff.about()
    except FireflyError as e:
        raise HTTPException(400, str(e))
    finally:
        ff.close()
    with db.conexion() as c:
        c.execute(
            "UPDATE users SET firefly_url = ?, token_enc = ? WHERE id = ?",
            (url, security.cifrar(token), user["id"]),
        )
    olvidar_cache(user["id"])
    return {"ok": True, "version": info.get("version", "")}


class TopesIn(BaseModel):
    # moneda -> tope mensual; vacío o nulo borra el tope de esa moneda
    topes: dict[str, Decimal | None]


def topes_usuario(user_id: int) -> dict[str, str]:
    with db.conexion() as c:
        return {r["moneda"]: r["monto"] for r in c.execute(
            "SELECT moneda, monto FROM topes WHERE user_id = ?", (user_id,))}


@app.get("/api/topes")
def api_topes(user: dict = Depends(usuario_actual)):
    """Topes guardados y las monedas de tus tarjetas (para ofrecer un campo por moneda)."""
    topes = topes_usuario(user["id"])
    monedas = set(topes)
    if user["token_enc"]:
        try:
            monedas |= {t["moneda"] for t in lookups_usuario(user)["tarjetas"]}
        except HTTPException:
            pass  # sin conexión a Firefly se muestran solo las monedas con tope guardado
    return {"topes": topes, "monedas": sorted(monedas)}


@app.put("/api/topes")
def guardar_topes(datos: TopesIn, user: dict = Depends(usuario_csrf)):
    filas = {}
    for moneda, monto in datos.topes.items():
        if not re.fullmatch(r"[A-Za-z0-9]{2,10}", moneda):
            raise HTTPException(400, f"Moneda inválida: {moneda}")
        if monto is not None and (not monto.is_finite() or monto <= 0 or monto.as_tuple().exponent < -8 or monto >= Decimal(10) ** 15):
            raise HTTPException(400, f"El tope de {moneda} debe ser un número positivo")
        filas[moneda.upper()] = monto
    with db.conexion() as c:
        for moneda, monto in filas.items():
            if monto is None:
                c.execute("DELETE FROM topes WHERE user_id = ? AND moneda = ?", (user["id"], moneda))
            else:
                c.execute(
                    "INSERT INTO topes (user_id, moneda, monto) VALUES (?,?,?) "
                    "ON CONFLICT(user_id, moneda) DO UPDATE SET monto = excluded.monto",
                    (user["id"], moneda, format(monto, "f")),
                )
    return {"ok": True, "topes": topes_usuario(user["id"])}


class PasswordIn(BaseModel):
    actual: str
    nueva: str


@app.post("/api/ajustes/password")
def cambiar_password(datos: PasswordIn, user: dict = Depends(usuario_csrf)):
    if not security.verify_password(user["password_hash"], datos.actual):
        raise HTTPException(400, "La contraseña actual no es correcta")
    if (msg := security.validar_password(datos.nueva)):
        raise HTTPException(400, msg)
    with db.conexion() as c:
        c.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                  (security.hash_password(datos.nueva), user["id"]))
        # cierra las demás sesiones de este usuario
        c.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                  (user["id"], user["token_hash"]))
    return {"ok": True}


class UsuarioIn(BaseModel):
    username: str
    password: str


@app.post("/api/usuarios")
def crear_usuario(datos: UsuarioIn, user: dict = Depends(solo_admin)):
    nombre = datos.username.strip()
    if not re.fullmatch(r"[\w.@-]{3,40}", nombre):
        raise HTTPException(400, "El usuario debe tener 3 a 40 caracteres (letras, números, . _ - @)")
    if (msg := security.validar_password(datos.password)):
        raise HTTPException(400, msg)
    with db.conexion() as c:
        if c.execute("SELECT 1 FROM users WHERE username = ?", (nombre,)).fetchone():
            raise HTTPException(409, "Ya existe un usuario con ese nombre")
        c.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)",
                  (nombre, security.hash_password(datos.password)))
    return {"ok": True}


@app.delete("/api/usuarios/{uid}")
def borrar_usuario(uid: int, user: dict = Depends(solo_admin)):
    if uid == user["id"]:
        raise HTTPException(400, "No podés eliminar tu propio usuario")
    with db.conexion() as c:
        c.execute("DELETE FROM users WHERE id = ?", (uid,))
    olvidar_cache(uid)
    return {"ok": True}


# ── API: datos de Firefly ─────────────────────────────────────────

@app.get("/api/lookups")
def api_lookups(refrescar: bool = False, user: dict = Depends(usuario_actual)):
    datos = lookups_usuario(user, refrescar)
    with db.conexion() as c:
        guardados = {
            r["account_id"]: r
            for r in c.execute("SELECT * FROM card_settings WHERE user_id = ?", (user["id"],))
        }
    tarjetas = []
    for t in datos["tarjetas"]:
        g = guardados.get(t["id"])
        tarjetas.append({
            **t,
            "cierre": g["cierre"] if g else None,
            "pago": (g["pago"] if g and g["pago"] else config.DIA_PAGO_DEFAULT),
        })
    return {**datos, "tarjetas": tarjetas}


# ── API: cálculo y carga de cuotas ────────────────────────────────

class PreviewIn(BaseModel):
    descripcion: str = Field(min_length=1, max_length=200)
    cuotas: int = Field(ge=1, le=config.MAX_CUOTAS)
    monto: Decimal = Field(gt=0, max_digits=15)
    fecha: date
    cierre: int = Field(ge=1, le=31)
    pago: int = Field(ge=1, le=31)
    decimales: int = Field(ge=0, le=8)
    cierre_resumen: date | None = None  # fecha real de cierre de este resumen, si difiere del día configurado


@app.post("/api/preview")
def preview(datos: PreviewIn, user: dict = Depends(usuario_csrf)):
    try:
        filas = cuotas.generar_cuotas(
            datos.descripcion.strip(), datos.monto, datos.cuotas, datos.fecha,
            datos.cierre, datos.pago, datos.decimales, datos.cierre_resumen,
        )
    except ValueError as e:
        raise HTTPException(422, str(e))
    cierre = datos.cierre_resumen or cuotas.cierre_del_resumen(datos.fecha, datos.cierre)
    return {"resumen": {
        "cierre": cierre.isoformat(), "primer_pago": filas[0]["fecha"].isoformat(),
        "manual": datos.cierre_resumen is not None,
    }, "cuotas": [
        {"n": f["n"], "fecha": f["fecha"].isoformat(), "monto": str(f["monto"]),
         "descripcion": f["descripcion"]}
        for f in filas
    ]}


class SimularIn(BaseModel):
    monto: Decimal = Field(gt=0, max_digits=15)
    fecha: date
    cierre: int = Field(ge=1, le=31)
    pago: int = Field(ge=1, le=31)
    decimales: int = Field(ge=0, le=8)
    cierre_resumen: date | None = None
    opciones: list[int] = Field(min_length=1, max_length=8)  # cantidades de cuotas a comparar

    @field_validator("opciones")
    @classmethod
    def _opciones(cls, v):
        if any(not 1 <= n <= config.MAX_CUOTAS for n in v):
            raise ValueError(f"Las cuotas van de 1 a {config.MAX_CUOTAS}")
        return sorted(set(v))


@app.post("/api/simular")
def simular(datos: SimularIn, user: dict = Depends(usuario_csrf)):
    """Calcula varias opciones de cuotas para la misma compra. No escribe nada, ni en Firefly ni en la base."""
    resultado = []
    for n in datos.opciones:
        try:
            filas = cuotas.generar_cuotas(
                "simulación", datos.monto, n, datos.fecha, datos.cierre, datos.pago, datos.decimales, datos.cierre_resumen)
        except ValueError as e:
            raise HTTPException(422, str(e))
        resultado.append({"cuotas": n, "lista": [{"n": f["n"], "fecha": f["fecha"].isoformat(), "monto": str(f["monto"])} for f in filas]})
    cierre = datos.cierre_resumen or cuotas.cierre_del_resumen(datos.fecha, datos.cierre)
    return {"cierre": cierre.isoformat(), "opciones": resultado}


class CuotaIn(BaseModel):
    n: int = Field(ge=1, le=config.MAX_CUOTAS)
    fecha: date
    monto: Decimal = Field(gt=0, max_digits=15)
    descripcion: str = Field(min_length=1, max_length=255)


class CargaIn(BaseModel):
    batch_id: str
    descripcion: str = Field(min_length=1, max_length=200)
    cuenta_id: str
    categoria_id: str | None = None
    presupuesto_id: str | None = None
    destino_id: str | None = None
    fecha_compra: date
    cierre: int = Field(ge=1, le=31)
    pago: int = Field(ge=1, le=31)
    cuotas: list[CuotaIn] = Field(min_length=1, max_length=config.MAX_CUOTAS)

    @field_validator("batch_id")
    @classmethod
    def _uuid(cls, v):
        return str(uuid.UUID(v))


def _en(lista: list[dict], id_: str | None, que: str) -> dict | None:
    if not id_:
        return None
    for x in lista:
        if x["id"] == id_:
            return x
    raise HTTPException(400, f"{que} no encontrada en tu Firefly III")


@app.post("/api/cargar")
def cargar(datos: CargaIn, user: dict = Depends(usuario_csrf)):
    listas = lookups_usuario(user)
    tarjeta = _en(listas["tarjetas"], datos.cuenta_id, "La tarjeta")
    if not tarjeta:
        raise HTTPException(400, "Falta elegir la tarjeta")
    categoria = _en(listas["categorias"], datos.categoria_id, "La categoría")
    presupuesto = _en(listas["presupuestos"], datos.presupuesto_id, "El presupuesto")
    destino = _en(listas["destinos"], datos.destino_id, "La cuenta destino")

    dec = tarjeta["decimales"]
    numeros = [c.n for c in datos.cuotas]
    if len(set(numeros)) != len(numeros):
        raise HTTPException(400, "Hay cuotas repetidas")
    for c in datos.cuotas:
        if c.monto.as_tuple().exponent < -dec:
            raise HTTPException(400, f"Cuota {c.n}: la moneda admite como máximo {dec} decimales")

    with db.conexion() as c:
        c.execute(
            """INSERT INTO card_settings (user_id, account_id, cierre, pago) VALUES (?,?,?,?)
               ON CONFLICT(user_id, account_id) DO UPDATE SET cierre = excluded.cierre, pago = excluded.pago""",
            (user["id"], tarjeta["id"], datos.cierre, datos.pago),
        )
        c.execute(
            """INSERT INTO compras (user_id, batch_id, descripcion, cuenta_id, cuenta_nombre, moneda,
                                    total, fecha_compra, n_cuotas) VALUES (?,?,?,?,?,?,?,?,?)
               ON CONFLICT(user_id, batch_id) DO UPDATE SET
                 descripcion = excluded.descripcion, total = excluded.total,
                 fecha_compra = excluded.fecha_compra, n_cuotas = excluded.n_cuotas""",
            (user["id"], datos.batch_id, datos.descripcion.strip(), tarjeta["id"], tarjeta["nombre"],
             tarjeta["moneda"], str(sum(x.monto for x in datos.cuotas)),
             datos.fecha_compra.isoformat(), len(datos.cuotas)),
        )
        hechas = {
            r["n"] for r in c.execute(
                "SELECT n FROM batches WHERE user_id = ? AND batch_id = ?",
                (user["id"], datos.batch_id),
            )
        }

    total = len(datos.cuotas)
    ff = cliente_firefly(user)
    resultados = []
    try:
        for cuota in sorted(datos.cuotas, key=lambda x: x.n):
            if cuota.n in hechas:
                resultados.append({"n": cuota.n, "ok": True, "ya_cargada": True})
                continue
            tx = {
                "type": "withdrawal",
                "date": cuota.fecha.isoformat(),
                "book_date": datos.fecha_compra.isoformat(),
                "amount": str(cuota.monto),
                "description": cuota.descripcion.strip(),
                "source_id": tarjeta["id"],
                "currency_code": tarjeta["moneda"],
            }
            if categoria:
                tx["category_id"] = categoria["id"]
            if presupuesto:
                tx["budget_id"] = presupuesto["id"]
            if destino:
                tx["destination_id"] = destino["id"]
            try:
                ff_id = ff.crear_transaccion(tx)
            except FireflyError as e:
                resultados.append({"n": cuota.n, "ok": False, "error": str(e)})
                continue
            with db.conexion() as c:
                c.execute(
                    """INSERT OR REPLACE INTO batches
                       (user_id, batch_id, n, firefly_id, fecha, monto, descripcion) VALUES (?,?,?,?,?,?,?)""",
                    (user["id"], datos.batch_id, cuota.n, ff_id, cuota.fecha.isoformat(),
                     str(cuota.monto), cuota.descripcion.strip()),
                )
            resultados.append({"n": cuota.n, "ok": True})
    finally:
        ff.close()

    return {
        "resultados": resultados,
        "creadas": sum(1 for r in resultados if r["ok"] and not r.get("ya_cargada")),
        "errores": sum(1 for r in resultados if not r["ok"]),
        "total": total,
    }


# ── API: historial y anulación ────────────────────────────────────

@app.get("/api/compras")
def listar_compras(user: dict = Depends(usuario_actual)):
    with db.conexion() as c:
        compras = c.execute(
            "SELECT * FROM compras WHERE user_id = ? ORDER BY fecha_compra DESC, created_at DESC",
            (user["id"],),
        ).fetchall()
        cuotas = c.execute(
            "SELECT batch_id, n, fecha, monto, descripcion, estado, ff_fecha, ff_monto FROM batches "
            "WHERE user_id = ? AND fecha IS NOT NULL ORDER BY batch_id, n",
            (user["id"],),
        ).fetchall()
    por_compra: dict[str, list[dict]] = {}
    for q in cuotas:
        por_compra.setdefault(q["batch_id"], []).append(
            {"n": q["n"], "fecha": q["fecha"], "monto": q["monto"], "descripcion": q["descripcion"],
             "estado": q["estado"], "ff_fecha": q["ff_fecha"], "ff_monto": q["ff_monto"]}
        )
    return {"compras": [
        {
            "batch_id": k["batch_id"], "descripcion": k["descripcion"], "tarjeta": k["cuenta_nombre"],
            "cuenta_id": k["cuenta_id"],
            "moneda": k["moneda"], "total": k["total"], "fecha_compra": k["fecha_compra"],
            "n_cuotas": k["n_cuotas"], "importada": bool(k["importada"]), "cuotas": por_compra[k["batch_id"]],
        }
        for k in compras
        if k["batch_id"] in por_compra  # una carga que falló del todo no se lista
    ]}


@app.get("/api/parecidas")
def compras_parecidas(
    cuenta_id: str = Query(max_length=40),
    descripcion: str = Query(max_length=255),
    total: Decimal = Query(gt=0, max_digits=15),
    fecha_compra: date = Query(),
    user: dict = Depends(usuario_actual),
):
    """Compras ya cargadas que se parecen a la que se está por cargar (misma tarjeta, descripción, total y fecha)."""
    nueva = {"cuenta_id": cuenta_id, "descripcion": descripcion, "total": str(total), "fecha_compra": fecha_compra.isoformat()}
    with db.conexion() as c:
        filas = c.execute(
            "SELECT batch_id, descripcion, cuenta_id, moneda, total, fecha_compra FROM compras "
            "WHERE user_id = ? AND cuenta_id = ? ORDER BY fecha_compra DESC",
            (user["id"], cuenta_id),
        ).fetchall()
    return {"parecidas": [
        {k: f[k] for k in ("batch_id", "descripcion", "moneda", "total", "fecha_compra")}
        for f in filas if cuotas.es_compra_parecida(nueva, dict(f))
    ]}


@app.get("/api/proyeccion")
def api_proyeccion(
    meses: int = Query(6, ge=1, le=24),
    desde: date | None = None,
    user: dict = Depends(usuario_actual),
):
    """Cuotas que vencen desde `desde` (hoy por defecto) en los próximos `meses` meses."""
    desde = desde or date.today()
    with db.conexion() as c:
        # lo que Firefly tiene manda: una cuota modificada cuenta con su fecha y monto de allá, una borrada no cuenta
        filas = c.execute(
            "SELECT COALESCE(b.ff_fecha, b.fecha) AS fecha, COALESCE(b.ff_monto, b.monto) AS monto, "
            "k.cuenta_id, k.cuenta_nombre, k.moneda "
            "FROM batches b JOIN compras k ON k.user_id = b.user_id AND k.batch_id = b.batch_id "
            "WHERE b.user_id = ? AND b.estado IS NOT 'borrada' "
            "AND COALESCE(b.ff_fecha, b.fecha) >= ? AND COALESCE(b.ff_fecha, b.fecha) < ?",
            (user["id"], desde.isoformat(), proyeccion.fin_exclusivo(desde, meses).isoformat()),
        ).fetchall()
    return {**proyeccion.proyectar([dict(f) for f in filas], desde, meses), "topes": topes_usuario(user["id"])}


@app.get("/api/liberacion")
def api_liberacion(desde: date | None = None, user: dict = Depends(usuario_actual)):
    """Fin de cada compra y dinero mensual que se libera, sin límite de meses (desde = hoy, lo manda el navegador)."""
    desde = desde or date.today()
    with db.conexion() as c:
        filas = c.execute(
            "SELECT COALESCE(b.ff_fecha, b.fecha) AS fecha, COALESCE(b.ff_monto, b.monto) AS monto, b.batch_id, "
            "k.cuenta_nombre, k.moneda, k.descripcion, k.n_cuotas "
            "FROM batches b JOIN compras k ON k.user_id = b.user_id AND k.batch_id = b.batch_id "
            "WHERE b.user_id = ? AND b.estado IS NOT 'borrada' AND COALESCE(b.ff_fecha, b.fecha) >= ?",
            (user["id"], desde.isoformat()),
        ).fetchall()
    return proyeccion.liberacion([dict(f) for f in filas], desde, topes_usuario(user["id"]))


# ── API: resumen mensual de cada tarjeta ──────────────────────────

class ResumenIn(BaseModel):
    cuenta_id: str = Field(min_length=1, max_length=40)
    vencimiento: date
    total: Decimal = Field(gt=0, max_digits=15, decimal_places=8)
    minimo: Decimal | None = Field(default=None, ge=0, max_digits=15, decimal_places=8)

    @model_validator(mode="after")
    def _minimo_no_supera_total(self):
        if self.minimo is not None and self.minimo > self.total:
            raise ValueError("El pago mínimo no puede ser mayor al total")
        return self


def calcular_resumenes(user_id: int) -> tuple[list[dict], list[dict], list[dict]]:
    """Resúmenes con lo calculado (cuotas, diferencia, pagado, saldo, pagos), las cuotas efectivas y los pagos."""
    with db.conexion() as c:
        resumenes = c.execute(
            "SELECT cuenta_id, mes, cuenta_nombre, moneda, vencimiento, total, minimo FROM resumenes "
            "WHERE user_id = ? ORDER BY vencimiento DESC, cuenta_nombre",
            (user_id,),
        ).fetchall()
        cuotas = c.execute(
            "SELECT k.cuenta_id, k.moneda, b.batch_id, b.n, COALESCE(b.ff_fecha, b.fecha) AS fecha, "
            "COALESCE(b.ff_monto, b.monto) AS monto "
            "FROM batches b JOIN compras k ON k.user_id = b.user_id AND k.batch_id = b.batch_id "
            "WHERE b.user_id = ? AND b.estado IS NOT 'borrada' AND b.fecha IS NOT NULL",
            (user_id,),
        ).fetchall()
        filas_pagos = c.execute(
            "SELECT pago_id, cuenta_id, mes, fecha, monto, origen_nombre, monto_origen, importado FROM pagos "
            "WHERE user_id = ? ORDER BY fecha, created_at",
            (user_id,),
        ).fetchall()
    pagos_de: dict[tuple[str, str], list[dict]] = {}
    for p in filas_pagos:
        pagos_de.setdefault((p["cuenta_id"], p["mes"]), []).append(
            {**{k: p[k] for k in ("pago_id", "fecha", "monto", "origen_nombre", "monto_origen")},
             "importado": bool(p["importado"])})
    calculado: dict[tuple[str, str], Decimal] = {}
    for q in cuotas:
        k = (q["cuenta_id"], q["fecha"][:7])
        calculado[k] = calculado.get(k, Decimal(0)) + Decimal(q["monto"])
    salida = []
    for r in resumenes:
        cuotas_mes = calculado.get((r["cuenta_id"], r["mes"]), Decimal(0))
        hechos = pagos_de.get((r["cuenta_id"], r["mes"]), [])
        pagado = sum((Decimal(p["monto"]) for p in hechos), Decimal(0))
        salida.append({
            **dict(r), "cuotas": format(cuotas_mes, "f"),
            "diferencia": format(Decimal(r["total"]) - cuotas_mes, "f"),
            "pagado": format(pagado, "f"), "saldo": format(Decimal(r["total"]) - pagado, "f"), "pagos": hechos,
        })
    return salida, [dict(q) for q in cuotas], [dict(p) for p in filas_pagos]


@app.get("/api/resumenes")
def listar_resumenes(user: dict = Depends(usuario_actual)):
    """Resúmenes cargados, cada uno con lo que la app calcula de cuotas para ese mes y la diferencia con el total."""
    salida, cuotas, _ = calcular_resumenes(user["id"])
    return {"resumenes": pagos.con_arrastre(salida), "tarjetas": pagos.deuda_por_tarjeta(salida, cuotas)}


@app.put("/api/resumenes")
def guardar_resumen(datos: ResumenIn, user: dict = Depends(usuario_csrf)):
    """Crea o reemplaza el resumen de una tarjeta para el mes de su vencimiento."""
    tarjeta = _en(lookups_usuario(user)["tarjetas"], datos.cuenta_id, "La tarjeta")
    mes = datos.vencimiento.strftime("%Y-%m")
    with db.conexion() as c:
        c.execute(
            """INSERT INTO resumenes (user_id, cuenta_id, mes, cuenta_nombre, moneda, vencimiento, total, minimo)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(user_id, cuenta_id, mes) DO UPDATE SET cuenta_nombre = excluded.cuenta_nombre,
               moneda = excluded.moneda, vencimiento = excluded.vencimiento, total = excluded.total,
               minimo = excluded.minimo""",
            (user["id"], tarjeta["id"], mes, tarjeta["nombre"], tarjeta["moneda"], datos.vencimiento.isoformat(),
             format(datos.total, "f"), None if datos.minimo is None else format(datos.minimo, "f")),
        )
    return {"ok": True, "mes": mes}


@app.delete("/api/resumenes/{cuenta_id}/{mes}")
def borrar_resumen(cuenta_id: str, mes: str, user: dict = Depends(usuario_csrf)):
    with db.conexion() as c:
        if c.execute("SELECT 1 FROM pagos WHERE user_id = ? AND cuenta_id = ? AND mes = ?",
                     (user["id"], cuenta_id, mes)).fetchone():
            raise HTTPException(409, "Este resumen tiene pagos registrados: anulalos antes de borrarlo")
        hecho = c.execute("DELETE FROM resumenes WHERE user_id = ? AND cuenta_id = ? AND mes = ?",
                          (user["id"], cuenta_id, mes)).rowcount
    if not hecho:
        raise HTTPException(404, "Resumen no encontrado")
    return {"ok": True}


class PagoIn(BaseModel):
    pago_id: str   # uuid generado al abrir el diálogo: reintentar el mismo pago no crea otra transferencia
    cuenta_id: str = Field(min_length=1, max_length=40)
    mes: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")
    fecha: date
    monto: Decimal = Field(gt=0, max_digits=15, decimal_places=8)   # en la moneda de la tarjeta
    origen_id: str = Field(min_length=1, max_length=40)
    monto_origen: Decimal | None = Field(default=None, gt=0, max_digits=15, decimal_places=8)  # si la cuenta es de otra moneda

    @field_validator("pago_id")
    @classmethod
    def _uuid(cls, v):
        return str(uuid.UUID(v))


@app.post("/api/pagos")
def registrar_pago(datos: PagoIn, user: dict = Depends(usuario_csrf)):
    """Registra el pago de un resumen: una transferencia en Firefly de la cuenta de origen a la tarjeta."""
    with db.conexion() as c:
        if c.execute("SELECT 1 FROM pagos WHERE user_id = ? AND pago_id = ?", (user["id"], datos.pago_id)).fetchone():
            return {"ok": True, "ya_registrado": True}
        if not c.execute("SELECT 1 FROM resumenes WHERE user_id = ? AND cuenta_id = ? AND mes = ?",
                         (user["id"], datos.cuenta_id, datos.mes)).fetchone():
            raise HTTPException(400, "Cargá primero el resumen de ese mes")
    listas = lookups_usuario(user)
    tarjeta = _en(listas["tarjetas"], datos.cuenta_id, "La tarjeta")
    origen = _en(listas.get("origenes", []), datos.origen_id, "La cuenta de origen")
    if not origen:
        raise HTTPException(400, "Falta elegir la cuenta de origen")
    if datos.monto.as_tuple().exponent < -tarjeta["decimales"]:
        raise HTTPException(400, f"La moneda de la tarjeta admite como máximo {tarjeta['decimales']} decimales")

    tx = {
        "type": "transfer",
        "date": datos.fecha.isoformat(),
        "description": f"Pago tarjeta {tarjeta['nombre']} {datos.mes}",
        "source_id": origen["id"],
        "destination_id": tarjeta["id"],
    }
    if origen["moneda"] == tarjeta["moneda"]:
        monto_origen = None
        tx["amount"] = format(datos.monto, "f")
    else:
        # otra moneda: «amount» es lo que sale de la cuenta de origen y «foreign_amount» lo que entra a la tarjeta
        if datos.monto_origen is None:
            raise HTTPException(400, f"Indicá cuánto se debitó de {origen['nombre']} ({origen['moneda']})")
        if datos.monto_origen.as_tuple().exponent < -origen["decimales"]:
            raise HTTPException(400, f"La moneda de la cuenta de origen admite como máximo {origen['decimales']} decimales")
        monto_origen = datos.monto_origen
        tx |= {"amount": format(monto_origen, "f"), "foreign_amount": format(datos.monto, "f"),
               "foreign_currency_code": tarjeta["moneda"]}

    ff = cliente_firefly(user)
    try:
        ff_id = ff.crear_transaccion(tx)
    except FireflyError as e:
        raise HTTPException(502, str(e))
    finally:
        ff.close()
    with db.conexion() as c:
        c.execute(
            """INSERT INTO pagos (user_id, pago_id, cuenta_id, mes, fecha, monto, origen_id, origen_nombre,
                                  monto_origen, firefly_id) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (user["id"], datos.pago_id, tarjeta["id"], datos.mes, datos.fecha.isoformat(), format(datos.monto, "f"),
             origen["id"], origen["nombre"], None if monto_origen is None else format(monto_origen, "f"), ff_id),
        )
    return {"ok": True, "ya_registrado": False}


@app.delete("/api/pagos/{pago_id}")
def anular_pago(pago_id: str, user: dict = Depends(usuario_csrf)):
    """
    Anula un pago. Si lo creó la app, borra también la transferencia en Firefly. Si se importó (la cargaste vos
    a mano en Firefly), solo se quita de la app y la transferencia queda intacta.
    """
    try:
        pago_id = str(uuid.UUID(pago_id))
    except ValueError:
        raise HTTPException(404, "Pago no encontrado")
    with db.conexion() as c:
        fila = c.execute("SELECT firefly_id, importado FROM pagos WHERE user_id = ? AND pago_id = ?",
                         (user["id"], pago_id)).fetchone()
    if not fila:
        raise HTTPException(404, "Pago no encontrado")
    if not fila["importado"]:
        ff = cliente_firefly(user)
        try:
            ff.borrar_transaccion(fila["firefly_id"])
        except FireflyError as e:
            raise HTTPException(502, str(e))
        finally:
            ff.close()
    with db.conexion() as c:
        c.execute("DELETE FROM pagos WHERE user_id = ? AND pago_id = ?", (user["id"], pago_id))
    return {"ok": True, "firefly_borrado": not fila["importado"]}


def pagos_importables(user: dict, desde: date) -> list[dict]:
    """Transferencias de Firefly hacia tus tarjetas que la app todavía no tiene como pago, con el resumen sugerido."""
    tarjetas = {t["id"]: t for t in lookups_usuario(user)["tarjetas"]}
    ff = cliente_firefly(user)
    try:
        transferencias = ff.listar_transferencias(desde.isoformat(), date.today().isoformat())
    except FireflyError as e:
        raise HTTPException(502, str(e))
    finally:
        ff.close()
    with db.conexion() as c:
        conocidos = {r["firefly_id"] for r in c.execute("SELECT firefly_id FROM pagos WHERE user_id = ?", (user["id"],))}
        resumenes = c.execute("SELECT cuenta_id, mes, vencimiento FROM resumenes WHERE user_id = ?", (user["id"],)).fetchall()
    por_tarjeta: dict[str, list[dict]] = {}
    for r in resumenes:
        por_tarjeta.setdefault(r["cuenta_id"], []).append({"mes": r["mes"], "vencimiento": r["vencimiento"]})

    salida = []
    for tr in sorted(transferencias, key=lambda t: (t["fecha"], t["id"])):
        tarjeta = tarjetas.get(tr["destino_id"])
        if not tarjeta or tr["id"] in conocidos:
            continue
        montos = pagos.montos_del_pago(tr, tarjeta)
        disponibles = sorted(por_tarjeta.get(tarjeta["id"], []), key=lambda r: r["vencimiento"])
        salida.append({
            "firefly_id": tr["id"], "fecha": tr["fecha"], "cuenta_id": tarjeta["id"], "tarjeta": tarjeta["nombre"],
            "moneda": tarjeta["moneda"], "origen_nombre": tr["origen_nombre"], "descripcion": tr["descripcion"],
            "monto": None if montos is None else format(montos[0], "f"),  # None: la transferencia no dice cuánto entró
            "monto_origen": None if montos is None or montos[1] is None else format(montos[1], "f"),
            "mes_sugerido": pagos.sugerir_mes(tr["fecha"], disponibles), "resumenes": disponibles,
            "origen_id": tr["origen_id"],
        })
    return salida


@app.get("/api/pagos/importables")
def api_pagos_importables(desde: date, user: dict = Depends(usuario_actual)):
    return {"pagos": pagos_importables(user, desde)}


class ElegidoIn(BaseModel):
    firefly_id: str = Field(min_length=1, max_length=40)
    mes: str = Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")


class ImportarPagosIn(BaseModel):
    desde: date
    elegidos: list[ElegidoIn] = Field(min_length=1, max_length=500)


@app.post("/api/pagos/importar")
def importar_pagos(datos: ImportarPagosIn, user: dict = Depends(usuario_csrf)):
    """Guarda como pagos de un resumen las transferencias elegidas. Los montos se releen de Firefly, no del navegador."""
    candidatos = {p["firefly_id"]: p for p in pagos_importables(user, datos.desde)}
    importados, omitidos = 0, []
    with db.conexion() as c:
        for e in datos.elegidos:
            p = candidatos.get(e.firefly_id)
            if p is None:
                omitidos.append({"firefly_id": e.firefly_id, "motivo": "ya no está en Firefly III o ya estaba cargado"})
            elif p["monto"] is None:
                omitidos.append({"firefly_id": e.firefly_id, "motivo": "la transferencia no indica cuánto entró a la tarjeta"})
            elif not any(r["mes"] == e.mes for r in p["resumenes"]):
                omitidos.append({"firefly_id": e.firefly_id, "motivo": "ese resumen no está cargado"})
            else:
                c.execute(
                    """INSERT INTO pagos (user_id, pago_id, cuenta_id, mes, fecha, monto, origen_id, origen_nombre,
                                          monto_origen, firefly_id, importado) VALUES (?,?,?,?,?,?,?,?,?,?,1)""",
                    (user["id"], str(uuid.uuid4()), p["cuenta_id"], e.mes, p["fecha"], p["monto"], p["origen_id"],
                     p["origen_nombre"], p["monto_origen"], p["firefly_id"]),
                )
                importados += 1
    return {"importados": importados, "omitidos": omitidos}


# ── API: tarjetas físicas y su límite ─────────────────────────────

class LimiteIn(BaseModel):
    tarjeta_id: int | None = None   # None crea una tarjeta física nueva
    nombre: str = Field(min_length=1, max_length=80)
    cuentas: list[str] = Field(min_length=1, max_length=20)   # cuentas de Firefly que son esta tarjeta
    monto: Decimal = Field(gt=0, max_digits=15, decimal_places=2)   # límite en pesos
    modo: Literal["total", "cuota"]
    desde: date   # desde cuándo rige este límite; la misma fecha lo reemplaza


def disponible_de(user_id: int, tarjeta, cuentas: list[str], vigente: dict | None, hoy: date, calculados) -> dict | None:
    """Disponible aproximado de una tarjeta física: límite − (consumo conocido + ajuste), con su desglose."""
    if vigente is None:
        return None
    salida, cuotas, filas_pagos = calculados
    deudas = {t["cuenta_id"]: t for t in pagos.deuda_por_tarjeta(salida, cuotas)}
    monedas = {r["cuenta_id"]: r["moneda"] for r in salida} | {q["cuenta_id"]: q["moneda"] for q in cuotas}
    cuentas_calc = [{"cuenta_id": i, "moneda": monedas.get(i, limites.BASE),
                     "deuda": deudas[i]["deuda"] if i in deudas else "0",
                     "ultimo_mes": deudas[i]["ultimo_mes"] if i in deudas else None} for i in cuentas]
    manual = Decimal(tarjeta["tipo_cambio"]) if tarjeta["tipo_cambio"] else None
    implicito = limites.tipo_cambio_implicito([p for p in filas_pagos if p["cuenta_id"] in cuentas])
    tipo_cambio = manual or implicito
    gasto = limites.consumo(cuentas_calc, cuotas, vigente["modo"], tipo_cambio, hoy.isoformat())
    with db.conexion() as c:
        ajuste = c.execute("SELECT fecha, disponible_banco, ajuste FROM ajustes_limite WHERE user_id = ? AND tarjeta_id = ? "
                           "ORDER BY fecha DESC LIMIT 1", (user_id, tarjeta["tarjeta_id"])).fetchone()
    valor_ajuste = Decimal(ajuste["ajuste"]) if ajuste else Decimal(0)
    limite = Decimal(vigente["monto"])
    return {
        "limite": format(limite, "f"), "modo": vigente["modo"],
        "deuda": format(gasto["deuda"], "f"), "cuotas": format(gasto["cuotas"], "f"), "consumo": format(gasto["total"], "f"),
        "ajuste": None if ajuste is None else {"fecha": ajuste["fecha"], "monto": format(valor_ajuste, "f"),
                                                "disponible_banco": ajuste["disponible_banco"]},
        "disponible": format(limite - gasto["total"] - valor_ajuste, "f"),
        "tipo_cambio": None if tipo_cambio is None else format(tipo_cambio, "f"),
        "tipo_cambio_origen": "manual" if manual else ("pagos" if implicito else None),
        "falta_tipo_cambio": gasto["falta_tipo_cambio"],
    }


@app.get("/api/limites")
def listar_limites(hoy: date | None = None, user: dict = Depends(usuario_actual)):
    """Tarjetas físicas con sus cuentas e historial de límites, y las cuentas de Firefly todavía sin agrupar."""
    hoy = hoy or date.today()
    resumenes_calculados = calcular_resumenes(user["id"])
    with db.conexion() as c:
        fisicas = c.execute("SELECT tarjeta_id, nombre, tipo_cambio FROM tarjetas_fisicas WHERE user_id = ? ORDER BY nombre",
                            (user["id"],)).fetchall()
        cuentas = c.execute("SELECT cuenta_id, tarjeta_id FROM tarjeta_cuentas WHERE user_id = ?", (user["id"],)).fetchall()
        historial = c.execute("SELECT tarjeta_id, desde, monto, modo FROM limites WHERE user_id = ? ORDER BY desde DESC",
                              (user["id"],)).fetchall()
    nombres = {}
    if user["token_enc"]:
        try:
            nombres = {t["id"]: t for t in lookups_usuario(user)["tarjetas"]}
        except HTTPException:
            pass  # sin conexión a Firefly se muestran los ids
    salida = []
    for f in fisicas:
        hist = [{k: h[k] for k in ("desde", "monto", "modo")} for h in historial if h["tarjeta_id"] == f["tarjeta_id"]]
        ids = [c["cuenta_id"] for c in cuentas if c["tarjeta_id"] == f["tarjeta_id"]]
        vigente = limites.limite_vigente(hist, hoy.isoformat())
        salida.append({
            "tarjeta_id": f["tarjeta_id"], "nombre": f["nombre"],
            "cuentas": [{"id": i, "nombre": nombres.get(i, {}).get("nombre", i), "moneda": nombres.get(i, {}).get("moneda", "")} for i in ids],
            "limites": hist, "vigente": vigente,
            "disponible": disponible_de(user["id"], f, ids, vigente, hoy, resumenes_calculados),
        })
    asignadas = {c["cuenta_id"] for c in cuentas}
    return {"tarjetas": salida, "sin_agrupar": [t for i, t in nombres.items() if i not in asignadas]}


@app.put("/api/limites")
def guardar_limite(datos: LimiteIn, user: dict = Depends(usuario_csrf)):
    """Crea o actualiza una tarjeta física (sus cuentas) y registra su límite desde una fecha."""
    if len(set(datos.cuentas)) != len(datos.cuentas):
        raise HTTPException(400, "Hay cuentas repetidas")
    existentes = {t["id"]: t for t in lookups_usuario(user)["tarjetas"]}
    for cuenta in datos.cuentas:
        if cuenta not in existentes:
            raise HTTPException(400, "Una de las cuentas no está en tu Firefly III")
    with db.conexion() as c:
        if datos.tarjeta_id is None:
            tarjeta_id = (c.execute("SELECT COALESCE(MAX(tarjeta_id), 0) + 1 FROM tarjetas_fisicas WHERE user_id = ?",
                                    (user["id"],)).fetchone()[0])
            c.execute("INSERT INTO tarjetas_fisicas (user_id, tarjeta_id, nombre) VALUES (?,?,?)",
                      (user["id"], tarjeta_id, datos.nombre.strip()))
        else:
            tarjeta_id = datos.tarjeta_id
            if not c.execute("SELECT 1 FROM tarjetas_fisicas WHERE user_id = ? AND tarjeta_id = ?",
                             (user["id"], tarjeta_id)).fetchone():
                raise HTTPException(404, "Tarjeta no encontrada")
            c.execute("UPDATE tarjetas_fisicas SET nombre = ? WHERE user_id = ? AND tarjeta_id = ?",
                      (datos.nombre.strip(), user["id"], tarjeta_id))
        for cuenta in datos.cuentas:
            otra = c.execute(
                "SELECT f.nombre FROM tarjeta_cuentas t JOIN tarjetas_fisicas f ON f.user_id = t.user_id AND f.tarjeta_id = t.tarjeta_id "
                "WHERE t.user_id = ? AND t.cuenta_id = ? AND t.tarjeta_id != ?", (user["id"], cuenta, tarjeta_id)).fetchone()
            if otra:
                raise HTTPException(400, f"«{existentes[cuenta]['nombre']}» ya pertenece a la tarjeta «{otra['nombre']}»: quitala de allá primero")
        c.execute("DELETE FROM tarjeta_cuentas WHERE user_id = ? AND tarjeta_id = ?", (user["id"], tarjeta_id))
        c.executemany("INSERT INTO tarjeta_cuentas (user_id, cuenta_id, tarjeta_id) VALUES (?,?,?)",
                      [(user["id"], cuenta, tarjeta_id) for cuenta in datos.cuentas])
        c.execute("INSERT OR REPLACE INTO limites (user_id, tarjeta_id, desde, monto, modo) VALUES (?,?,?,?,?)",
                  (user["id"], tarjeta_id, datos.desde.isoformat(), format(datos.monto, "f"), datos.modo))
    return {"ok": True, "tarjeta_id": tarjeta_id}


class CalibrarIn(BaseModel):
    disponible_banco: Decimal = Field(max_digits=15, decimal_places=2)   # lo que marca el banco hoy
    tipo_cambio: Decimal | None = Field(default=None, gt=0, max_digits=10, decimal_places=4)  # si se indica, queda guardado
    hoy: date | None = None


@app.put("/api/limites/{tarjeta_id}/calibrar")
def calibrar_limite(tarjeta_id: int, datos: CalibrarIn, user: dict = Depends(usuario_csrf)):
    """
    Guarda como ajuste lo que el banco consume y la app no ve: (límite − disponible del banco) − consumo que la app
    calcula. Es una foto de este día: se vuelve a calibrar cuando se quiera.
    """
    hoy = datos.hoy or date.today()
    with db.conexion() as c:
        tarjeta = c.execute("SELECT tarjeta_id, nombre, tipo_cambio FROM tarjetas_fisicas WHERE user_id = ? AND tarjeta_id = ?",
                            (user["id"], tarjeta_id)).fetchone()
        if not tarjeta:
            raise HTTPException(404, "Tarjeta no encontrada")
        if datos.tipo_cambio is not None:
            c.execute("UPDATE tarjetas_fisicas SET tipo_cambio = ? WHERE user_id = ? AND tarjeta_id = ?",
                      (format(datos.tipo_cambio, "f"), user["id"], tarjeta_id))
        ids = [r["cuenta_id"] for r in c.execute("SELECT cuenta_id FROM tarjeta_cuentas WHERE user_id = ? AND tarjeta_id = ?",
                                                 (user["id"], tarjeta_id))]
        hist = [dict(r) for r in c.execute("SELECT desde, monto, modo FROM limites WHERE user_id = ? AND tarjeta_id = ?",
                                           (user["id"], tarjeta_id))]
    vigente = limites.limite_vigente(hist, hoy.isoformat())
    if vigente is None:
        raise HTTPException(400, "Cargá primero el límite de esta tarjeta")
    tipo_cambio = format(datos.tipo_cambio, "f") if datos.tipo_cambio is not None else tarjeta["tipo_cambio"]
    actual = disponible_de(user["id"], {"tarjeta_id": tarjeta_id, "tipo_cambio": tipo_cambio}, ids, vigente, hoy,
                           calcular_resumenes(user["id"]))
    if actual["falta_tipo_cambio"]:
        raise HTTPException(400, "La tarjeta tiene deuda en dólares: indicá el tipo de cambio para calibrar")
    ajuste = Decimal(vigente["monto"]) - datos.disponible_banco - Decimal(actual["consumo"])
    with db.conexion() as c:
        c.execute("INSERT OR REPLACE INTO ajustes_limite (user_id, tarjeta_id, fecha, disponible_banco, ajuste) VALUES (?,?,?,?,?)",
                  (user["id"], tarjeta_id, hoy.isoformat(), format(datos.disponible_banco, "f"), format(ajuste, "f")))
    return {"ok": True, "ajuste": format(ajuste, "f")}


@app.delete("/api/limites/{tarjeta_id}")
def borrar_tarjeta_fisica(tarjeta_id: int, user: dict = Depends(usuario_csrf)):
    """Borra la tarjeta física, sus cuentas agrupadas y su historial de límites (no toca nada en Firefly)."""
    with db.conexion() as c:
        hecho = c.execute("DELETE FROM tarjetas_fisicas WHERE user_id = ? AND tarjeta_id = ?",
                          (user["id"], tarjeta_id)).rowcount
    if not hecho:
        raise HTTPException(404, "Tarjeta no encontrada")
    return {"ok": True}


@app.get("/api/proximos")
def api_proximos(
    dias: int = Query(7, ge=1, le=60),
    desde: date | None = None,
    user: dict = Depends(usuario_actual),
):
    """Próximo pago de cada tarjeta y lo que vence en los próximos `dias` días (desde = hoy, lo manda el navegador)."""
    desde = desde or date.today()
    with db.conexion() as c:
        filas = c.execute(
            "SELECT COALESCE(b.ff_fecha, b.fecha) AS fecha, COALESCE(b.ff_monto, b.monto) AS monto, b.n, "
            "k.cuenta_id, k.cuenta_nombre, k.moneda, k.descripcion, k.n_cuotas "
            "FROM batches b JOIN compras k ON k.user_id = b.user_id AND k.batch_id = b.batch_id "
            "WHERE b.user_id = ? AND b.estado IS NOT 'borrada' AND COALESCE(b.ff_fecha, b.fecha) >= ?",
            (user["id"], desde.isoformat()),
        ).fetchall()
    return proyeccion.proximos_pagos([dict(f) for f in filas], desde, dias)


class BuscarIn(BaseModel):
    desde: date  # se buscan las cuotas con fecha desde este día hasta el final (sin cortar compras por la mitad)
    solas: bool = False  # incluir los gastos sin «Cuota n/total» como compras de una sola cuota

    @field_validator("desde")
    @classmethod
    def _razonable(cls, v):
        if v.year < 2000:
            raise ValueError("La fecha es demasiado antigua")
        return v


class ImportarIn(BuscarIn):
    # cada clave son los ids de Firefly de una compra, separados por «|» (el usuario puede haber unido grupos)
    claves: list[str] = Field(min_length=1, max_length=500)


def gastos_importables(user: dict, desde: date) -> tuple[dict, list[dict]]:
    """Tarjetas y gastos de Firefly con patrón de cuota que la app todavía no conoce."""
    tarjetas = {t["id"]: t for t in lookups_usuario(user)["tarjetas"]}
    ff = cliente_firefly(user)
    try:
        gastos = ff.listar_gastos(desde.isoformat(), cuotas.sumar_meses(desde, config.MAX_CUOTAS, desde.day).isoformat())
    except FireflyError as e:
        raise HTTPException(502, str(e))
    finally:
        ff.close()
    with db.conexion() as c:
        conocidos = {r["firefly_id"] for r in c.execute(
            "SELECT firefly_id FROM batches WHERE user_id = ? AND firefly_id IS NOT NULL", (user["id"],))}
    return tarjetas, [g for g in gastos if g["id"] not in conocidos]


@app.post("/api/importar/buscar")
def buscar_importables(datos: BuscarIn, user: dict = Depends(usuario_csrf)):
    tarjetas, gastos = gastos_importables(user, datos.desde)
    return {"grupos": importar.agrupar(gastos, tarjetas, solas=datos.solas)}


@app.post("/api/importar")
def importar_compras(datos: ImportarIn, user: dict = Depends(usuario_csrf)):
    """Importa los grupos elegidos. Se vuelven a calcular acá: del navegador solo se aceptan las claves."""
    tarjetas, gastos = gastos_importables(user, datos.desde)
    cands = importar.candidatas(gastos, tarjetas, solas=datos.solas)
    elegidos, usadas = [], set()
    for clave in dict.fromkeys(datos.claves):
        ids = clave.split("|")
        if usadas & set(ids):
            raise HTTPException(400, "Una cuota está en más de una compra")
        try:
            elegidos.append(importar.armar(ids, cands, tarjetas))
        except ValueError as e:
            raise HTTPException(400, str(e))
        usadas |= set(ids)
    importadas = cuotas_importadas = 0
    with db.conexion() as c:
        for g in elegidos:
            batch = str(uuid.uuid4())
            qs = g["cuotas"]
            c.execute(
                """INSERT INTO compras (user_id, batch_id, descripcion, cuenta_id, cuenta_nombre, moneda,
                                        total, fecha_compra, n_cuotas, importada) VALUES (?,?,?,?,?,?,?,?,?,1)""",
                (user["id"], batch, g["descripcion"], g["cuenta_id"], g["cuenta_nombre"], g["moneda"],
                 str(sum(Decimal(q["monto"]) for q in qs)), qs[0]["fecha"], g["n_cuotas"]),
            )
            for q in qs:
                c.execute(
                    "INSERT INTO batches (user_id, batch_id, n, firefly_id, fecha, monto, descripcion) VALUES (?,?,?,?,?,?,?)",
                    (user["id"], batch, q["n"], q["id"], q["fecha"], q["monto"], q["descripcion"]),
                )
            importadas += 1
            cuotas_importadas += len(qs)
    return {"compras": importadas, "cuotas": cuotas_importadas}


class SincronizarIn(BaseModel):
    desde: date  # se revisan las cuotas que vencen desde esta fecha (hoy, según el navegador)


@app.post("/api/sincronizar")
def sincronizar_cuotas(datos: SincronizarIn, user: dict = Depends(usuario_csrf)):
    """Compara con Firefly las cuotas pendientes y marca las borradas o modificadas allá."""
    with db.conexion() as c:
        filas = c.execute(
            "SELECT batch_id, n, firefly_id, fecha, monto FROM batches "
            "WHERE user_id = ? AND firefly_id IS NOT NULL AND firefly_id != '' AND fecha >= ?",
            (user["id"], datos.desde.isoformat()),
        ).fetchall()
    ff = cliente_firefly(user)
    revisadas, errores = 0, []
    try:
        for f in filas:
            try:
                remoto = ff.obtener_transaccion(f["firefly_id"])
            except FireflyError as e:
                errores.append(str(e))  # una cuota que no se pudo consultar queda como estaba
                if "rechazó el token" in str(e) or "No se pudo conectar" in str(e):
                    break  # no tiene sentido seguir si falla la conexión o el token
                continue
            r = sincronizar.comparar({"fecha": f["fecha"], "monto": f["monto"]}, remoto)
            with db.conexion() as c:
                c.execute(
                    "UPDATE batches SET estado = ?, ff_fecha = ?, ff_monto = ? "
                    "WHERE user_id = ? AND batch_id = ? AND n = ?",
                    (r["estado"], r["ff_fecha"], r["ff_monto"], user["id"], f["batch_id"], f["n"]),
                )
            revisadas += 1
    finally:
        ff.close()
    with db.conexion() as c:
        cuenta = {r["estado"]: r["n"] for r in c.execute(
            "SELECT estado, COUNT(*) AS n FROM batches WHERE user_id = ? AND estado IS NOT NULL GROUP BY estado",
            (user["id"],))}
    return {
        "total": len(filas), "revisadas": revisadas,
        "borradas": cuenta.get("borrada", 0), "modificadas": cuenta.get("modificada", 0),
        "errores": len(errores), "primer_error": errores[0] if errores else None,
    }


@app.post("/api/compras/{batch_id}/aceptar-firefly")
def aceptar_firefly(batch_id: str, user: dict = Depends(usuario_csrf)):
    """Adopta lo que tiene Firefly: actualiza las cuotas modificadas y quita de la app las borradas."""
    try:
        batch_id = str(uuid.UUID(batch_id))
    except ValueError:
        raise HTTPException(404, "Compra no encontrada")
    with db.conexion() as c:
        if not c.execute("SELECT 1 FROM compras WHERE user_id = ? AND batch_id = ?",
                         (user["id"], batch_id)).fetchone():
            raise HTTPException(404, "Compra no encontrada")
        actualizadas = c.execute(
            "UPDATE batches SET fecha = ff_fecha, monto = ff_monto, estado = NULL, ff_fecha = NULL, ff_monto = NULL "
            "WHERE user_id = ? AND batch_id = ? AND estado = 'modificada'", (user["id"], batch_id)).rowcount
        quitadas = c.execute(
            "DELETE FROM batches WHERE user_id = ? AND batch_id = ? AND estado = 'borrada'",
            (user["id"], batch_id)).rowcount
        if not c.execute("SELECT 1 FROM batches WHERE user_id = ? AND batch_id = ?", (user["id"], batch_id)).fetchone():
            c.execute("DELETE FROM compras WHERE user_id = ? AND batch_id = ?", (user["id"], batch_id))
    return {"actualizadas": actualizadas, "quitadas": quitadas}


def _compra_editable(user: dict, batch_id: str) -> tuple[dict, list[dict]]:
    """La compra y sus cuotas, si se puede editar: no tiene diferencias sin resolver con Firefly III."""
    try:
        batch_id = str(uuid.UUID(batch_id))
    except ValueError:
        raise HTTPException(404, "Compra no encontrada")
    with db.conexion() as c:
        compra = c.execute("SELECT * FROM compras WHERE user_id = ? AND batch_id = ?", (user["id"], batch_id)).fetchone()
        if not compra:
            raise HTTPException(404, "Compra no encontrada")
        filas = c.execute(
            "SELECT n, firefly_id, fecha, descripcion, estado FROM batches WHERE user_id = ? AND batch_id = ? ORDER BY n",
            (user["id"], batch_id)).fetchall()
    if any(f["estado"] for f in filas):
        raise HTTPException(409, "Esta compra difiere de Firefly III: usá «Quedarme con lo de Firefly» antes de editarla")
    return dict(compra), [dict(f) for f in filas]


@app.get("/api/compras/{batch_id}/firefly")
def datos_en_firefly(batch_id: str, user: dict = Depends(usuario_actual)):
    """Cómo están cargadas hoy en Firefly III las cuotas de la compra (categoría, presupuesto y destino)."""
    compra, filas = _compra_editable(user, batch_id)
    ff = cliente_firefly(user)
    detalles = []
    try:
        for f in filas:
            if not f["firefly_id"]:
                raise HTTPException(409, f"La cuota {f['n']} no tiene transacción en Firefly III")
            try:
                d = ff.obtener_detalle(f["firefly_id"])
            except FireflyError as e:
                raise HTTPException(502, str(e))
            if d is None:
                raise HTTPException(409, f"La cuota {f['n']} ya no existe en Firefly III: sincronizá el historial primero")
            detalles.append(d)
    finally:
        ff.close()

    def campo(nombre: str) -> dict:
        valores = {(d[nombre] or {}).get("id"): d[nombre] for d in detalles}
        if len(valores) == 1:
            return {"igual": True, "valor": next(iter(valores.values()))}
        return {"igual": False, "valores": sorted({(v or {}).get("nombre") or "(ninguno)" for v in valores.values()})}

    return {
        "descripcion": compra["descripcion"], "n_cuotas": compra["n_cuotas"],
        "categoria": campo("categoria"), "presupuesto": campo("presupuesto"), "destino": campo("destino"),
        "cuotas": [{"n": f["n"], "fecha": f["fecha"]} for f in filas],
    }


class EditarIn(BaseModel):
    hoy: date  # las cuotas con fecha desde hoy son las pendientes (lo manda el navegador, por la zona horaria)
    descripcion: str | None = Field(default=None, min_length=1, max_length=200)
    categoria_id: str | None = None   # ausente = no cambia; null = quitarla
    presupuesto_id: str | None = None
    destino_id: str | None = None
    mover: int = Field(default=0, ge=-366, le=366)
    unidad: Literal["meses", "dias"] = "meses"

    @model_validator(mode="after")
    def _limites(self):
        if self.unidad == "meses" and abs(self.mover) > 24:
            raise ValueError("Se pueden correr hasta 24 meses")
        if "destino_id" in self.model_fields_set and not self.destino_id:
            raise ValueError("La cuenta destino no se puede dejar vacía")
        return self


@app.put("/api/compras/{batch_id}/editar")
def editar_compra(batch_id: str, datos: EditarIn, user: dict = Depends(usuario_csrf)):
    """
    Cambia en Firefly III y en la base los datos comunes de la compra (todas las cuotas) y corre las fechas
    de las pendientes. Se puede reintentar: cada cuota se actualiza con los mismos valores.
    """
    compra, filas = _compra_editable(user, batch_id)
    listas = lookups_usuario(user)
    pedido = datos.model_fields_set
    extra = {}
    for campo, lista, que, clave in (("categoria_id", "categorias", "La categoría", "category_id"),
                                     ("presupuesto_id", "presupuestos", "El presupuesto", "budget_id"),
                                     ("destino_id", "destinos", "La cuenta destino", "destination_id")):
        if campo in pedido:
            valor = getattr(datos, campo)
            if valor:
                _en(listas[lista], valor, que)
            extra[clave] = valor or None
    nueva_desc = datos.descripcion.strip() if datos.descripcion and datos.descripcion.strip() != compra["descripcion"] else None

    trabajo = []
    for f in filas:
        cambios = dict(extra)
        if nueva_desc:
            cambios["description"] = cuotas.generar_descripcion(nueva_desc, f["n"], compra["n_cuotas"])
        nueva_fecha = None
        if datos.mover and f["fecha"] >= datos.hoy.isoformat():
            actual = date.fromisoformat(f["fecha"])
            nueva_fecha = (cuotas.sumar_meses(actual, datos.mover, actual.day) if datos.unidad == "meses"
                           else actual + timedelta(days=datos.mover))
            cambios["date"] = nueva_fecha.isoformat()
        if cambios:
            trabajo.append((f, cambios, nueva_fecha))
    if not trabajo:
        raise HTTPException(400, "No hay nada para cambiar")

    ff = cliente_firefly(user)
    actualizadas, errores = 0, []
    try:
        for f, cambios, nueva_fecha in trabajo:
            try:
                if not f["firefly_id"]:
                    raise FireflyError("No tiene transacción en Firefly III")
                d = ff.obtener_detalle(f["firefly_id"])
                if d is None:
                    raise FireflyError("Ya no existe en Firefly III")
                ff.actualizar_transaccion(f["firefly_id"], d["journal_id"], cambios)
            except FireflyError as e:
                errores.append({"n": f["n"], "error": str(e)})
                continue
            with db.conexion() as c:
                c.execute(
                    "UPDATE batches SET descripcion = COALESCE(?, descripcion), fecha = COALESCE(?, fecha) "
                    "WHERE user_id = ? AND batch_id = ? AND n = ?",
                    (cambios.get("description"), nueva_fecha.isoformat() if nueva_fecha else None,
                     user["id"], compra["batch_id"], f["n"]))
            actualizadas += 1
    finally:
        ff.close()
    if nueva_desc and not errores:
        with db.conexion() as c:
            c.execute("UPDATE compras SET descripcion = ? WHERE user_id = ? AND batch_id = ?",
                      (nueva_desc, user["id"], compra["batch_id"]))
    return {"actualizadas": actualizadas, "errores": errores, "completa": not errores}


@app.post("/api/compras/{batch_id}/anular")
def anular_compra(batch_id: str, user: dict = Depends(usuario_csrf)):
    try:
        batch_id = str(uuid.UUID(batch_id))
    except ValueError:
        raise HTTPException(404, "Compra no encontrada")
    with db.conexion() as c:
        if not c.execute("SELECT 1 FROM compras WHERE user_id = ? AND batch_id = ?",
                         (user["id"], batch_id)).fetchone():
            raise HTTPException(404, "Compra no encontrada")
        filas = c.execute(
            "SELECT n, firefly_id FROM batches WHERE user_id = ? AND batch_id = ? ORDER BY n",
            (user["id"], batch_id),
        ).fetchall()

    ff = cliente_firefly(user)
    borradas, errores = 0, []
    try:
        for f in filas:
            try:
                if f["firefly_id"]:
                    ff.borrar_transaccion(f["firefly_id"])
            except FireflyError as e:
                errores.append({"n": f["n"], "error": str(e)})
                continue
            with db.conexion() as c:
                c.execute("DELETE FROM batches WHERE user_id = ? AND batch_id = ? AND n = ?",
                          (user["id"], batch_id, f["n"]))
            borradas += 1
    finally:
        ff.close()

    if not errores:
        with db.conexion() as c:
            c.execute("DELETE FROM compras WHERE user_id = ? AND batch_id = ?", (user["id"], batch_id))
    return {"borradas": borradas, "errores": errores, "completa": not errores}
