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
