from datetime import date

from app.proyeccion import proyectar, rango_meses


def fila(fecha, monto, cuenta="5", nombre="BBVA", moneda="UYU"):
    return {"fecha": fecha, "monto": monto, "cuenta_id": cuenta, "cuenta_nombre": nombre, "moneda": moneda}


def test_rango_meses_cruza_el_anio():
    assert rango_meses(date(2026, 11, 20), 4) == ["2026-11", "2026-12", "2027-01", "2027-02"]


def test_suma_por_mes_y_tarjeta():
    filas = [
        fila("2026-11-10", "33.33"), fila("2026-11-25", "10.00"),
        fila("2026-12-10", "33.34"),
        fila("2026-11-10", "50.00", cuenta="7", nombre="Itaú"),
    ]
    p = proyectar(filas, date(2026, 11, 1), 3)
    assert p["meses"] == ["2026-11", "2026-12", "2027-01"]
    assert p["montos"]["2026-11"] == {"5": "43.33", "7": "50.00"}
    assert p["montos"]["2026-12"] == {"5": "33.34"}
    assert p["montos"]["2027-01"] == {}
    assert p["totales"]["2026-11"] == {"UYU": "93.33"}
    assert [t["nombre"] for t in p["tarjetas"]] == ["BBVA", "Itaú"]


def test_no_mezcla_monedas():
    filas = [fila("2026-11-10", "100.00"), fila("2026-11-12", "20.50", cuenta="9", nombre="Visa USD", moneda="USD")]
    p = proyectar(filas, date(2026, 11, 1), 2)
    assert p["monedas"] == ["USD", "UYU"]
    assert p["totales"]["2026-11"] == {"UYU": "100.00", "USD": "20.50"}


def test_mes_actual_solo_cuenta_lo_pendiente():
    filas = [fila("2026-11-05", "10.00"), fila("2026-11-20", "20.00")]
    p = proyectar(filas, date(2026, 11, 10), 2)
    assert p["totales"]["2026-11"] == {"UYU": "20.00"}


def test_ignora_lo_fuera_de_la_ventana():
    filas = [fila("2026-10-30", "1.00"), fila("2027-03-01", "2.00")]
    p = proyectar(filas, date(2026, 11, 1), 3)
    assert p["tarjetas"] == []
    assert all(v == {} for v in p["totales"].values())


def _f(fecha, monto, tarjeta="1", desc="TV", n=1, total=3, moneda="UYU"):
    return {"fecha": fecha, "monto": monto, "cuenta_id": tarjeta, "cuenta_nombre": f"T{tarjeta}", "moneda": moneda,
            "descripcion": desc, "n": n, "n_cuotas": total}


def test_proximos_pagos_toma_el_primer_dia_de_cada_tarjeta_y_la_ventana():
    from app.proyeccion import proximos_pagos
    filas = [_f("2026-11-06", "100.00"), _f("2026-11-06", "50.00", desc="Cel"), _f("2026-12-06", "100.00", n=2),
             _f("2026-11-20", "30.00", tarjeta="2", moneda="USD"), _f("2026-10-01", "999.00")]
    r = proximos_pagos(filas, date(2026, 11, 1), 7)
    assert [(t["id"], t["fecha"], t["total"], len(t["cuotas"])) for t in r["tarjetas"]] == [
        ("1", "2026-11-06", "150.00", 2), ("2", "2026-11-20", "30.00", 1)]
    assert r["ventana"] == {"UYU": {"total": "150.00", "cantidad": 2}}  # la de USD cae fuera de los 7 días
    assert proximos_pagos(filas, date(2026, 11, 1), 30)["ventana"]["USD"] == {"total": "30.00", "cantidad": 1}


def test_proximos_pagos_sin_cuotas():
    from app.proyeccion import proximos_pagos
    r = proximos_pagos([_f("2026-01-01", "10.00")], date(2026, 11, 1), 7)
    assert r["tarjetas"] == [] and r["ventana"] == {}


def _l(fecha, monto, batch, desc="TV", moneda="UYU"):
    return {"fecha": fecha, "monto": monto, "batch_id": batch, "descripcion": desc, "cuenta_nombre": "BBVA", "moneda": moneda}


def test_liberacion_fin_de_cada_compra_y_dinero_que_se_libera():
    from app.proyeccion import liberacion
    filas = [_l("2026-11-10", "100.00", "a"), _l("2026-12-10", "100.00", "a"),
             _l("2026-11-10", "50.00", "b", desc="Cel"), _l("2027-01-10", "50.00", "b", desc="Cel"),
             _l("2026-10-10", "999.00", "c"),  # ya vencida: no cuenta
             _l("2026-11-12", "20.00", "d", desc="Visa", moneda="USD")]
    r = liberacion(filas, date(2026, 11, 1))
    usd, uyu = r["monedas"]
    assert (uyu["moneda"], uyu["libre"]) == ("UYU", "2027-01")
    assert [(m["mes"], m["libera"]) for m in uyu["meses"]] == [("2026-12", "100.00"), ("2027-01", "50.00")]
    assert [(c["descripcion"], c["fin"], c["restantes"]) for c in uyu["compras"]] == [("TV", "2026-12", 2), ("Cel", "2027-01", 2)]
    assert (usd["moneda"], usd["libre"], usd["bajo_tope"]) == ("USD", "2026-11", None)


def test_liberacion_marca_el_mes_en_que_se_baja_del_tope():
    from app.proyeccion import liberacion
    filas = [_l("2026-11-10", "100.00", "a"), _l("2026-12-10", "100.00", "a"),
             _l("2026-11-10", "80.00", "b", desc="Cel"), _l("2026-12-10", "80.00", "b", desc="Cel"),
             _l("2027-01-10", "80.00", "b", desc="Cel")]
    assert liberacion(filas, date(2026, 11, 1), {"UYU": "100"})["monedas"][0]["bajo_tope"] == "2027-01"
    assert liberacion(filas, date(2026, 11, 1), {"UYU": "500"})["monedas"][0]["bajo_tope"] is None  # ya está por debajo
    assert liberacion([], date(2026, 11, 1))["monedas"] == []
