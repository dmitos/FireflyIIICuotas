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
