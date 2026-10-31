"""Cliente mínimo de la API de Firefly III."""

import re
from urllib.parse import urlparse

import httpx


class FireflyError(Exception):
    """Error con mensaje apto para mostrar al usuario."""


def normalizar_url(url: str) -> str:
    url = (url or "").strip().rstrip("/")
    url = re.sub(r"/api(/v1)?$", "", url)
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.netloc:
        raise FireflyError("La URL debe empezar con http:// o https://")
    return url


class Firefly:
    def __init__(self, url: str, token: str):
        self.base = normalizar_url(url)
        self._http = httpx.Client(
            base_url=f"{self.base}/api/v1",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            timeout=15,
        )

    def close(self):
        self._http.close()

    def _req(self, method: str, path: str, *, vacio_ok: tuple[int, ...] = (), **kw) -> dict:
        try:
            resp = self._http.request(method, path, **kw)
        except httpx.HTTPError:
            raise FireflyError(f"No se pudo conectar con Firefly III en {self.base}")
        if resp.status_code in vacio_ok:
            return {}
        if resp.status_code in (401, 403):
            raise FireflyError("Firefly III rechazó el token (inválido o sin permisos)")
        if resp.status_code == 422:
            try:
                msg = resp.json().get("message", "datos inválidos")
            except ValueError:
                msg = "datos inválidos"
            raise FireflyError(f"Firefly III rechazó la transacción: {msg}")
        if resp.status_code >= 400:
            raise FireflyError(f"Firefly III respondió con error {resp.status_code}")
        try:
            return resp.json()
        except ValueError:
            raise FireflyError("Firefly III devolvió una respuesta que no es JSON; revisá la URL")

    def _paginado(self, path: str, **params) -> list[dict]:
        resultados, page = [], 1
        while True:
            data = self._req("GET", path, params={**params, "page": page, "limit": 100})
            resultados.extend(data.get("data", []))
            total = data.get("meta", {}).get("pagination", {}).get("total_pages", 1)
            if page >= total:
                return resultados
            page += 1

    def about(self) -> dict:
        return self._req("GET", "/about").get("data", {})

    def lookups(self) -> dict:
        activas = [c for c in self._paginado("/accounts", type="asset") if c["attributes"].get("active", True)]
        cuenta = lambda c: {  # noqa: E731
            "id": c["id"],
            "nombre": c["attributes"]["name"],
            "moneda": c["attributes"]["currency_code"],
            "decimales": int(c["attributes"].get("currency_decimal_places", 2)),
        }
        tarjetas = [cuenta(c) for c in activas if c["attributes"].get("account_role") == "ccAsset"]
        # de dónde sale el pago de una tarjeta: el resto de las cuentas de activos (ej. la cuenta de débito)
        origenes = [cuenta(c) for c in activas if c["attributes"].get("account_role") != "ccAsset"]
        categorias = [
            {"id": c["id"], "nombre": c["attributes"]["name"]}
            for c in self._paginado("/categories")
        ]
        presupuestos = [
            {"id": p["id"], "nombre": p["attributes"]["name"]}
            for p in self._paginado("/budgets")
            if p["attributes"].get("active", True)
        ]
        destinos = [
            {"id": c["id"], "nombre": c["attributes"]["name"]}
            for c in self._paginado("/accounts", type="expense")
        ]
        return {
            "tarjetas": tarjetas,
            "origenes": origenes,
            "categorias": categorias,
            "presupuestos": presupuestos,
            "destinos": destinos,
        }

    def crear_transaccion(self, tx: dict) -> str:
        data = self._req("POST", "/transactions", json={"transactions": [tx]})
        return str(data.get("data", {}).get("id", ""))

    def borrar_transaccion(self, ff_id: str) -> None:
        """Borra una transacción. Si ya no existe (404) se considera borrada."""
        self._req("DELETE", f"/transactions/{ff_id}", vacio_ok=(200, 204, 404))

    def obtener_transaccion(self, ff_id: str) -> dict | None:
        """Fecha (AAAA-MM-DD) y monto de una transacción, o None si ya no existe (404)."""
        data = self._req("GET", f"/transactions/{ff_id}", vacio_ok=(404,))
        if not data:
            return None
        try:
            tx = data["data"]["attributes"]["transactions"][0]
            return {"fecha": tx["date"][:10], "monto": str(tx["amount"])}
        except (KeyError, IndexError, TypeError):
            raise FireflyError("Firefly III devolvió una transacción con un formato inesperado")

    def obtener_detalle(self, ff_id: str) -> dict | None:
        """Cómo está cargada una transacción en Firefly III (None si ya no existe)."""
        data = self._req("GET", f"/transactions/{ff_id}", vacio_ok=(404,))
        if not data:
            return None
        try:
            partes = data["data"]["attributes"]["transactions"]
            if len(partes) != 1:
                raise FireflyError("Una de las cuotas está dividida en varias partes en Firefly III; editala allá")
            t = partes[0]
            ref = lambda id_, nombre: {"id": str(id_), "nombre": nombre or ""} if id_ else None  # noqa: E731
            return {
                "journal_id": str(t["transaction_journal_id"]), "fecha": str(t["date"])[:10],
                "monto": str(t["amount"]), "descripcion": t.get("description") or "",
                "categoria": ref(t.get("category_id"), t.get("category_name")),
                "presupuesto": ref(t.get("budget_id"), t.get("budget_name")),
                "destino": ref(t.get("destination_id"), t.get("destination_name")),
            }
        except (KeyError, IndexError, TypeError):
            raise FireflyError("Firefly III devolvió una transacción con un formato inesperado")

    def actualizar_transaccion(self, ff_id: str, journal_id: str, cambios: dict) -> None:
        """Cambia solo los campos indicados de una transacción (los demás quedan como están)."""
        self._req("PUT", f"/transactions/{ff_id}", json={
            "apply_rules": False, "fire_webhooks": False,
            "transactions": [{"transaction_journal_id": journal_id, **cambios}]})

    def listar_gastos(self, desde: str, hasta: str) -> list[dict]:
        """Gastos entre dos fechas (AAAA-MM-DD). Las transacciones divididas (varias partes) se omiten."""
        gastos = []
        for grupo in self._paginado("/transactions", type="withdrawal", start=desde, end=hasta):
            partes = grupo.get("attributes", {}).get("transactions", [])
            if len(partes) != 1:
                continue
            t = partes[0]
            gastos.append({
                "id": str(grupo["id"]), "fecha": str(t["date"])[:10], "monto": str(t["amount"]),
                "descripcion": t.get("description") or "", "cuenta_id": str(t.get("source_id") or ""),
            })
        return gastos

    def listar_transferencias(self, desde: str, hasta: str) -> list[dict]:
        """Transferencias entre dos fechas (AAAA-MM-DD). Las divididas (varias partes) se omiten."""
        transferencias = []
        for grupo in self._paginado("/transactions", type="transfer", start=desde, end=hasta):
            partes = grupo.get("attributes", {}).get("transactions", [])
            if len(partes) != 1:
                continue
            t = partes[0]
            extranjero = t.get("foreign_amount")
            transferencias.append({
                "id": str(grupo["id"]), "fecha": str(t["date"])[:10], "monto": str(t["amount"]),
                "moneda": t.get("currency_code") or "",
                "monto_extranjero": str(extranjero) if extranjero else None,
                "moneda_extranjera": t.get("foreign_currency_code") or None,
                "origen_id": str(t.get("source_id") or ""), "origen_nombre": t.get("source_name") or "",
                "destino_id": str(t.get("destination_id") or ""), "descripcion": t.get("description") or "",
            })
        return transferencias
