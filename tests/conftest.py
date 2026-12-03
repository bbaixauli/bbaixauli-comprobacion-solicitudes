import os

import pytest
from django.db import connection

from configuracion import llm
from configuracion.models import (
    CampoDocumento,
    ConfigLLM,
    DocumentoEsperado,
    TipoDocumento,
    TipoExpediente,
)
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
def cola_vacia(request):
    """Las tablas de la cola no se vacían entre las pruebas que confirman transacciones."""
    marca = request.node.get_closest_marker("django_db")
    confirma = (marca and marca.kwargs.get("transaction")) or (
        {"transactional_db", "live_server"} & set(request.fixturenames)
    )
    if confirma:
        request.getfixturevalue("transactional_db")
        with connection.cursor() as c:
            c.execute("DELETE FROM procrastinate_jobs")
            c.execute("DELETE FROM procrastinate_workers")
    yield
    if confirma:
        with connection.cursor() as c:
            c.execute("DELETE FROM procrastinate_jobs")
            c.execute("DELETE FROM procrastinate_workers")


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


@pytest.fixture
def servidor(monkeypatch):
    monkeypatch.setattr(llm, "ESPERAS", (0, 0))
    from .test_llm_conexion import Servidor

    s = Servidor()
    yield s
    s.http.shutdown()
    s.http.server_close()


@pytest.fixture
def config(servidor, db):
    c = ConfigLLM(pk=1, url=servidor.url, modelo="m", tiempo_maximo=2, concurrencia=1)
    c.clave = "sk-x"
    c.save()
    return c


@pytest.fixture
def dni(tipo):
    dni = TipoDocumento.objects.create(nombre="DNI", descripcion="Documento de identidad")
    for i, (clave, t) in enumerate((("nif", "nif"), ("caducidad", "fecha"))):
        CampoDocumento.objects.create(
            tipo_documento=dni, clave=clave, etiqueta=clave.title(), tipo=t, orden=i
        )
    DocumentoEsperado.objects.create(
        tipo_expediente=tipo, tipo_documento=dni, descripcion="De quien solicita"
    )
    return dni


def pytest_collection_modifyitems(config, items):
    requisitos = {"ad": "AD_PRUEBAS_CA", "navegador": "NAVEGADOR"}
    for item in items:
        for marca, variable in requisitos.items():
            if marca in item.keywords and not os.environ.get(variable):
                item.add_marker(pytest.mark.skip(reason=f"requiere {variable} (ver README)"))
