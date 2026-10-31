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


def _mes_anterior(mes: str) -> str:
    a, m = int(mes[:4]), int(mes[5:])
    return f"{a - 1}-12" if m == 1 else f"{a}-{m - 1:02d}"


def con_arrastre(resumenes: list[dict]) -> list[dict]:
    """
    Agrega a cada resumen `arrastre`: lo que quedó sin pagar del resumen del mes anterior de la misma tarjeta
    (informativo: el total del banco ya lo incluye). Es "0" si no quedó nada y None si ese resumen no está cargado.
    Cada resumen trae: cuenta_id, mes y saldo.
    """
    saldos = {(r["cuenta_id"], r["mes"]): Decimal(r["saldo"]) for r in resumenes}
    salida = []
    for r in resumenes:
        previo = saldos.get((r["cuenta_id"], _mes_anterior(r["mes"])))
        arrastre = None if previo is None else max(previo, Decimal(0))
        salida.append({**r, "arrastre": None if arrastre is None else format(arrastre, "f")})
    return salida


def deuda_por_tarjeta(resumenes: list[dict], cuotas: list[dict]) -> list[dict]:
    """
    Lo que se debe hoy por cada tarjeta: el saldo de su último resumen cargado. El total de un resumen ya incluye
    lo que quedó sin pagar del anterior, así que no se suman los saldos de todos los meses (se contaría doble).
    `por_vencer` son las cuotas ya cargadas con vencimiento posterior a ese resumen: todavía no están en un estado
    de cuenta. Los resúmenes traen cuenta_id, cuenta_nombre, moneda, mes, vencimiento y saldo; las cuotas, cuenta_id,
    fecha y monto.
    """
    por_cuenta: dict[str, list[dict]] = {}
    for r in resumenes:
        por_cuenta.setdefault(r["cuenta_id"], []).append(r)
    salida = []
    for cuenta_id, lista in por_cuenta.items():
        ultimo = max(lista, key=lambda r: r["vencimiento"])
        por_vencer = sum((Decimal(q["monto"]) for q in cuotas
                          if q["cuenta_id"] == cuenta_id and q["fecha"][:7] > ultimo["mes"]), Decimal(0))
        salida.append({
            "cuenta_id": cuenta_id, "nombre": ultimo["cuenta_nombre"], "moneda": ultimo["moneda"],
            "deuda": ultimo["saldo"], "ultimo_mes": ultimo["mes"], "vencimiento": ultimo["vencimiento"],
            "desde": min(r["mes"] for r in lista), "por_vencer": format(por_vencer, "f"),
        })
    return sorted(salida, key=lambda t: (t["moneda"], t["nombre"].lower()))
