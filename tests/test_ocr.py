import os
import subprocess
import sys
import time

import pytest

from configuracion.models import LimitesSubida
from solicitudes import extraccion, ocr
from solicitudes.models import Fichero, Pagina, Solicitud
from solicitudes.tasks import analizar_documento, extraer_envio, procesar_fichero

from . import pdfs
from .test_ingesta import NOMBRE, hacer_zip, ingestar_zip

pytestmark = pytest.mark.django_db


@pytest.fixture
def leer(tmp_path):
    def leer(contenido, numero=1):
        ruta = tmp_path / "x.pdf"
        ruta.write_bytes(contenido)
        nativo, reconocido = ocr.leer_pagina(ruta, numero, tmp_path)
        assert not list(tmp_path.glob("*.png"))
        return nativo, reconocido

    return leer


@pytest.fixture
def procesar(tipo, crear_usuario):
    def procesar(**ficheros):
        usuario = crear_usuario("ana", "gestor")
        contenido = {f"{k}.pdf": v for k, v in ficheros.items()}
        envio = ingestar_zip(hacer_zip(contenido), NOMBRE, usuario)
        extraer_envio(envio.pk)
        for f in envio.ficheros.all():
            procesar_fichero(f.pk)
        return {f.ruta_original[:-4]: f for f in envio.ficheros.all()}

    return procesar


# --- Lectura por página


def test_textual_no_usa_ocr(leer):
    nativo, reconocido = leer(pdfs.pdf(pdfs.textual))
    assert "María Ñúñez Ibáñez" in nativo and reconocido is None


@pytest.mark.parametrize("giro", [0, 90, 180, 270])
def test_escaneada_y_girada(leer, giro):
    def apaisada(c):
        c.setPageSize((pdfs.ALTO, pdfs.ANCHO))
        im = pdfs.ImageReader(pdfs.imagen(giro=giro))
        c.drawImage(im, 0, 0, pdfs.ALTO, pdfs.ANCHO)

    dibujar = apaisada if giro in (90, 270) else lambda c: pdfs.escaneada(c, giro)
    nativo, reconocido = leer(pdfs.pdf(dibujar))
    assert nativo == ""
    assert "SOLICITUD DE AYUDA" in reconocido
    assert "María Ñúñez" in reconocido and "número 25" in reconocido


def test_escaneada_con_sello_de_firma_se_reconoce(leer):
    nativo, reconocido = leer(pdfs.pdf(pdfs.con_sello))
    assert "ABCD-1234" in nativo
    assert "SOLICITUD DE AYUDA" in reconocido


def test_escaneada_con_capa_de_ocr_previa_no_se_repite(leer):
    nativo, reconocido = leer(pdfs.pdf(pdfs.con_capa_ocr))
    assert "CAPA PREVIA" in nativo and reconocido is None


def test_imagen_pegada_en_texto(leer):
    nativo, reconocido = leer(pdfs.pdf(pdfs.con_dni_pegado))
    assert "SOLICITUD DE AYUDA" in nativo
    assert "Caducidad 01/02/2030" in reconocido


FORMULARIOS = [pdfs.pdf(pdfs.formulario), pdfs.formulario_sin_apariencia()]


@pytest.mark.parametrize("contenido", FORMULARIOS, ids=["dibujado", "sin dibujar"])
def test_formulario_rellenable(leer, contenido):
    nativo, _ = leer(contenido)
    assert "VALOR RELLENADO" in nativo


def test_pagina_vacia(leer):
    assert leer(pdfs.pdf(pdfs.vacia)) == ("", None)


def test_pagina_gigante_se_reduce(leer):
    inicio = time.monotonic()
    assert "SOLICITUD" in leer(pdfs.pagina_gigante())[1]
    assert time.monotonic() - inicio < 30


def test_paginas_mixtas(leer):
    contenido = pdfs.pdf(pdfs.textual, pdfs.escaneada)
    assert leer(contenido, 1)[1] is None
    assert leer(contenido, 2)[0] == ""


@pytest.mark.parametrize(
    ("caracteres", "cobertura", "vacia", "esperado"),
    [(0, 0, True, False), (0, 1, False, True), (499, 1, False, True), (500, 1, False, False),
     (500, 0.5, False, False), (5000, 0.2, False, True), (5000, 0.1, False, False),
     (19, 0, False, True), (20, 0, False, False)],
)  # fmt: skip
def test_criterio_de_ocr(caracteres, cobertura, vacia, esperado):
    assert extraccion.necesita_ocr(caracteres, cobertura, vacia) is esperado


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [(pdfs.protegido(), "contraseña"), (b"%PDF-1.4 basura", "dañado"),
     (pdfs.pdf(pdfs.textual)[:500], "dañado"), (b"", "dañado")],
)  # fmt: skip
def test_pdf_ilegible(tmp_path, contenido, mensaje):
    ruta = tmp_path / "x.pdf"
    ruta.write_bytes(contenido)
    with pytest.raises(ocr.ErrorLectura, match=mensaje):
        ocr.numero_paginas(ruta)


# --- Aislamiento


def test_los_subprocesos_no_heredan_secretos(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "secreto-heredado")
    salida = ocr._ejecutar([sys.executable, "-c", "import os; print(dict(os.environ))"], 10)
    assert "secreto-heredado" not in salida


@pytest.mark.parametrize("codigo", ["import os; os.abort()", "raise SystemExit(1)"])
def test_caida_del_subproceso(codigo):
    with pytest.raises(ocr.ErrorLectura, match="No se ha podido"):
        ocr._ejecutar([sys.executable, "-c", codigo], 10)


def test_tiempo_maximo():
    with pytest.raises(ocr.ErrorLectura, match="tiempo máximo"):
        ocr._ejecutar([sys.executable, "-c", "import time; time.sleep(20)"], 1)


def test_memoria_limitada():
    codigo = (
        "import sys, solicitudes.extraccion as e\n"
        "e.abrir = lambda ruta: bytearray(4 * 1024**3)\n"
        "e.main(['info', e.__file__])"
    )
    r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True)  # noqa: S603
    assert "MemoryError" in r.stderr


def test_texto_que_postgresql_no_admite():
    assert ocr.limpiar("a\0b\ud800c\r\nd\f") == "ab?c\nd"


# --- Proceso completo


def test_proceso_completo(procesar):
    f = procesar(
        mixto=pdfs.pdf(pdfs.textual, pdfs.escaneada, pdfs.con_sello, pdfs.vacia),
        protegido=pdfs.protegido(),
        danado=b"%PDF-1.4 basura",
    )
    assert f["mixto"].estado == "procesado"
    assert f["mixto"].num_paginas == 4
    origenes = list(f["mixto"].paginas.values_list("origen", flat=True))
    assert origenes == ["nativo", "ocr", "mixto", "nativo"]
    assert "ABCD-1234" in f["mixto"].paginas.get(numero=3).texto
    assert "SOLICITUD DE AYUDA" in f["mixto"].paginas.get(numero=3).texto
    assert f["mixto"].documentos.count() == 1
    assert f["protegido"].estado == "error" and "contraseña" in f["protegido"].error
    assert f["danado"].estado == "error" and "dañado" in f["danado"].error
    # Un fichero dañado no impide revisar el resto. Falta analizar el documento leído.
    assert Solicitud.objects.get().estado == "procesando"
    analizar_documento(f["mixto"].documentos.get().pk)
    assert Solicitud.objects.get().estado == "revisable"


def test_el_original_no_cambia(procesar):
    contenido = pdfs.pdf(pdfs.formulario, pdfs.escaneada)
    f = procesar(a=contenido)["a"]
    with f.archivo.open() as archivo:
        assert archivo.read() == contenido


def test_fichero_alterado_en_disco(procesar):
    f = procesar(a=b"%PDF-1.4 basura")["a"]
    with open(f.archivo.path, "ab") as archivo:
        archivo.write(b"x")
    Fichero.objects.update(estado="pendiente")
    procesar_fichero(f.pk)
    f.refresh_from_db()
    assert "no coincide con el original" in f.error


def test_limite_de_paginas(procesar, monkeypatch):
    LimitesSubida(pk=1, max_paginas=2).save()
    f = procesar(a=pdfs.pdf(*[pdfs.vacia] * 3))["a"]
    assert "más de 2 páginas" in f.error
    assert f.num_paginas == 3 and not f.paginas.exists()


def test_pagina_fallida_conserva_las_demas_y_se_reintenta(procesar, gestor, monkeypatch):
    original = ocr.leer_pagina

    def falla_la_2(ruta, numero, carpeta):
        if numero == 2:
            raise ocr.ErrorLectura("La página está dañada")
        return original(ruta, numero, carpeta)

    monkeypatch.setattr(ocr, "leer_pagina", falla_la_2)
    f = procesar(a=pdfs.pdf(pdfs.textual, pdfs.textual, pdfs.textual))["a"]
    assert f.estado == "error" and f.error.endswith("páginas: 2")
    assert list(f.paginas.values_list("origen", flat=True)) == ["nativo", "error", "nativo"]

    monkeypatch.setattr(ocr, "leer_pagina", original)
    gestor.post(f"/ficheros/{f.pk}/reintentar/")
    f.refresh_from_db()
    assert f.estado == "pendiente"
    procesar_fichero(f.pk)
    f.refresh_from_db()
    assert (f.estado, f.error) == ("procesado", "")
    assert f.paginas.exclude(origen=Pagina.Origen.NATIVO).count() == 0
    assert f.documentos.count() == 1


def test_error_inesperado_no_revela_detalles(procesar, monkeypatch):
    def fallar(*_):
        raise RuntimeError("/ruta/interna")

    monkeypatch.setattr(ocr, "numero_paginas", fallar)
    f = procesar(a=pdfs.pdf(pdfs.textual))["a"]
    assert f.error == "Error interno al procesar el fichero"


def test_un_fichero_en_proceso_no_se_procesa_dos_veces(procesar, monkeypatch):
    f = procesar(a=pdfs.pdf(pdfs.textual))["a"]
    Fichero.objects.update(estado="procesando")
    monkeypatch.setattr(ocr, "numero_paginas", lambda r: pytest.fail("no debía ejecutarse"))
    procesar_fichero(f.pk)
    f.refresh_from_db()
    assert f.estado == "procesando"


def test_no_hay_modelos_de_idioma_olvidados():
    r = subprocess.run(["tesseract", "--list-langs"], capture_output=True, text=True)  # noqa: S607
    assert {"spa", "cat", "osd"} <= set(r.stdout.split()), os.environ.get("TESSDATA_PREFIX")
