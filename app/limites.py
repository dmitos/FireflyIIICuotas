"""Límite de una tarjeta física y cómo lo consumen las compras en cuotas (sin dependencias de web ni API)."""

MODOS = ("total", "cuota")


def limite_vigente(limites: list[dict], fecha: str) -> dict | None:
    """El límite que regía en `fecha` (AAAA-MM-DD): el de «desde» más reciente que no sea posterior. None si no hay."""
    rigen = [lim for lim in limites if lim["desde"] <= fecha]
    return max(rigen, key=lambda lim: lim["desde"]) if rigen else None


from decimal import Decimal  # noqa: E402

BASE = "UYU"  # el límite se informa en pesos; el resto de las monedas se convierte con el tipo de cambio


def tipo_cambio_implicito(pagos: list[dict]) -> Decimal | None:
    """
    El cambio del último pago hecho en otra moneda (lo debitado de la cuenta de origen ÷ lo que entró a la tarjeta).
    Cada pago trae fecha, monto y monto_origen (None si fue en la misma moneda).
    """
    con_cambio = [p for p in pagos if p.get("monto_origen") and Decimal(p["monto"]) > 0]
    if not con_cambio:
        return None
    ultimo = max(con_cambio, key=lambda p: p["fecha"])
    return (Decimal(ultimo["monto_origen"]) / Decimal(ultimo["monto"])).quantize(Decimal("0.01"))


def consumo(cuentas: list[dict], cuotas: list[dict], modo: str, tipo_cambio: Decimal | None, hoy: str) -> dict:
    """
    Cuánto límite consume una tarjeta física, en pesos: lo que se debe hoy más las cuotas futuras.
    - modo «total»: todas las cuotas que faltan de cada compra.
    - modo «cuota»: solo la próxima cuota de cada compra.
    Las cuotas futuras son las posteriores al último resumen cargado de la cuenta (las anteriores ya están en la deuda);
    sin resumen, las que vencen después de `hoy`. Cada cuenta trae cuenta_id, moneda, deuda y ultimo_mes (o None);
    cada cuota, cuenta_id, batch_id, n, fecha y monto. Lo que no está en pesos se convierte con `tipo_cambio`.
    """
    por_moneda: dict[str, dict[str, Decimal]] = {}
    for c in cuentas:
        corte = c["ultimo_mes"]
        propias = [q for q in cuotas if q["cuenta_id"] == c["cuenta_id"]
                   and (q["fecha"][:7] > corte if corte else q["fecha"] > hoy)]
        if modo == "total":
            futuras = sum((Decimal(q["monto"]) for q in propias), Decimal(0))
        else:
            primeras: dict[str, Decimal] = {}
            for q in sorted(propias, key=lambda q: (q["fecha"], q["n"])):
                primeras.setdefault(q["batch_id"], Decimal(q["monto"]))
            futuras = sum(primeras.values(), Decimal(0))
        m = por_moneda.setdefault(c["moneda"], {"deuda": Decimal(0), "cuotas": Decimal(0)})
        m["deuda"] += Decimal(c["deuda"])
        m["cuotas"] += futuras

    deuda = cuotas_pesos = Decimal(0)
    falta_tipo_cambio = False
    for moneda, m in por_moneda.items():
        if moneda == BASE:
            factor = Decimal(1)
        elif tipo_cambio:
            factor = tipo_cambio
        else:
            falta_tipo_cambio = falta_tipo_cambio or bool(m["deuda"] or m["cuotas"])
            continue
        deuda += m["deuda"] * factor
        cuotas_pesos += m["cuotas"] * factor
    redondeo = Decimal("0.01")
    return {"deuda": deuda.quantize(redondeo), "cuotas": cuotas_pesos.quantize(redondeo),
            "total": (deuda + cuotas_pesos).quantize(redondeo), "falta_tipo_cambio": falta_tipo_cambio}
