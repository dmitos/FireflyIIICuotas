"""Compara las cuotas guardadas con lo que hay en Firefly III (sin dependencias de web ni API)."""

from decimal import Decimal

BORRADA = "borrada"
MODIFICADA = "modificada"


def _con_decimales_de(monto: str, referencia: str) -> str:
    """El monto de Firefly (viene con muchos ceros) con los decimales de la cuota guardada, si no pierde valor."""
    d = Decimal(monto)
    dec = max(-Decimal(referencia).as_tuple().exponent, 0)
    q = d.quantize(Decimal(1).scaleb(-dec))
    return str(q) if q == d else format(d.normalize(), "f")


def comparar(local: dict, remoto: dict | None) -> dict:
    """
    `local`: fecha (ISO) y monto de la cuota guardada. `remoto`: fecha y monto en Firefly,
    o None si la transacción ya no existe. Devuelve el estado (None = coincide) y,
    si fue modificada, los valores que tiene Firefly.
    """
    if remoto is None:
        return {"estado": BORRADA, "ff_fecha": None, "ff_monto": None}
    monto = _con_decimales_de(remoto["monto"], local["monto"])
    if remoto["fecha"] == local["fecha"] and Decimal(monto) == Decimal(local["monto"]):
        return {"estado": None, "ff_fecha": None, "ff_monto": None}
    return {"estado": MODIFICADA, "ff_fecha": remoto["fecha"], "ff_monto": monto}
