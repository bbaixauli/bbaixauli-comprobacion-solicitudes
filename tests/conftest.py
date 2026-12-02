import os

import pytest

from cuentas.models import ConfigLDAP, Usuario

CLAVE = "Ficticia-2026"
USUARIOS_DN = "CN=Users,DC=pruebas,DC=test"


@pytest.fixture
def crear_usuario(db):
    def crear(nombre, rol="", **otros):
        return Usuario.objects.create_user(nombre, password="clave-local-larga", rol=rol, **otros)

    return crear


@pytest.fixture
def config_ldap(db):
    """Apunta al AD de pruebas si está disponible; si no, los valores son solo ilustrativos."""
    ca = os.environ.get("AD_PRUEBAS_CA")
    c = ConfigLDAP(
        pk=1,
        activo=True,
        servidor="127.0.0.1",
        puerto=int(os.environ.get("AD_PRUEBAS_LDAPS", "6360")),
        cifrado="ldaps",
        ca_pem=open(ca).read() if ca else "",  # noqa: SIM115
        base_dn="DC=pruebas,DC=test",
        usuario_enlace=f"CN=enlace,{USUARIOS_DN}",
        grupo_gestores=f"CN=solicitudes-gestores,{USUARIOS_DN}",
        grupo_admins=f"CN=solicitudes-admins,{USUARIOS_DN}",
    )
    c.clave = CLAVE
    c.save()
    return c


def pytest_collection_modifyitems(config, items):
    if os.environ.get("AD_PRUEBAS_CA"):
        return
    for item in items:
        if "ad" in item.keywords:
            item.add_marker(pytest.mark.skip(reason="requiere el AD de pruebas (ver README)"))
