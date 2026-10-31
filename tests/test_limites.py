from app.limites import limite_vigente


def test_limite_vigente_es_el_mas_reciente_que_ya_rige():
    hist = [{"desde": "2026-01-01", "monto": "100"}, {"desde": "2026-06-01", "monto": "150"}, {"desde": "2026-12-01", "monto": "200"}]
    assert limite_vigente(hist, "2026-07-15")["monto"] == "150"
    assert limite_vigente(hist, "2026-06-01")["monto"] == "150"   # el mismo día ya rige
    assert limite_vigente(hist, "2026-12-31")["monto"] == "200"
    assert limite_vigente(hist, "2025-12-31") is None             # todavía no había límite cargado
    assert limite_vigente([], "2026-01-01") is None


from decimal import Decimal  # noqa: E402

from app.limites import consumo, tipo_cambio_implicito  # noqa: E402


def _q(cuenta, batch, n, fecha, monto):
    return {"cuenta_id": cuenta, "batch_id": batch, "n": n, "fecha": fecha, "monto": monto}


# límite 5.000: una compra en 2 cuotas de 1.000 (ejemplo del banco)
DOS_CUOTAS = [_q("1", "a", 1, "2026-11-10", "1000"), _q("1", "a", 2, "2026-12-10", "1000")]
CUENTA = {"cuenta_id": "1", "moneda": "UYU", "deuda": "0", "ultimo_mes": "2026-10"}


def test_modo_total_consume_todas_las_cuotas_y_modo_cuota_solo_una():
    assert consumo([CUENTA], DOS_CUOTAS, "total", None, "2026-10-30")["total"] == Decimal("2000.00")   # queda 3.000
    assert consumo([CUENTA], DOS_CUOTAS, "cuota", None, "2026-10-30")["total"] == Decimal("1000.00")   # queda 4.000


def test_modo_cuota_cuenta_una_cuota_por_compra_y_la_deuda_siempre_consume():
    cuotas = DOS_CUOTAS + [_q("1", "b", 1, "2026-11-10", "300"), _q("1", "b", 2, "2026-12-10", "300"), _q("1", "c", 1, "2026-11-10", "50")]
    r = consumo([CUENTA | {"deuda": "700"}], cuotas, "cuota", None, "2026-10-30")
    assert (r["deuda"], r["cuotas"], r["total"]) == (Decimal("700.00"), Decimal("1350.00"), Decimal("2050.00"))


def test_las_cuotas_ya_incluidas_en_el_ultimo_resumen_no_se_cuentan_dos_veces():
    cuotas = [_q("1", "a", 3, "2026-10-10", "1000")] + DOS_CUOTAS   # la de octubre ya está en el resumen de octubre
    assert consumo([CUENTA], cuotas, "total", None, "2026-10-30")["cuotas"] == Decimal("2000.00")


def test_sin_resumen_cuentan_las_cuotas_posteriores_a_hoy():
    cuenta = CUENTA | {"ultimo_mes": None}
    cuotas = [_q("1", "a", 1, "2026-10-10", "999")] + DOS_CUOTAS
    assert consumo([cuenta], cuotas, "total", None, "2026-10-30")["cuotas"] == Decimal("2000.00")


def test_dolares_se_convierten_con_el_tipo_de_cambio_y_sin_cambio_se_avisa():
    usd = {"cuenta_id": "2", "moneda": "USD", "deuda": "10", "ultimo_mes": "2026-10"}
    cuotas = [_q("2", "x", 1, "2026-11-10", "100"), _q("2", "x", 2, "2026-12-10", "100")]
    r = consumo([CUENTA, usd], DOS_CUOTAS + cuotas, "cuota", Decimal("40.2"), "2026-10-30")
    assert (r["deuda"], r["cuotas"], r["falta_tipo_cambio"]) == (Decimal("402.00"), Decimal("5020.00"), False)
    sin = consumo([CUENTA, usd], DOS_CUOTAS + cuotas, "cuota", None, "2026-10-30")
    assert (sin["total"], sin["falta_tipo_cambio"]) == (Decimal("1000.00"), True)   # los dólares no se suman: falta el cambio


def test_tipo_cambio_implicito_es_el_del_ultimo_pago_en_otra_moneda():
    pagos = [{"fecha": "2026-02-06", "monto": "21.24", "monto_origen": "858.00"},
             {"fecha": "2026-10-07", "monto": "13.18", "monto_origen": "538.40"},
             {"fecha": "2026-11-01", "monto": "500.00", "monto_origen": None}]
    assert tipo_cambio_implicito(pagos) == Decimal("40.85")
    assert tipo_cambio_implicito([pagos[2]]) is None
