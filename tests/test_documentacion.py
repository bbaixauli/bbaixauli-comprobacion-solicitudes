"""Que la documentación no se quede atrás."""

import re

import pytest
from django.conf import settings
from django.core.management import get_commands

DOCUMENTOS = [settings.BASE_DIR / "README.md", *sorted((settings.BASE_DIR / "docs").glob("*.md"))]


def ancla(titulo):
    return re.sub(r"[^\w\- ]", "", titulo.strip().lower()).replace(" ", "-")


@pytest.mark.parametrize("documento", DOCUMENTOS, ids=lambda p: p.name)
def test_los_enlaces_existen(documento):
    for destino in re.findall(r"\]\(([^)]+)\)", documento.read_text()):
        if destino.startswith("http"):
            continue
        ruta, _, seccion = destino.partition("#")
        fichero = (documento.parent / ruta).resolve() if ruta else documento
        assert fichero.exists(), destino
        if seccion:
            titulos = re.findall(r"^#+ (.+)$", fichero.read_text(), re.M)
            assert seccion in map(ancla, titulos), destino


def test_las_variables_de_entorno_estan_documentadas():
    texto = (settings.BASE_DIR / "docs/instalacion.md").read_text()
    ejemplo = (settings.BASE_DIR / ".env.example").read_text()
    for variable in re.findall(r"^([A-Z_]+)=", ejemplo, re.M):
        assert f"`{variable}`" in texto, variable


def test_las_ordenes_propias_estan_documentadas():
    texto = (settings.BASE_DIR / "docs/operacion.md").read_text()
    propias = {"cuentas", "configuracion", "solicitudes", "auditoria", "operacion"}
    for orden, app in get_commands().items():
        if app in propias:
            assert f"`{orden}" in texto, orden


def test_las_variables_de_los_prompts_estan_documentadas():
    from configuracion.plantilla import VARIABLES

    texto = (settings.BASE_DIR / "docs/uso.md").read_text()
    for nombre in VARIABLES:
        assert f"{{{{{nombre}}}}}" in texto, nombre


def test_los_limites_de_acceso_documentados_son_los_reales():
    from cuentas import intentos

    texto = (settings.BASE_DIR / "docs/operacion.md").read_text()
    assert (
        f"{intentos.POR_USUARIO_E_IP} fallos por usuario y dirección, "
        f"{intentos.POR_USUARIO} por usuario y {intentos.POR_IP} por dirección" in texto
    )
