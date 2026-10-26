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
