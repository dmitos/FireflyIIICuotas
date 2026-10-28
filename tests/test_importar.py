import pytest

from app.importar import agrupar, armar, candidatas, parsear

TARJETAS = {"5": {"nombre": "BBVA", "moneda": "UYU", "decimales": 2},
            "6": {"nombre": "OCA", "moneda": "UYU", "decimales": 2}}


def gasto(id_, desc, fecha, monto, cuenta="5"):
    return {"id": str(id_), "descripcion": desc, "fecha": fecha, "monto": monto + "0000", "cuenta_id": cuenta}


def test_parsear_patron_de_la_app_y_variantes():
    assert parsear("TV - Cuota 2/6") == ("TV", 2, 6)
    assert parsear("TV - Cuota 6/6 (última)") == ("TV", 6, 6)
    assert parsear("Compras temu - cuota 1 / 3") == ("Compras temu", 1, 3)
    assert parsear("Supermercado") is None
    assert parsear("- Cuota 1/3") is None
    assert parsear("TV - Cuota 7/6") is None  # número mayor al total


def test_una_compra_completa_se_agrupa():
    gs = [gasto(i, f"TV - Cuota {i}/3", f"2026-{10 + i}-10", "33.33") for i in (1, 2)]
    gs.append(gasto(3, "TV - Cuota 3/3 (última)", "2027-01-10", "33.34"))  # la última absorbe el resto
    (g,) = agrupar(gs, TARJETAS)
    assert (g["descripcion"], g["n_cuotas"], g["parcial"], g["ambiguo"]) == ("TV", 3, False, False)
    assert [q["monto"] for q in g["cuotas"]] == ["33.33", "33.33", "33.34"]
    assert g["clave"] == "1|2|3"


def test_dos_compras_con_la_misma_descripcion_se_separan_por_monto():
    gs = [gasto(1, "Compras temu - Cuota 1/2", "2026-11-10", "100.00"),
          gasto(2, "Compras temu - Cuota 2/2", "2026-12-10", "100.00"),
          gasto(3, "Compras temu - Cuota 1/2", "2026-11-12", "250.00"),
          gasto(4, "Compras temu - Cuota 2/2", "2026-12-12", "250.00")]
    grupos = agrupar(gs, TARJETAS)
    assert sorted(g["clave"] for g in grupos) == ["1|2", "3|4"]
    assert not any(g["ambiguo"] for g in grupos)


def test_compras_identicas_se_marcan_ambiguas_pero_se_separan():
    gs = [gasto(1, "Temu - Cuota 1/2", "2026-11-10", "100.00"), gasto(2, "Temu - Cuota 1/2", "2026-11-10", "100.00"),
          gasto(3, "Temu - Cuota 2/2", "2026-12-10", "100.00"), gasto(4, "Temu - Cuota 2/2", "2026-12-10", "100.00")]
    grupos = agrupar(gs, TARJETAS)
    assert len(grupos) == 2 and all(g["ambiguo"] for g in grupos)
    assert all(len(g["cuotas"]) == 2 for g in grupos)


def test_compra_que_empezo_antes_entra_parcial():
    gs = [gasto(3, "TV - Cuota 3/6", "2027-02-10", "50.00"), gasto(4, "TV - Cuota 4/6", "2027-03-10", "50.00")]
    (g,) = agrupar(gs, TARJETAS)
    assert (g["parcial"], [q["n"] for q in g["cuotas"]]) == (True, [3, 4])


def test_fechas_muy_lejanas_o_en_desorden_no_se_unen():
    gs = [gasto(1, "TV - Cuota 1/3", "2026-11-10", "50.00"), gasto(2, "TV - Cuota 2/3", "2027-02-10", "50.00")]
    assert len(agrupar(gs, TARJETAS)) == 2
    gs = [gasto(1, "TV - Cuota 1/2", "2026-12-10", "50.00"), gasto(2, "TV - Cuota 2/2", "2026-11-10", "50.00")]
    assert len(agrupar(gs, TARJETAS)) == 2


def test_cuotas_cargadas_en_el_mismo_mes_con_dias_distintos_se_unen():
    gs = [gasto(1, "Pintura - Cuota 1/2", "2026-04-01", "225.00"), gasto(2, "Pintura - Cuota 2/2", "2026-04-26", "225.00")]
    (g,) = agrupar(gs, TARJETAS)
    assert g["clave"] == "1|2" and not g["parcial"]


def test_tarjetas_distintas_no_se_mezclan_y_ajenas_se_ignoran():
    gs = [gasto(1, "TV - Cuota 1/2", "2026-11-10", "50.00", "5"), gasto(2, "TV - Cuota 2/2", "2026-12-10", "50.00", "6"),
          gasto(3, "TV - Cuota 1/2", "2026-11-10", "50.00", "99")]
    assert sorted(g["cuenta_nombre"] for g in agrupar(gs, TARJETAS)) == ["BBVA", "OCA"]


def test_excluye_lo_que_la_app_ya_conoce_y_lo_que_no_tiene_patron():
    gs = [gasto(1, "TV - Cuota 1/2", "2026-11-10", "50.00"), gasto(2, "TV - Cuota 2/2", "2026-12-10", "50.00"),
          gasto(3, "Supermercado", "2026-11-11", "10.00")]
    (g,) = agrupar(gs, TARJETAS, excluir={"1"})
    assert [q["id"] for q in g["cuotas"]] == ["2"]


def test_tolera_una_diferencia_chica_de_monto_pero_no_grande():
    gs = [gasto(1, "TV - Cuota 1/3", "2026-11-10", "100.00"), gasto(2, "TV - Cuota 2/3", "2026-12-10", "100.00"),
          gasto(3, "TV - Cuota 3/3", "2027-01-10", "105.00")]  # ajustada a mano en +5
    assert [g["clave"] for g in agrupar(gs, TARJETAS)] == ["1|2|3"]
    gs[2] = gasto(3, "TV - Cuota 3/3", "2027-01-10", "105.01")
    assert sorted(g["clave"] for g in agrupar(gs, TARJETAS)) == ["1|2", "3"]


def test_con_varias_posibles_se_une_a_la_de_monto_mas_cercano():
    gs = [gasto(1, "Temu - Cuota 1/2", "2026-11-10", "100.00"), gasto(2, "Temu - Cuota 1/2", "2026-11-10", "103.00"),
          gasto(3, "Temu - Cuota 2/2", "2026-12-10", "103.00")]
    grupos = {g["clave"]: g for g in agrupar(gs, TARJETAS)}
    assert sorted(grupos) == ["1", "2|3"]
    assert all(g["ambiguo"] for g in grupos.values())


def test_armar_une_lo_que_el_usuario_elige_y_valida():
    gs = [gasto(1, "A - Cuota 1/2", "2026-11-10", "100.00"), gasto(2, "B - Cuota 2/2", "2026-12-10", "900.00"),
          gasto(3, "A - Cuota 1/2", "2026-11-10", "100.00", "6"), gasto(4, "C - Cuota 1/3", "2026-11-10", "5.00")]
    cands = candidatas(gs, TARJETAS)
    g = armar(["2", "1"], cands, TARJETAS)
    assert (g["clave"], g["descripcion"], g["parcial"]) == ("1|2", "A", False)
    for malo in (["1", "3"], ["1", "4"], ["1", "1"], ["1", "9"]):
        with pytest.raises(ValueError):
            armar(malo, cands, TARJETAS)


def test_gastos_sin_patron_solo_entran_como_compras_de_una_cuota_si_se_pide():
    gs = [gasto(1, "Café", "2026-11-11", "10.00"), gasto(2, "TV - Cuota 1/2", "2026-11-10", "50.00"),
          gasto(3, "Café", "2026-11-12", "10.00"), gasto(4, "Otra", "2026-11-12", "9.00", "99")]
    assert [g["descripcion"] for g in agrupar(gs, TARJETAS)] == ["TV"]
    todos = agrupar(gs, TARJETAS, solas=True)
    solas = [g for g in todos if g["sola"]]
    assert [(g["descripcion"], g["n_cuotas"], len(g["cuotas"]), g["parcial"]) for g in solas] == [("Café", 1, 1, False)] * 2
    assert [g["descripcion"] for g in todos if not g["sola"]] == ["TV"]


def test_cuota_1_de_1_es_una_compra_normal_y_no_una_sola():
    (g,) = agrupar([gasto(1, "Café - Cuota 1/1 (última)", "2026-11-11", "10.00")], TARJETAS, solas=True)
    assert not g["sola"] and g["descripcion"] == "Café"


def test_formato_libre_solo_cuando_se_incluyen_las_solas():
    assert parsear("bidet nancy regalo 1/3") is None
    assert parsear("bidet nancy regalo 1/3", libre=True) == ("bidet nancy regalo", 1, 3)
    assert parsear("bidet - 2/3", libre=True) == ("bidet", 2, 3)
    assert parsear("bidet cuota 3/3 (última)", libre=True) == ("bidet", 3, 3)
    assert parsear("TV - Cuota 12/12", libre=True) == ("TV", 12, 12)
    assert parsear("pago 12/2026", libre=True) is None  # una fecha no es una cuota


def test_cuotas_sin_la_palabra_cuota_se_agrupan_en_una_compra():
    gs = [gasto(1, "bidet nancy regalo 1/3", "2026-07-04", "1096.68"), gasto(2, "bidet nancy regalo 2/3", "2026-08-04", "1096.68"),
          gasto(3, "bidet nancy regalo 3/3", "2026-09-04", "1096.68"), gasto(4, "almuerzo", "2026-05-28", "130.00")]
    todos = agrupar(gs, TARJETAS, solas=True)
    assert [(g["descripcion"], g["sola"], len(g["cuotas"])) for g in todos] == [
        ("almuerzo", True, 1), ("bidet nancy regalo", False, 3)]


def test_ultima_se_reconoce_con_y_sin_tilde():
    assert parsear("Club - Cuota 12/12 (ultima)") == ("Club", 12, 12)
    assert parsear("Club cuota 12/12 (ultima)", libre=True) == ("Club", 12, 12)
    assert parsear("Club - Cuota 12/12 (Última)") == ("Club", 12, 12)


def test_cuotas_en_plural_no_queda_en_la_descripcion():
    assert parsear("compra de Gas cuotas 10/11", libre=True) == ("compra de Gas", 10, 11)
