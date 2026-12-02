import os
import re
import threading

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


def test_subir_procesar_y_ver_texto(pagina, tmp_path, datos):
    from procrastinate.contrib.django import app

    from . import pdfs
    from .test_ingesta import hacer_zip

    TipoExpediente.objects.create(codigo="001234", nombre="Ayuda")
    ruta = tmp_path / "2026-001234-000001.zip"
    ruta.write_bytes(
        hacer_zip({"escaneado.pdf": pdfs.pdf(pdfs.con_sello), "malo.pdf": b"%PDF-1.4 x"}).getvalue()
    )
    pagina.click("text=Subir ZIP")
    pagina.set_input_files("[name=ficheros]", ruta)
    pagina.click("button:text-is('Subir')")
    pagina.wait_for_selector("text=recibido (versión 1)")

    def trabajar():  # en otro hilo: Playwright ya ocupa el bucle asíncrono de este
        with app.replace_connector(app.connector.get_worker_connector()) as worker:
            worker.run_worker(wait=False, install_signal_handlers=False, listen_notify=False)

    hilo = threading.Thread(target=trabajar)
    hilo.start()
    hilo.join(60)

    pagina.click("a:text-is('2026-001234-000001')")
    pagina.wait_for_selector("text=El PDF está dañado")
    assert "Revisable" in pagina.content()
    if os.environ.get("CAPTURA"):
        pagina.screenshot(path=os.environ["CAPTURA"], full_page=True)
    pagina.click("text=Ver texto")
    pagina.wait_for_selector("text=SOLICITUD DE AYUDA")
    pagina.go_back()
    pagina.click("text=Reintentar")
    pagina.wait_for_selector("text=Se volverá a procesar")
