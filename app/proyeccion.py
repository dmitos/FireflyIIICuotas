"""Proyección de cuotas por mes y tarjeta (sin dependencias de web ni API)."""

from datetime import date, timedelta
from decimal import Decimal

from .cuotas import sumar_meses


def rango_meses(desde: date, cantidad: int) -> list[str]:
    """Los `cantidad` meses (AAAA-MM) que empiezan en el mes de `desde`."""
    inicio = desde.replace(day=1)
    return [sumar_meses(inicio, i, 1).strftime("%Y-%m") for i in range(cantidad)]


def fin_exclusivo(desde: date, cantidad: int) -> date:
    """Primer día del mes siguiente a la ventana de `cantidad` meses."""
    return sumar_meses(desde.replace(day=1), cantidad, 1)


def proyectar(filas: list[dict], desde: date, cantidad: int) -> dict:
    """
    Suma las cuotas que vencen desde `desde` (inclusive) dentro de la ventana de meses,
    por mes y tarjeta. Cada tarjeta tiene una sola moneda, así que los totales se dan
    por moneda y nunca se mezclan. Cada fila trae: fecha (ISO), monto, cuenta_id,
    cuenta_nombre y moneda.
    """
    meses = rango_meses(desde, cantidad)
    limite = fin_exclusivo(desde, cantidad)
    montos: dict[str, dict[str, Decimal]] = {m: {} for m in meses}
    totales: dict[str, dict[str, Decimal]] = {m: {} for m in meses}
    tarjetas: dict[str, dict] = {}

    for f in filas:
        fecha = date.fromisoformat(f["fecha"])
        if not desde <= fecha < limite:
            continue
        mes, monto = f["fecha"][:7], Decimal(f["monto"])
        por_tarjeta = montos[mes]
        por_tarjeta[f["cuenta_id"]] = por_tarjeta.get(f["cuenta_id"], Decimal(0)) + monto
        por_moneda = totales[mes]
        por_moneda[f["moneda"]] = por_moneda.get(f["moneda"], Decimal(0)) + monto
        tarjetas[f["cuenta_id"]] = {"id": f["cuenta_id"], "nombre": f["cuenta_nombre"], "moneda": f["moneda"]}

    return {
        "desde": desde.isoformat(),
        "meses": meses,
        "tarjetas": sorted(tarjetas.values(), key=lambda t: (t["moneda"], t["nombre"].lower())),
        "monedas": sorted({t["moneda"] for t in tarjetas.values()}),
        "montos": {m: {k: str(v) for k, v in d.items()} for m, d in montos.items()},
        "totales": {m: {k: str(v) for k, v in d.items()} for m, d in totales.items()},
    }


def proximos_pagos(filas: list[dict], desde: date, dias: int) -> dict:
    """
    Qué se paga pronto. Una cuota vence en el día de pago de su resumen, así que el próximo pago de una
    tarjeta es el primer día desde `desde` (inclusive) con cuotas, y suma todas las de ese día.
    `ventana` suma, por moneda, lo que vence desde `desde` y hasta `dias` días después (inclusive).
    Cada fila trae: fecha (ISO), monto, cuenta_id, cuenta_nombre, moneda, descripcion, n y n_cuotas.
    """
    hasta = desde + timedelta(days=dias)
    tarjetas: dict[str, dict] = {}
    ventana: dict[str, dict] = {}
    for f in sorted((f for f in filas if f["fecha"] >= desde.isoformat()), key=lambda f: (f["fecha"], f["descripcion"].lower(), f["n"])):
        t = tarjetas.setdefault(f["cuenta_id"], {
            "id": f["cuenta_id"], "nombre": f["cuenta_nombre"], "moneda": f["moneda"],
            "fecha": f["fecha"], "total": Decimal(0), "cuotas": []})
        monto = Decimal(f["monto"])
        if f["fecha"] == t["fecha"]:  # solo el primer día con cuotas de esta tarjeta
            t["total"] += monto
            t["cuotas"].append({"descripcion": f["descripcion"], "n": f["n"], "n_cuotas": f["n_cuotas"], "monto": str(monto)})
        if date.fromisoformat(f["fecha"]) <= hasta:
            v = ventana.setdefault(f["moneda"], {"total": Decimal(0), "cantidad": 0})
            v["total"] += monto
            v["cantidad"] += 1
    return {
        "desde": desde.isoformat(), "hasta": hasta.isoformat(), "dias": dias,
        "tarjetas": sorted(({**t, "total": str(t["total"])} for t in tarjetas.values()),
                           key=lambda t: (t["fecha"], t["nombre"].lower())),
        "ventana": {m: {"total": str(v["total"]), "cantidad": v["cantidad"]} for m, v in sorted(ventana.items())},
    }


def liberacion(filas: list[dict], desde: date, topes: dict[str, str] | None = None) -> dict:
    """
    Cuándo termina cada compra y cuánto dinero mensual se libera. Considera las cuotas desde `desde`
    (inclusive) sin límite de meses. Por moneda: `libre` es el mes de la última cuota, `meses` lista los meses
    en que termina alguna compra con lo que se libera (la cuota mensual de esas compras) y `bajo_tope` el primer
    mes cuyo total cae al tope mensual (None si no hay tope o ya se está por debajo).
    Cada fila trae: fecha (ISO), monto, batch_id, descripcion, cuenta_nombre, moneda y n_cuotas.
    """
    compras: dict[tuple[str, str], dict] = {}
    totales: dict[str, dict[str, Decimal]] = {}
    for f in filas:
        if f["fecha"] < desde.isoformat():
            continue
        monto, mes = Decimal(f["monto"]), f["fecha"][:7]
        t = totales.setdefault(f["moneda"], {})
        t[mes] = t.get(mes, Decimal(0)) + monto
        c = compras.setdefault((f["moneda"], f["batch_id"]), {
            "descripcion": f["descripcion"], "tarjeta": f["cuenta_nombre"], "moneda": f["moneda"],
            "fin": mes, "restantes": 0, "monto": Decimal(0)})
        c["restantes"] += 1
        if mes > c["fin"]:
            c["fin"], c["monto"] = mes, Decimal(0)
        if mes == c["fin"]:
            c["monto"] += monto  # lo que se paga de esta compra en su último mes

    monedas = []
    for moneda in sorted(totales):
        lista = sorted((c for (m, _), c in compras.items() if m == moneda),
                       key=lambda c: (c["fin"], c["descripcion"].lower()))
        por_mes: dict[str, dict] = {}
        for c in lista:
            r = por_mes.setdefault(c["fin"], {"mes": c["fin"], "libera": Decimal(0), "compras": 0})
            r["libera"] += c["monto"]
            r["compras"] += 1
        libre = lista[-1]["fin"]
        bajo_tope = None
        tope = Decimal((topes or {}).get(moneda) or 0)
        if tope:
            meses = rango_meses(desde, 1200)
            hasta = meses.index(libre) + 1  # el mes siguiente al último ya está en cero
            if totales[moneda].get(meses[0], Decimal(0)) > tope:
                bajo_tope = next(m for m in meses[1:hasta + 1] if totales[moneda].get(m, Decimal(0)) <= tope)
        monedas.append({
            "moneda": moneda, "libre": libre, "bajo_tope": bajo_tope, "tope": str(tope) if tope else None,
            "meses": [{**r, "libera": str(r["libera"])} for r in sorted(por_mes.values(), key=lambda r: r["mes"])],
            "compras": [{**c, "monto": str(c["monto"])} for c in lista],
        })
    return {"desde": desde.isoformat(), "monedas": monedas}
