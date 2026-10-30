from datetime import date
from decimal import Decimal

import pytest

from app.cuotas import calcular_fechas, cierre_del_resumen, primer_pago, calcular_montos, generar_cuotas, generar_descripcion, sumar_meses


def test_ejemplo_readme_compra_antes_del_cierre():
    assert calcular_fechas(date(2026, 10, 15), 26, 10, 3) == [
        date(2026, 11, 10), date(2026, 12, 10), date(2027, 1, 10)]


def test_ejemplo_readme_compra_despues_del_cierre():
    assert calcular_fechas(date(2026, 10, 30), 26, 10, 3) == [
        date(2026, 12, 10), date(2027, 1, 10), date(2027, 2, 10)]


def test_compra_el_dia_del_cierre_va_al_resumen_siguiente():
    assert calcular_fechas(date(2026, 10, 26), 26, 10, 1) == [date(2026, 12, 10)]
    assert calcular_fechas(date(2026, 10, 25), 26, 10, 1) == [date(2026, 11, 10)]


def test_cierre_31_en_mes_corto():
    # febrero 2026 tiene 28 días: cierre 31 -> 28; compra el 28 ya cae en el resumen siguiente
    assert calcular_fechas(date(2026, 2, 28), 31, 10, 1) == [date(2026, 4, 10)]
    assert calcular_fechas(date(2026, 2, 27), 31, 10, 1) == [date(2026, 3, 10)]


def test_dia_de_pago_31_se_ajusta_al_mes():
    # pago 31 > cierre 20: el resumen de enero se paga el 31/01 y después se ajusta al largo de cada mes
    assert calcular_fechas(date(2026, 1, 5), 20, 31, 3) == [
        date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31)]


def test_pago_posterior_al_cierre_se_paga_el_mismo_mes():
    # tarjeta con cierre 5 y pago 6: compra 7/10 va al resumen que cierra el 5/11 y se paga el 6/11
    assert calcular_fechas(date(2026, 10, 7), 5, 6, 2) == [date(2026, 11, 6), date(2026, 12, 6)]
    # compra antes del cierre: el resumen cierra el 5/10 y se paga el 6/10
    assert calcular_fechas(date(2026, 10, 4), 5, 6, 1) == [date(2026, 10, 6)]


def test_pago_igual_al_cierre_se_paga_el_mes_siguiente():
    assert calcular_fechas(date(2026, 10, 4), 10, 10, 1) == [date(2026, 11, 10)]


def test_cambio_de_anio():
    assert sumar_meses(date(2026, 12, 15), 1, 10) == date(2027, 1, 10)
    assert calcular_fechas(date(2026, 12, 30), 26, 5, 2) == [date(2027, 2, 5), date(2027, 3, 5)]


def test_montos_enteros_resto_a_la_ultima():
    montos = calcular_montos(Decimal("100"), 3, 0)
    assert montos == [Decimal("33"), Decimal("33"), Decimal("34")]


def test_montos_con_decimales():
    montos = calcular_montos(Decimal("100.00"), 3, 2)
    assert montos == [Decimal("33.33"), Decimal("33.33"), Decimal("33.34")]
    assert sum(montos) == Decimal("100.00")
    assert [str(m) for m in montos] == ["33.33", "33.33", "33.34"]


def test_montos_suma_siempre_igual_al_total():
    for total, n, dec in [("15000.50", 12, 2), ("0.07", 5, 2), ("999999", 7, 0), ("12.345", 4, 3)]:
        assert sum(calcular_montos(Decimal(total), n, dec)) == Decimal(total)


def test_montos_rechaza_mas_decimales_de_los_permitidos():
    with pytest.raises(ValueError):
        calcular_montos(Decimal("10.005"), 2, 2)


def test_descripcion():
    assert generar_descripcion("TV", 1, 3) == "TV - Cuota 1/3"
    assert generar_descripcion("TV", 3, 3) == "TV - Cuota 3/3 (última)"


def test_descripcion_pago_unico_sin_sufijo():
    assert generar_descripcion("TV", 1, 1) == "TV"


def test_generar_cuotas():
    filas = generar_cuotas("TV", Decimal("100.00"), 3, date(2026, 10, 15), 26, 10, 2)
    assert [f["n"] for f in filas] == [1, 2, 3]
    assert filas[0]["fecha"] == date(2026, 11, 10)
    assert filas[2]["descripcion"].endswith("(última)")


def test_cierre_del_resumen_y_primer_pago():
    assert cierre_del_resumen(date(2026, 10, 7), 5) == date(2026, 11, 5)
    assert cierre_del_resumen(date(2026, 10, 4), 5) == date(2026, 10, 5)
    assert primer_pago(date(2026, 11, 5), 6) == date(2026, 11, 6)
    assert primer_pago(date(2026, 10, 26), 10) == date(2026, 11, 10)


def test_cierre_a_mano_caso_cierre_corrido_un_dia():
    # cierre configurado el 2 pero ese mes cerró el 3: la compra del 3/10 entra en el resumen de octubre
    assert calcular_fechas(date(2026, 10, 3), 2, 10, 2) == [date(2026, 11, 10), date(2026, 12, 10)]
    assert calcular_fechas(date(2026, 10, 3), 2, 10, 2, cierre_resumen=date(2026, 10, 3)) == [
        date(2026, 10, 10), date(2026, 11, 10)]


def test_cierre_a_mano_caso_cierre_adelantado():
    # cierre configurado el 3 pero el anterior fue el 1/10: la compra del 2/10 entra en el resumen que cierra el 3/11
    assert calcular_fechas(date(2026, 10, 2), 3, 10, 1) == [date(2026, 10, 10)]
    assert calcular_fechas(date(2026, 10, 2), 3, 10, 1, cierre_resumen=date(2026, 11, 3)) == [date(2026, 11, 10)]


def test_cierre_a_mano_pago_mayor_se_paga_el_mismo_mes():
    assert calcular_fechas(date(2026, 10, 7), 5, 6, 2, cierre_resumen=date(2026, 11, 5)) == [
        date(2026, 11, 6), date(2026, 12, 6)]


def test_cierre_a_mano_fuera_de_rango():
    with pytest.raises(ValueError, match="cierre del resumen"):
        calcular_fechas(date(2026, 10, 7), 5, 6, 1, cierre_resumen=date(2026, 10, 6))
    with pytest.raises(ValueError, match="cierre del resumen"):
        calcular_fechas(date(2026, 10, 7), 5, 6, 1, cierre_resumen=date(2027, 10, 5))


def _c(desc="Notebook Samsung", total="36000", fecha="2026-10-04", cuenta="5"):
    return {"cuenta_id": cuenta, "descripcion": desc, "total": total, "fecha_compra": fecha}


def test_compra_parecida_ignora_mayusculas_acentos_y_contenida():
    from app.cuotas import es_compra_parecida
    assert es_compra_parecida(_c("notebook samsung"), _c())
    assert es_compra_parecida(_c("Notebook"), _c())
    assert es_compra_parecida(_c("Camión", fecha="2026-10-05"), _c("camion"))


def test_compra_parecida_exige_tarjeta_monto_y_fecha_cercanos():
    from app.cuotas import es_compra_parecida
    assert not es_compra_parecida(_c(cuenta="7"), _c())
    assert not es_compra_parecida(_c(total="45000"), _c())
    assert es_compra_parecida(_c(total="36100"), _c())  # dentro de la tolerancia
    assert not es_compra_parecida(_c(fecha="2026-10-20"), _c())
    assert not es_compra_parecida(_c("TV"), _c("Notebook Samsung"))
    assert not es_compra_parecida(_c("a"), _c("Banana"))  # una letra suelta no cuenta como contenida
