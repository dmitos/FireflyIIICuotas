from app.sincronizar import comparar

LOCAL = {"fecha": "2026-11-10", "monto": "33.33"}


def test_coincide_aunque_firefly_traiga_ceros_de_mas():
    assert comparar(LOCAL, {"fecha": "2026-11-10", "monto": "33.330000000000"})["estado"] is None


def test_borrada_si_no_existe():
    assert comparar(LOCAL, None)["estado"] == "borrada"


def test_modificada_por_fecha_o_monto():
    r = comparar(LOCAL, {"fecha": "2026-11-12", "monto": "33.33"})
    assert (r["estado"], r["ff_fecha"], r["ff_monto"]) == ("modificada", "2026-11-12", "33.33")
    r = comparar(LOCAL, {"fecha": "2026-11-10", "monto": "40.000000"})
    assert (r["estado"], r["ff_monto"]) == ("modificada", "40.00")


def test_monto_con_mas_decimales_que_la_cuota_no_se_redondea():
    r = comparar({"fecha": "2026-11-10", "monto": "100"}, {"fecha": "2026-11-10", "monto": "100.5"})
    assert (r["estado"], r["ff_monto"]) == ("modificada", "100.5")
