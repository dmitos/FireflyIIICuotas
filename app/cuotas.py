"""Lógica de fechas, montos y descripciones de las cuotas (sin dependencias de web ni API)."""

from calendar import monthrange
from datetime import date
from decimal import Decimal


def sumar_meses(fecha: date, meses: int, dia: int) -> date:
    """Fecha en el mes `meses` posteriores a `fecha`, con el día pedido (ajustado al largo del mes)."""
    indice = fecha.year * 12 + (fecha.month - 1) + meses
    anio, mes = divmod(indice, 12)
    mes += 1
    return date(anio, mes, min(dia, monthrange(anio, mes)[1]))


def calcular_fechas(fecha_compra: date, dia_cierre: int, dia_pago: int, cantidad: int) -> list[date]:
    """
    Cada cuota se fecha el día de pago del mes en que se paga el resumen que la incluye.
    Si la compra es antes del día de cierre, entra en el resumen de ese mes; si es desde
    el cierre en adelante, entra en el del mes siguiente. El resumen se paga el primer día
    de pago posterior a su cierre: el mismo mes si el día de pago es mayor que el de cierre
    (cierre 5, pago 6), el mes siguiente si no (cierre 26, pago 10). Cada cuota siguiente
    se paga un mes después.
    """
    cierre = min(dia_cierre, monthrange(fecha_compra.year, fecha_compra.month)[1])
    meses_hasta_resumen = 0 if fecha_compra.day < cierre else 1
    meses_hasta_pago = 0 if dia_pago > dia_cierre else 1
    return [
        sumar_meses(fecha_compra, meses_hasta_resumen + meses_hasta_pago + i, dia_pago)
        for i in range(cantidad)
    ]


def calcular_montos(total: Decimal, cantidad: int, decimales: int) -> list[Decimal]:
    """
    Reparte `total` en partes iguales de la unidad mínima de la moneda (`decimales`).
    El resto de la división se suma a la última cuota, así la suma siempre da el total.
    """
    if total.as_tuple().exponent < -decimales:
        raise ValueError(f"El monto admite como máximo {decimales} decimales")
    factor = 10 ** decimales
    unidades = int(total * factor)
    base = unidades // cantidad
    partes = [base] * cantidad
    partes[-1] += unidades - base * cantidad
    return [Decimal(p).scaleb(-decimales) for p in partes]


def generar_descripcion(base: str, numero: int, total: int) -> str:
    if total == 1:
        return base
    sufijo = f"Cuota {numero}/{total}"
    if numero == total:
        sufijo += " (última)"
    return f"{base} - {sufijo}"


def generar_cuotas(
    descripcion: str,
    total: Decimal,
    cantidad: int,
    fecha_compra: date,
    dia_cierre: int,
    dia_pago: int,
    decimales: int,
) -> list[dict]:
    fechas = calcular_fechas(fecha_compra, dia_cierre, dia_pago, cantidad)
    montos = calcular_montos(total, cantidad, decimales)
    return [
        {
            "n": i,
            "fecha": f,
            "monto": m,
            "descripcion": generar_descripcion(descripcion, i, cantidad),
        }
        for i, (f, m) in enumerate(zip(fechas, montos), 1)
    ]
