"""Proyección de cuotas por mes y tarjeta (sin dependencias de web ni API)."""

from datetime import date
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
