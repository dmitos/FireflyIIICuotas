import httpx
import pytest

from app.firefly import Firefly, FireflyError


def cliente(status):
    ff = Firefly("http://ff:8080", "tok")
    visto = []

    def handler(req: httpx.Request):
        visto.append((req.method, req.url.path))
        return httpx.Response(status)

    ff._http = httpx.Client(base_url="http://ff:8080/api/v1", transport=httpx.MockTransport(handler))
    return ff, visto


@pytest.mark.parametrize("status", [200, 204, 404])
def test_borrar_ok_y_404_cuenta_como_borrada(status):
    ff, visto = cliente(status)
    ff.borrar_transaccion("42")
    assert visto == [("DELETE", "/api/v1/transactions/42")]


@pytest.mark.parametrize("status", [401, 403, 500])
def test_borrar_con_error_levanta_firefly_error(status):
    ff, _ = cliente(status)
    with pytest.raises(FireflyError):
        ff.borrar_transaccion("42")


def cliente_json(status, cuerpo):
    ff = Firefly("http://ff:8080", "tok")
    ff._http = httpx.Client(base_url="http://ff:8080/api/v1",
                            transport=httpx.MockTransport(lambda req: httpx.Response(status, json=cuerpo)))
    return ff


def test_obtener_transaccion_lee_fecha_y_monto():
    ff = cliente_json(200, {"data": {"id": "7", "attributes": {"transactions": [
        {"date": "2026-11-10T00:00:00-03:00", "amount": "33.330000000000"}]}}})
    assert ff.obtener_transaccion("7") == {"fecha": "2026-11-10", "monto": "33.330000000000"}


def test_obtener_transaccion_404_es_none_y_otros_errores_levantan():
    assert cliente_json(404, {"message": "no"}).obtener_transaccion("7") is None
    for status in (401, 500):
        with pytest.raises(FireflyError):
            cliente_json(status, {}).obtener_transaccion("7")


def test_obtener_transaccion_con_formato_inesperado_levanta():
    with pytest.raises(FireflyError):
        cliente_json(200, {"data": {"attributes": {}}}).obtener_transaccion("7")


def test_listar_gastos_lee_cuotas_y_omite_transacciones_divididas():
    cuerpo = {"data": [
        {"id": "9", "attributes": {"transactions": [
            {"date": "2026-11-10T00:00:00-03:00", "amount": "50.000000", "description": "Temu - Cuota 1/2", "source_id": "5"}]}},
        {"id": "10", "attributes": {"transactions": [
            {"date": "2026-11-11T00:00:00-03:00", "amount": "1", "description": "a", "source_id": "5"},
            {"date": "2026-11-11T00:00:00-03:00", "amount": "2", "description": "b", "source_id": "5"}]}},
    ], "meta": {"pagination": {"total_pages": 1}}}
    gastos = cliente_json(200, cuerpo).listar_gastos("2026-11-01", "2036-11-01")
    assert gastos == [{"id": "9", "fecha": "2026-11-10", "monto": "50.000000",
                       "descripcion": "Temu - Cuota 1/2", "cuenta_id": "5"}]


def test_lookups_separa_tarjetas_de_cuentas_de_origen():
    def cuenta(id_, nombre, rol, moneda="UYU", activa=True):
        return {"id": id_, "attributes": {"name": nombre, "account_role": rol, "currency_code": moneda,
                                          "currency_decimal_places": 2, "active": activa}}

    def handler(req: httpx.Request):
        if req.url.path.endswith("/accounts") and req.url.params["type"] == "asset":
            datos = [cuenta("1", "OCA", "ccAsset"), cuenta("2", "BROU", "defaultAsset"),
                     cuenta("3", "Vieja", "defaultAsset", activa=False), cuenta("4", "OCA USD", "ccAsset", "USD")]
        else:
            datos = []
        return httpx.Response(200, json={"data": datos, "meta": {"pagination": {"total_pages": 1}}})

    ff = Firefly("http://ff:8080", "tok")
    ff._http = httpx.Client(base_url="http://ff:8080/api/v1", transport=httpx.MockTransport(handler))
    r = ff.lookups()
    assert [(t["nombre"], t["moneda"]) for t in r["tarjetas"]] == [("OCA", "UYU"), ("OCA USD", "USD")]
    assert [o["nombre"] for o in r["origenes"]] == ["BROU"]  # la cuenta inactiva no se ofrece
