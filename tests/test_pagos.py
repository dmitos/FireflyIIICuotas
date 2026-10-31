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
