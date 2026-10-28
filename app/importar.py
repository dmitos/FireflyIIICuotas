"""Agrupa en compras las cuotas cargadas a mano en Firefly III (sin dependencias de web ni API)."""

import re
from datetime import date
from decimal import Decimal

from . import config

# «TV - Cuota 2/6» y «TV - Cuota 6/6 (última)», el formato que genera esta app
PATRON = re.compile(r"^(?P<base>.+?)\s*-\s*Cuota\s+(?P<n>\d+)\s*/\s*(?P<total>\d+)(?:\s*\(\s*[uú]ltima\s*\))?\s*$", re.IGNORECASE)
# Formato libre, para lo cargado a mano: «bidet 1/3», «bidet - 1/3», «bidet cuota 1/3», «bidet - Cuota 1/3 (última)»
PATRON_LIBRE = re.compile(
    r"^(?P<base>.+?)\s*(?:-\s*)?(?:cuotas?\s+)?(?<!\d)(?P<n>\d+)\s*/\s*(?P<total>\d+)(?:\s*\(\s*[uú]ltima\s*\))?\s*$", re.IGNORECASE)


def parsear(descripcion: str, libre: bool = False) -> tuple[str, int, int] | None:
    """
    (descripción base, número, total) si la descripción tiene el patrón «Cuota n/total».
    Con `libre` también acepta «n/total» al final sin la palabra «Cuota» ni el guion.
    """
    m = (PATRON_LIBRE if libre else PATRON).match((descripcion or "").strip())
    if not m:
        return None
    n, total = int(m["n"]), int(m["total"])
    base = m["base"].strip()
    if not base or not 1 <= n <= total <= config.MAX_CUOTAS:
        return None
    return base, n, total


def _monto(texto: str, decimales: int) -> Decimal:
    """El monto de Firefly (trae ceros de más) con los decimales de la moneda, si no pierde valor."""
    d = Decimal(texto)
    q = d.quantize(Decimal(1).scaleb(-decimales))
    return q if q == d else d.normalize()


# Diferencia máxima de monto (en la moneda de la tarjeta) para considerar que dos cuotas son de la misma compra:
# a veces se ajusta una cuota a mano, por ejemplo para que la suma dé el total.
TOLERANCIA = Decimal(5)


MAX_DIAS_ENTRE_CUOTAS = 62  # las cuotas de una compra van una después de otra, más o menos una por mes


def _encaja(cadena: dict, cuota: dict) -> bool:
    """¿La cuota sigue a la última de la cadena? Número consecutivo, fecha posterior y cercana, y monto parecido."""
    ultima = cadena["cuotas"][-1]
    dias = (date.fromisoformat(cuota["fecha"]) - date.fromisoformat(ultima["fecha"])).days
    if ultima["n"] != cuota["n"] - 1 or not 0 < dias <= MAX_DIAS_ENTRE_CUOTAS:
        return False
    return abs(cuota["monto"] - cadena["referencia"]) <= TOLERANCIA


def candidatas(gastos: list[dict], tarjetas: dict[str, dict], excluir: set[str] = frozenset(),
               solas: bool = False) -> dict[str, dict]:
    """
    Los gastos con patrón «Cuota n/total» de tus tarjetas que la app no conoce, por id de Firefly.
    Con `solas`, los gastos sin patrón también entran, como compras de una sola cuota (así carga la app
    las compras en una cuota: la descripción queda tal cual) y se acepta «n/total» sin la palabra «Cuota».
    """
    resultado = {}
    for g in gastos:
        t = tarjetas.get(g["cuenta_id"])
        if not t or g["id"] in excluir:
            continue
        parsed = parsear(g["descripcion"], libre=solas)
        sola = parsed is None
        descripcion = (g["descripcion"] or "").strip()
        if sola and (not solas or not descripcion):
            continue
        base, n, total = parsed or (descripcion, 1, 1)
        resultado[g["id"]] = {
            "id": g["id"], "n": n, "total": total, "cuenta_id": g["cuenta_id"], "fecha": g["fecha"],
            "monto": _monto(g["monto"], t["decimales"]), "descripcion": descripcion, "base": base, "sola": sola}
    return resultado


def _grupo(qs: list[dict], tarjeta: dict, ambiguo: bool) -> dict:
    return {
        "sola": len(qs) == 1 and qs[0].get("sola", False),
        "clave": "|".join(q["id"] for q in qs),
        "cuenta_id": qs[0]["cuenta_id"], "cuenta_nombre": tarjeta["nombre"], "moneda": tarjeta["moneda"],
        "descripcion": qs[0]["base"], "n_cuotas": qs[0]["total"],
        "ambiguo": ambiguo, "parcial": len(qs) < qs[0]["total"],
        "cuotas": [{"id": q["id"], "n": q["n"], "fecha": q["fecha"], "monto": str(q["monto"]),
                    "descripcion": q["descripcion"]} for q in qs],
    }


def armar(ids: list[str], cands: dict[str, dict], tarjetas: dict[str, dict]) -> dict:
    """
    Una compra con las cuotas que el usuario eligió juntar, aunque no encajen con la regla automática.
    Tienen que ser de la misma tarjeta, del mismo total de cuotas y sin números repetidos.
    """
    if len(set(ids)) != len(ids) or any(i not in cands for i in ids):
        raise ValueError("Alguna cuota ya no está disponible en Firefly III")
    qs = sorted((cands[i] for i in ids), key=lambda q: (q["n"], q["fecha"]))
    if len({q["cuenta_id"] for q in qs}) > 1:
        raise ValueError("Las cuotas son de tarjetas distintas")
    if len({q["total"] for q in qs}) > 1:
        raise ValueError("Las cuotas son de compras con distinta cantidad de cuotas")
    if len({q["n"] for q in qs}) < len(qs):
        raise ValueError("Hay dos cuotas con el mismo número")
    return _grupo(qs, tarjetas[qs[0]["cuenta_id"]], False)


def agrupar(gastos: list[dict], tarjetas: dict[str, dict], excluir: set[str] = frozenset(),
            solas: bool = False) -> list[dict]:
    """
    Arma compras con los gastos que tienen el patrón «Cuota n/total». Cada gasto trae
    id, fecha (ISO), monto, descripcion y cuenta_id; `tarjetas` va por id (nombre, moneda, decimales).
    Dentro de una misma tarjeta, descripción base y total, una compra tiene una cuota de cada número,
    una fecha posterior a la anterior (hasta 62 días) y un monto parecido (hasta `TOLERANCIA` de diferencia).
    Si una cuota encaja en más de una compra posible, esas compras se marcan como ambiguas.
    `excluir` son ids de Firefly que la app ya conoce. Con `solas`, cada gasto sin patrón es una compra
    de una cuota (no se agrupa con otros).
    """
    por_clave: dict[tuple, list[dict]] = {}
    grupos = []
    for q in candidatas(gastos, tarjetas, excluir, solas).values():
        if q["sola"]:
            grupos.append(_grupo([q], tarjetas[q["cuenta_id"]], False))
            continue
        por_clave.setdefault((q["cuenta_id"], q["base"].lower(), q["total"]), []).append(q)

    for (cuenta_id, _, _), cuotas in por_clave.items():
        cadenas: list[dict] = []
        for cuota in sorted(cuotas, key=lambda c: (c["n"], c["fecha"])):
            posibles = [c for c in cadenas if _encaja(c, cuota)]
            if len(posibles) > 1:
                for c in posibles:
                    c["ambiguo"] = True
            if posibles:  # si hay varias, la de monto más cercano
                min(posibles, key=lambda c: abs(cuota["monto"] - c["referencia"]))["cuotas"].append(cuota)
            else:
                cadenas.append({"cuotas": [cuota], "referencia": cuota["monto"], "ambiguo": False})
        grupos += [_grupo(c["cuotas"], tarjetas[cuenta_id], c["ambiguo"]) for c in cadenas]
    return sorted(grupos, key=lambda g: (g["cuenta_nombre"].lower(), g["descripcion"].lower(), g["cuotas"][0]["fecha"]))
