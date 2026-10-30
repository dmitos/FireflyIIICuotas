"""Lógica de fechas, montos y descripciones de las cuotas (sin dependencias de web ni API)."""

import unicodedata
from calendar import monthrange
from datetime import date
from decimal import Decimal


def sumar_meses(fecha: date, meses: int, dia: int) -> date:
    """Fecha en el mes `meses` posteriores a `fecha`, con el día pedido (ajustado al largo del mes)."""
    indice = fecha.year * 12 + (fecha.month - 1) + meses
    anio, mes = divmod(indice, 12)
    mes += 1
    return date(anio, mes, min(dia, monthrange(anio, mes)[1]))


MAX_DIAS_CIERRE = 62  # tope para un cierre indicado a mano: evita errores de tipeo (año, mes)


def cierre_del_resumen(fecha_compra: date, dia_cierre: int) -> date:
    """
    Fecha de cierre del resumen que incluye la compra. Si la compra es antes del día de
    cierre entra en el resumen de ese mes; si es desde el cierre en adelante, en el del mes siguiente.
    """
    cierre = min(dia_cierre, monthrange(fecha_compra.year, fecha_compra.month)[1])
    return sumar_meses(fecha_compra, 0 if fecha_compra.day < cierre else 1, dia_cierre)


def primer_pago(cierre: date, dia_pago: int) -> date:
    """
    El resumen se paga el primer día de pago posterior a su cierre: el mismo mes si el día
    de pago es mayor que el de cierre (cierre 5, pago 6), el mes siguiente si no (cierre 26, pago 10).
    """
    pago = sumar_meses(cierre, 0, dia_pago)
    return pago if pago > cierre else sumar_meses(cierre, 1, dia_pago)


def calcular_fechas(
    fecha_compra: date,
    dia_cierre: int,
    dia_pago: int,
    cantidad: int,
    cierre_resumen: date | None = None,
) -> list[date]:
    """
    Cada cuota se fecha el día de pago del mes en que se paga el resumen que la incluye;
    la primera, el primer día de pago posterior al cierre de ese resumen, y cada cuota
    siguiente un mes después. El cierre sale del día de cierre de la tarjeta, salvo que se
    indique `cierre_resumen` (la fecha real, cuando el cierre se corrió ese mes).
    """
    if cierre_resumen is None:
        cierre_resumen = cierre_del_resumen(fecha_compra, dia_cierre)
    elif not 0 <= (cierre_resumen - fecha_compra).days <= MAX_DIAS_CIERRE:
        raise ValueError(
            f"El cierre del resumen debe ser desde la fecha de la compra hasta {MAX_DIAS_CIERRE} días después"
        )
    pago = primer_pago(cierre_resumen, dia_pago)
    return [sumar_meses(pago, i, dia_pago) for i in range(cantidad)]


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
    cierre_resumen: date | None = None,
) -> list[dict]:
    fechas = calcular_fechas(fecha_compra, dia_cierre, dia_pago, cantidad, cierre_resumen)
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


def _sin_acentos(texto: str) -> str:
    base = unicodedata.normalize("NFD", texto.strip().lower())
    return " ".join("".join(c for c in base if not unicodedata.combining(c)).split())


def es_compra_parecida(nueva: dict, existente: dict, dias: int = 7, tolerancia: Decimal = Decimal("0.02")) -> bool:
    """
    ¿La compra `nueva` parece repetir a `existente`? Misma tarjeta, descripción igual o contenida en la otra
    (sin mayúsculas ni acentos), total dentro de `tolerancia` y fecha de compra a no más de `dias` días.
    Cada compra trae: cuenta_id, descripcion, total y fecha_compra (ISO).
    """
    if nueva["cuenta_id"] != existente["cuenta_id"]:
        return False
    a, b = _sin_acentos(nueva["descripcion"]), _sin_acentos(existente["descripcion"])
    if not a or not b or not (a == b or (min(len(a), len(b)) >= 3 and (a in b or b in a))):
        return False
    ta, tb = Decimal(nueva["total"]), Decimal(existente["total"])
    if abs(ta - tb) > max(ta, tb) * tolerancia:
        return False
    return abs((date.fromisoformat(nueva["fecha_compra"]) - date.fromisoformat(existente["fecha_compra"])).days) <= dias
