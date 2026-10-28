"""Agrupa en compras las cuotas cargadas a mano en Firefly III (sin dependencias de web ni API)."""

import re
from datetime import date
from decimal import Decimal

from . import config

# «TV - Cuota 2/6» y «TV - Cuota 6/6 (última)», el formato que genera esta app
PATRON = re.compile(r"^(?P<base>.+?)\s*-\s*Cuota\s+(?P<n>\d+)\s*/\s*(?P<total>\d+)(?:\s*\(última\))?\s*$", re.IGNORECASE)


def parsear(descripcion: str) -> tuple[str, int, int] | None:
    """(descripción base, número, total) si la descripción tiene el patrón «Cuota n/total»."""
    m = PATRON.match((descripcion or "").strip())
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


def candidatas(gastos: list[dict], tarjetas: dict[str, dict], excluir: set[str] = frozenset()) -> dict[str, dict]:
    """Los gastos con patrón «Cuota n/total» de tus tarjetas que la app no conoce, por id de Firefly."""
    resultado = {}
    for g in gastos:
        t = tarjetas.get(g["cuenta_id"])
        parsed = parsear(g["descripcion"])
        if not t or not parsed or g["id"] in excluir:
            continue
        base, n, total = parsed
        resultado[g["id"]] = {
            "id": g["id"], "n": n, "total": total, "cuenta_id": g["cuenta_id"], "fecha": g["fecha"],
            "monto": _monto(g["monto"], t["decimales"]), "descripcion": g["descripcion"].strip(), "base": base}
    return resultado


def _grupo(qs: list[dict], tarjeta: dict, ambiguo: bool) -> dict:
    return {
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


def agrupar(gastos: list[dict], tarjetas: dict[str, dict], excluir: set[str] = frozenset()) -> list[dict]:
    """
    Arma compras con los gastos que tienen el patrón «Cuota n/total». Cada gasto trae
    id, fecha (ISO), monto, descripcion y cuenta_id; `tarjetas` va por id (nombre, moneda, decimales).
    Dentro de una misma tarjeta, descripción base y total, una compra tiene una cuota de cada número,
    una fecha posterior a la anterior (hasta 62 días) y un monto parecido (hasta `TOLERANCIA` de diferencia).
    Si una cuota encaja en más de una compra posible, esas compras se marcan como ambiguas.
    `excluir` son ids de Firefly que la app ya conoce.
    """
    por_clave: dict[tuple, list[dict]] = {}
    for q in candidatas(gastos, tarjetas, excluir).values():
        por_clave.setdefault((q["cuenta_id"], q["base"].lower(), q["total"]), []).append(q)

    grupos = []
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
