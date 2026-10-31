from decimal import Decimal

from app.pagos import montos_del_pago, sugerir_mes

UYU = {"moneda": "UYU", "decimales": 2}
USD = {"moneda": "USD", "decimales": 2}


def tr(monto, moneda="UYU", extranjero=None, moneda_ext=None):
    return {"monto": monto, "moneda": moneda, "monto_extranjero": extranjero, "moneda_extranjera": moneda_ext}


def test_monto_en_la_misma_moneda_limpia_los_ceros_de_firefly():
    assert montos_del_pago(tr("1500.000000000000"), UYU) == (Decimal("1500.00"), None)


def test_monto_en_dolares_sale_del_monto_extranjero():
    assert montos_del_pago(tr("2100.50", extranjero="50.000000", moneda_ext="USD"), USD) == (Decimal("50.00"), Decimal("2100.50"))


def test_sin_monto_en_la_moneda_de_la_tarjeta_no_se_puede_saber():
    assert montos_del_pago(tr("2100.50"), USD) is None
    assert montos_del_pago(tr("2100.50", extranjero="0", moneda_ext="USD"), USD) is None
    assert montos_del_pago(tr("2100.50", extranjero="9", moneda_ext="EUR"), USD) is None


def test_sugerir_mes_toma_el_vencimiento_mas_cercano():
    rs = [{"mes": "2026-10", "vencimiento": "2026-10-10"}, {"mes": "2026-11", "vencimiento": "2026-11-10"}]
    assert sugerir_mes("2026-11-08", rs) == "2026-11"
    assert sugerir_mes("2026-10-14", rs) == "2026-10"   # unos días después del vencimiento
    assert sugerir_mes("2026-10-26", rs) == "2026-11"   # más cerca del vencimiento siguiente
    quincenas = [{"mes": "2026-10", "vencimiento": "2026-10-10"}, {"mes": "2026-11", "vencimiento": "2026-10-20"}]
    assert sugerir_mes("2026-10-15", quincenas) == "2026-11"   # empate: el posterior
    assert sugerir_mes("2027-03-01", rs) is None        # demasiado lejos de cualquier resumen
    assert sugerir_mes("2026-11-08", []) is None


def _r(cuenta, mes, saldo, venc=None, nombre="BBVA", moneda="UYU"):
    return {"cuenta_id": cuenta, "cuenta_nombre": nombre, "moneda": moneda, "mes": mes, "saldo": saldo,
            "vencimiento": venc or f"{mes}-10"}


def test_arrastre_es_lo_que_quedo_sin_pagar_del_mes_anterior():
    from app.pagos import con_arrastre
    r = con_arrastre([_r("5", "2026-01", "100.00"), _r("5", "2026-02", "30.00"), _r("5", "2026-04", "10.00"),
                      _r("5", "2027-01", "5.00"), _r("5", "2026-12", "-20.00"), _r("6", "2026-02", "7.00")])
    por = {(x["cuenta_id"], x["mes"]): x["arrastre"] for x in r}
    assert por[("5", "2026-01")] is None            # no hay resumen anterior cargado
    assert por[("5", "2026-02")] == "100.00"
    assert por[("5", "2026-04")] is None            # falta marzo: no se sabe
    assert por[("5", "2027-01")] == "0"             # diciembre se pagó de más: no hay arrastre
    assert por[("6", "2026-02")] is None            # es de otra tarjeta


def test_deuda_es_el_saldo_del_ultimo_resumen_y_no_la_suma_de_todos():
    from app.pagos import deuda_por_tarjeta
    resumenes = [_r("5", "2026-01", "100.00"), _r("5", "2026-02", "130.00"), _r("6", "2026-01", "9.00", nombre="USD", moneda="USD")]
    cuotas = [{"cuenta_id": "5", "fecha": "2026-02-10", "monto": "50.00"}, {"cuenta_id": "5", "fecha": "2026-03-10", "monto": "40.00"},
              {"cuenta_id": "5", "fecha": "2026-04-10", "monto": "40.50"}, {"cuenta_id": "6", "fecha": "2026-03-10", "monto": "3.00"}]
    usd, bbva = deuda_por_tarjeta(resumenes, cuotas)  # ordenadas por moneda
    assert (bbva["nombre"], bbva["deuda"], bbva["ultimo_mes"], bbva["desde"], bbva["por_vencer"]) == ("BBVA", "130.00", "2026-02", "2026-01", "80.50")
    assert (usd["deuda"], usd["por_vencer"]) == ("9.00", "3.00")
