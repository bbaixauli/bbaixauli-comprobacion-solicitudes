import os
import subprocess
import sys
from datetime import timedelta

import pytest
from django.utils import timezone

from auditoria.models import Evento
from cuentas import intentos
from cuentas.models import IntentoAcceso

pytestmark = pytest.mark.django_db
CLAVE = "clave-local-larga"
BLOQUEO = "Demasiados intentos"


def entrar(client, usuario="ana", clave=CLAVE, ip="10.0.0.1"):
    return client.post("/entrar/", {"username": usuario, "password": clave}, REMOTE_ADDR=ip)


def fallar(client, veces, usuario="ana", ip="10.0.0.1"):
    for _ in range(veces):
        assert BLOQUEO not in entrar(client, usuario, "mal", ip).content.decode()


# --- Límite de intentos


def test_bloquea_tras_varios_fallos(client, crear_usuario):
    crear_usuario("ana", "gestor")
    fallar(client, intentos.POR_USUARIO_E_IP)
    r = entrar(client)  # aunque ahora acierte
    assert r.status_code == 200 and BLOQUEO in r.content.decode()
    assert Evento.objects.first().accion == "acceso bloqueado"


def test_no_se_consulta_el_directorio_si_esta_bloqueado(client, config_ldap, monkeypatch):
    from cuentas.directorio import Directorio

    llamadas = []
    monkeypatch.setattr(Directorio, "autenticar", lambda self, u, c: llamadas.append(u))
    for _ in range(intentos.POR_USUARIO_E_IP + 3):
        entrar(client, clave="mal")
    assert len(llamadas) == intentos.POR_USUARIO_E_IP


@pytest.mark.parametrize("variante", ["ANA", " ana ", "ana@pruebas.test"])
def test_las_variantes_del_nombre_cuentan_juntas(client, crear_usuario, variante):
    crear_usuario("ana", "gestor")
    fallar(client, intentos.POR_USUARIO_E_IP)
    assert BLOQUEO in entrar(client, variante).content.decode()


def test_otro_usuario_y_otra_ip_no_se_ven_afectados(client, crear_usuario):
    crear_usuario("ana", "gestor")
    crear_usuario("eva", "gestor")
    fallar(client, intentos.POR_USUARIO_E_IP)
    assert entrar(client, ip="10.0.0.2").status_code == 302
    client.logout()
    assert entrar(client, "eva").status_code == 302


def test_acertar_olvida_los_fallos(client, crear_usuario):
    crear_usuario("ana", "gestor")
    for _ in range(3):
        fallar(client, intentos.POR_USUARIO_E_IP - 1)
        assert entrar(client).status_code == 302
        client.logout()


def test_muchas_ip_contra_un_usuario(client, crear_usuario):
    crear_usuario("ana", "gestor")
    for n in range(intentos.POR_USUARIO):
        fallar(client, 1, ip=f"10.0.1.{n}")
    assert BLOQUEO in entrar(client, ip="10.0.2.1").content.decode()


def test_una_ip_contra_muchos_usuarios(client, crear_usuario):
    crear_usuario("ana", "gestor")
    for n in range(intentos.POR_IP):
        fallar(client, 1, usuario=f"u{n}")
    assert BLOQUEO in entrar(client).content.decode()


def test_se_desbloquea_con_el_tiempo(client, crear_usuario):
    crear_usuario("ana", "gestor")
    fallar(client, intentos.POR_USUARIO_E_IP)
    antes = IntentoAcceso.objects.count()
    for _ in range(10):  # insistir no alarga el bloqueo
        entrar(client)
    assert IntentoAcceso.objects.count() == antes
    IntentoAcceso.objects.update(fecha=timezone.now() - intentos.VENTANA - timedelta(seconds=1))
    assert entrar(client).status_code == 302


def test_lo_antiguo_se_borra(client):
    entrar(client)
    IntentoAcceso.objects.update(fecha=timezone.now() - timedelta(days=1))
    entrar(client)
    assert IntentoAcceso.objects.count() == 3


def test_no_se_guarda_lo_escrito(client):
    entrar(client, "mi-contraseña")
    assert "mi-contra" not in str(list(IntentoAcceso.objects.values()))


def test_formulario_incompleto_no_cuenta(client):
    client.post("/entrar/", {"username": "ana"})
    assert not IntentoAcceso.objects.exists()


# --- Cabeceras


def test_cabeceras(client):
    r = client.get("/entrar/")
    csp = r["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "unsafe" not in csp and "frame-ancestors 'none'" in csp
    assert r["X-Frame-Options"] == "DENY" and r["X-Content-Type-Options"] == "nosniff"
    assert r["Referrer-Policy"] == "same-origin" and "camera=()" in r["Permissions-Policy"]


def test_las_paginas_con_sesion_no_se_guardan_en_cache(gestor, client):
    assert gestor.get("/")["Cache-Control"] == "private, no-store"


def test_las_plantillas_no_llevan_codigo_en_linea(settings):
    """La CSP lo bloquearía sin que lo note el servidor."""
    import re

    for p in (settings.BASE_DIR / "plantillas").rglob("*.html"):
        html = p.read_text()
        assert not re.search(r"<style|\sstyle=|\son\w+=|javascript:", html), p
        assert all("src=" in s for s in re.findall(r"<script[^>]*>", html)), p


# --- Configuración de producción

PRODUCCION = {
    "DEBUG": "0", "SECRET_KEY": "abcdefghij" * 6, "ALLOWED_HOSTS": "solicitudes.test",
    "CLAVE_MAESTRA": "c29sby1kZXNhcnJvbGxvLXNvbG8tZGVzYXJyb2xsby4=", "PROXY_HTTPS": "1",
    "NUM_PROXIES": "1",
}  # fmt: skip


def en_produccion(codigo, **cambios):
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-c", codigo],
        env={**os.environ, **PRODUCCION, **cambios, "DJANGO_SETTINGS_MODULE": "config.settings"},
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_check_deploy():
    r = subprocess.run(  # noqa: S603
        [sys.executable, "manage.py", "check", "--deploy", "--fail-level", "WARNING"],
        env={**os.environ, **PRODUCCION},
        capture_output=True,
        text=True,
    )
    # HSTS para subdominios y precarga afectan a todo el dominio: los decide quien lo gestiona.
    avisos = {
        linea.split(")")[0].split("(")[1]
        for linea in r.stderr.splitlines()
        if "(security." in linea
    }
    assert avisos <= {"security.W005", "security.W021"}, r.stderr


PETICION = """
import django; django.setup()
from django.test import Client
c = Client()
def ver(ruta, **cab):
    r = c.get(ruta, HTTP_HOST="solicitudes.test", **cab)
    return r.status_code, r.get("Location", ""), r.get("Strict-Transport-Security", "")
print([ver("/entrar/"), ver("/entrar/", HTTP_X_FORWARDED_PROTO="https")])
"""


def test_https_obligatorio():
    sin, con = eval(en_produccion(PETICION).splitlines()[-1])  # noqa: S307
    assert sin[:2] == (301, "https://solicitudes.test/entrar/")
    assert con == (200, "", "max-age=31536000")


def test_sin_proxy_declarado_no_se_cree_la_cabecera():
    _, con = eval(en_produccion(PETICION, PROXY_HTTPS="0").splitlines()[-1])  # noqa: S307
    assert con[0] == 301


def test_hsts_configurable():
    _, con = eval(en_produccion(PETICION, HSTS_SEGUNDOS="0").splitlines()[-1])  # noqa: S307
    assert con == (200, "", "")


def test_cookies_seguras():
    codigo = (
        "import django; django.setup(); from django.conf import settings as s\n"
        "print(s.SESSION_COOKIE_SECURE, s.CSRF_COOKIE_SECURE, s.SESSION_COOKIE_HTTPONLY)"
    )
    assert en_produccion(codigo).split()[-3:] == ["True"] * 3


def test_generar_env(tmp_path, settings):
    script = settings.BASE_DIR / "desplegar" / "generar_env.sh"
    destino = tmp_path / ".env"
    subprocess.run([script, destino], check=True, capture_output=True)  # noqa: S603
    valores = dict(x.split("=", 1) for x in destino.read_text().splitlines())
    assert destino.stat().st_mode & 0o077 == 0
    assert len(valores["SECRET_KEY"]) >= 50
    en_produccion("import config.settings", **valores)
    antes = destino.read_text()
    r = subprocess.run([script, destino], capture_output=True)  # noqa: S603
    assert r.returncode == 1 and destino.read_text() == antes
