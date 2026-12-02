import os
import re

import pytest

from configuracion.models import TipoDocumento, TipoExpediente

pytestmark = [pytest.mark.navegador, pytest.mark.django_db(transaction=True)]


@pytest.fixture
def pagina(live_server, crear_usuario, monkeypatch):
    from playwright.sync_api import sync_playwright

    # Playwright mantiene un bucle asíncrono en este hilo.
    monkeypatch.setenv("DJANGO_ALLOW_ASYNC_UNSAFE", "1")
    crear_usuario("emergencia", "admin")
    ruta = os.environ["NAVEGADOR"]
    with sync_playwright() as p:
        navegador = p.chromium.launch(executable_path=ruta if ruta != "1" else None)
        pagina = navegador.new_page(base_url=live_server.url)
        errores = []
        pagina.on("pageerror", lambda e: errores.append(str(e)))
        pagina.goto("/")
        pagina.fill("[name=username]", "emergencia")
        pagina.fill("[name=password]", "clave-local-larga")
        pagina.click("text=Entrar")
        pagina.wait_for_url(live_server.url + "/")
        yield pagina
        assert errores == []
        navegador.close()


def test_definir_un_expediente_completo(pagina):
    pagina.click("nav >> text=Documentos")
    pagina.click("text=Nuevo tipo")
    pagina.fill("[name=nombre]", "DNI")
    for i, clave in enumerate(("nif", "caducidad")):
        pagina.click("text=Añadir fila")
        pagina.fill(f"[name=filas-{i}-clave]", clave)
        pagina.fill(f"[name=filas-{i}-etiqueta]", clave.upper())
    pagina.click("button:text-is('Guardar')")
    pagina.wait_for_selector("text=Cambios guardados")
    assert [c.clave for c in TipoDocumento.objects.get().campos.all()] == ["nif", "caducidad"]

    # Añadir y quitar sobre un documento ya guardado.
    pagina.check("[name=filas-0-DELETE]")
    pagina.click("text=Añadir fila")
    pagina.fill("[name=filas-2-clave]", "nombre")
    pagina.fill("[name=filas-2-etiqueta]", "Nombre")
    pagina.click("button:text-is('Guardar')")
    pagina.wait_for_load_state()
    pagina.wait_for_selector("text=Cambios guardados")
    claves = [c.clave for c in TipoDocumento.objects.get().campos.all()]
    assert claves == ["caducidad", "nombre"]

    pagina.click("nav >> text=Expedientes")
    pagina.click("text=Nuevo tipo")
    pagina.fill("[name=codigo]", "000001")
    pagina.fill("[name=nombre]", "Beca")
    pagina.click("text=Añadir fila")
    pagina.select_option("[name=filas-0-tipo_documento]", label="DNI")
    pagina.click("button:text-is('Guardar')")
    pagina.wait_for_url(re.compile(r"/admin/expedientes/\d+/"))
    esperado = TipoExpediente.objects.get().esperados.get()
    assert esperado.obligatorio
    if os.environ.get("CAPTURA"):
        pagina.screenshot(path=os.environ["CAPTURA"], full_page=True)
