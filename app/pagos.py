"""Pagos de tarjeta que ya están en Firefly III como transferencias (sin dependencias de web ni API)."""

from datetime import date
from decimal import Decimal

MAX_DIAS = 45  # más lejos que esto del vencimiento más cercano, no se propone ningún resumen


def limpiar(texto: str, decimales: int) -> Decimal:
    """El monto de Firefly (trae ceros de más) con los decimales de la moneda, si no pierde valor."""
    d = Decimal(texto)
    q = d.quantize(Decimal(1).scaleb(-decimales))
    return q if q == d else d.normalize()


def montos_del_pago(tr: dict, tarjeta: dict) -> tuple[Decimal, Decimal | None] | None:
    """
    (monto en la moneda de la tarjeta, monto debitado de la cuenta de origen si es de otra moneda), o None si
    la transferencia no dice cuánto entró a la tarjeta. En Firefly «monto» está en la moneda de la cuenta de
    origen y «monto_extranjero» en la de destino cuando difieren.
    """
    if tr["moneda"] == tarjeta["moneda"]:
        return limpiar(tr["monto"], tarjeta["decimales"]), None
    extranjero = tr.get("monto_extranjero")
    if tr.get("moneda_extranjera") == tarjeta["moneda"] and extranjero and Decimal(extranjero) > 0:
        return limpiar(extranjero, tarjeta["decimales"]), limpiar(tr["monto"], 2)
    return None


def sugerir_mes(fecha: str, resumenes: list[dict]) -> str | None:
    """El mes del resumen cuyo vencimiento está más cerca de la fecha del pago (el posterior si empatan)."""
    f = date.fromisoformat(fecha)
    cercanos = [(abs((date.fromisoformat(r["vencimiento"]) - f).days), -date.fromisoformat(r["vencimiento"]).toordinal(), r["mes"])
                for r in resumenes]
    if not cercanos:
        return None
    dias, _, mes = min(cercanos)
    return mes if dias <= MAX_DIAS else None
