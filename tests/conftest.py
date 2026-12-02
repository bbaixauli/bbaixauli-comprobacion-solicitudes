import os

import pytest

from configuracion.models import TipoExpediente
from cuentas.models import ConfigLDAP, Usuario
from solicitudes.models import Envio, Fichero, Solicitud

CLAVE = "Ficticia-2026"
USUARIOS_DN = "CN=Users,DC=pruebas,DC=test"


@pytest.fixture
def crear_usuario(db):
    def crear(nombre, rol="", **otros):
        return Usuario.objects.create_user(nombre, password="clave-local-larga", rol=rol, **otros)

    return crear


@pytest.fixture
def tipo(db):
    return TipoExpediente.objects.create(codigo="001234", nombre="Ayuda", prompt_informe="Hola")


@pytest.fixture(autouse=True)
def datos(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "datos"
    return settings.MEDIA_ROOT


@pytest.fixture
def gestor(client, crear_usuario):
    usuario = crear_usuario("gestor", "gestor")
    client.force_login(usuario, "cuentas.backends.LocalBackend")
    return client


@pytest.fixture
def crear_fichero(tipo, crear_usuario):
    def crear(**otros):
        solicitud = Solicitud.objects.create(numero="2026-001234-000001")
        envio = Envio.objects.create(
            solicitud=solicitud,
            version=1,
            nombre_original="x.zip",
            sha256="a" * 64,
            usuario=crear_usuario("remitente", "gestor"),
            estado="extraido",
        )
        datos = {"ruta_original": "a.pdf", "archivo": "a", "sha256": "a" * 64} | otros
        return Fichero.objects.create(envio=envio, **datos)

    return crear


@pytest.fixture
def admin(client, crear_usuario):
    client.force_login(crear_usuario("emergencia", "admin"), "cuentas.backends.LocalBackend")
    return client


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
    requisitos = {"ad": "AD_PRUEBAS_CA", "navegador": "NAVEGADOR"}
    for item in items:
        for marca, variable in requisitos.items():
            if marca in item.keywords and not os.environ.get(variable):
                item.add_marker(pytest.mark.skip(reason=f"requiere {variable} (ver README)"))
