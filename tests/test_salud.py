from unittest.mock import patch

import pytest
from django.db import OperationalError


@pytest.mark.django_db
def test_salud_ok(client):
    r = client.get("/salud/")
    assert r.status_code == 200
    assert r.json() == {"estado": "ok"}


def test_salud_sin_base_de_datos_no_revela_detalles(client):
    with patch("config.salud.connection.cursor", side_effect=OperationalError("host interno")):
        r = client.get("/salud/")
    assert r.status_code == 503
    assert b"interno" not in r.content


def test_salud_solo_lectura(client):
    assert client.post("/salud/").status_code == 405
