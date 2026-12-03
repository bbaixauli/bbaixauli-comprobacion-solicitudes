import base64
import io
import json
import re

import pytest
from PIL import Image

from configuracion import llm
from configuracion.models import ConfigLLM
from solicitudes import analisis, ocr
from solicitudes.models import Documento, Fichero, LlamadaLLM, Pagina
from solicitudes.tasks import analizar_documento, preparar_analisis
from solicitudes.vision import AVISO, Vision, elegir

from . import pdfs
from .test_analisis import CITA_FECHA, CITA_NIF, NADA, TEXTO, clasificacion, evaluar
from .test_imagenes import codificar, con_metadatos

pytestmark = pytest.mark.django_db
ORIGENES = ["nativo", "ocr", "mixto", "error"]


def imagenes_de(cuerpo):
    """[(página, bytes)] de una petición, comprobando que van entre las marcas."""
    contenido = cuerpo["messages"][1]["content"]
    if isinstance(contenido, str):
        return []
    marca = re.fullmatch(r"<(documento-[0-9a-f]{16})>", contenido[0]["text"])[1]
    assert contenido[-1]["text"] == f"</{marca}>"
    r, pagina = [], None
    for parte in contenido[1:-1]:
        if parte["type"] == "text":
            pagina = int(re.match(r"\[Página (\d+)\]", parte["text"])[1])
        else:
            url = parte["image_url"]["url"]
            assert url.startswith("data:image/jpeg;base64,")
            r.append((pagina, base64.b64decode(url.split(",")[1])))
    return r


def enviadas(servidor):
    return [[n for n, _ in imagenes_de(p[2])] for p in servidor.peticiones]


@pytest.fixture
def documento(dni, crear_fichero, datos):
    """Una página de cada origen."""
    datos.mkdir(exist_ok=True)
    (datos / "a").write_bytes(pdfs.pdf(*[pdfs.textual] * len(ORIGENES)))
    f = crear_fichero(estado="procesado", num_paginas=len(ORIGENES), formato="pdf")
    for n, origen in enumerate(ORIGENES, 1):
        texto = "" if origen == "error" else f"{TEXTO} p{n}"
        Pagina.objects.create(fichero=f, numero=n, origen=origen, texto_ocr=texto)
    return Documento.objects.create(fichero=f)


@pytest.fixture
def modelo(servidor, config, dni):
    r = {
        "tipo": clasificacion(f"d{dni.pk}"),
        "nif": {"nif": CITA_NIF, "caducidad": CITA_FECHA},
        "texto": {"texto": "Resumen"},
        "respuesta": {"respuesta": "Sí", "citas": []},
    }

    def contestar(cuerpo):
        if r.get("rechaza") and imagenes_de(cuerpo):
            return r["rechaza"]
        propiedades = cuerpo["response_format"]["json_schema"]["schema"]["properties"]
        valor = next(v for k, v in r.items() if k in propiedades)
        return valor(cuerpo) if callable(valor) else valor

    servidor.responder = contestar
    return r


def usar(modo, **otros):
    ConfigLLM.objects.update(vision=modo, **otros)


def analizar(documento):
    preparar_analisis(documento)
    analizar_documento(documento.pk)
    documento.refresh_from_db()
    return documento


# --- Qué se envía


@pytest.mark.parametrize(
    ("modo", "paginas"), [("nunca", []), ("ocr", [2, 3, 4]), ("siempre", [1, 2, 3, 4])]
)
def test_modos(modelo, servidor, documento, modo, paginas):
    usar(modo)
    d = analizar(documento)
    assert enviadas(servidor) == [paginas] * 2  # clasificar y extraer
    assert (d.estado, d.imagenes, d.aviso) == ("analizado", len(paginas), "")
    assert set(LlamadaLLM.objects.values_list("imagenes", flat=True)) == {len(paginas)}


def test_por_defecto_no_se_envian_imagenes(modelo, servidor, documento):
    assert ConfigLLM.objects.get().vision == "nunca"
    analizar(documento)
    assert isinstance(servidor.peticiones[0][2]["messages"][1]["content"], str)
    assert "imagen" not in servidor.peticiones[0][2]["messages"][0]["content"]


def test_el_modelo_sabe_que_hay_imagenes(modelo, servidor, documento):
    usar("siempre")
    analizar(documento)
    sistema = servidor.peticiones[0][2]["messages"][0]["content"]
    assert "llevan además su imagen" in sistema and "ignóralas" in sistema


def test_resumen_y_pregunta_tambien(modelo, servidor, documento, dni):
    dni.generar_resumen, dni.pregunta = True, "¿Vale?"
    dni.save()
    usar("ocr")
    analizar(documento)
    assert enviadas(servidor) == [[2, 3, 4]] * 4


def test_solo_las_paginas_del_documento(modelo, servidor, documento):
    documento.pagina_inicio = documento.pagina_fin = 2
    documento.save()
    usar("siempre")
    analizar(documento)
    assert enviadas(servidor) == [[2]] * 2


@pytest.mark.parametrize("lado", [500, 1500])
def test_tamano_y_formato(modelo, servidor, documento, lado):
    usar("siempre", lado_imagen=lado)
    analizar(documento)
    for _, jpeg in imagenes_de(servidor.peticiones[0][2]):
        with Image.open(io.BytesIO(jpeg)) as im:
            assert im.format == "JPEG" and abs(max(im.size) - lado) <= 1


def test_imagenes_sueltas_sin_metadatos(modelo, servidor, dni, crear_fichero, datos):
    datos.mkdir(exist_ok=True)
    (datos / "a").write_bytes(con_metadatos())
    f = crear_fichero(estado="procesado", num_paginas=1, formato="jpeg")
    Pagina.objects.create(fichero=f, numero=1, origen="ocr", texto_ocr=TEXTO)
    usar("ocr")
    analizar(Documento.objects.create(fichero=f))
    ((_, jpeg),) = imagenes_de(servidor.peticiones[0][2])
    assert max(Image.open(io.BytesIO(jpeg)).size) == 1500
    assert b"SECRETO" not in jpeg and not Image.open(io.BytesIO(jpeg)).getexif()


@pytest.mark.parametrize("contenido", [b"%PDF-1.4 roto", codificar(Image.new("L", (9, 9)))[:30]])
def test_pagina_que_no_se_puede_dibujar(modelo, servidor, documento, datos, contenido):
    (datos / "a").write_bytes(contenido)
    usar("siempre")
    d = analizar(documento)
    assert d.estado == "analizado" and d.imagenes == 0 and enviadas(servidor) == [[], []]


def test_fichero_desaparecido(modelo, documento, datos):
    (datos / "a").unlink()
    usar("siempre")
    assert analizar(documento).estado == "analizado"


def test_las_imagenes_se_reutilizan(modelo, servidor, documento, monkeypatch):
    veces = []
    original = ocr.imagen_llm
    monkeypatch.setattr(ocr, "imagen_llm", lambda r, n, x: veces.append(n) or original(r, n, x))
    usar("siempre")
    analizar(documento)
    assert sorted(veces) == [1, 2, 3, 4]


def test_no_quedan_en_la_traza_ni_en_el_registro(modelo, servidor, documento, caplog):
    caplog.set_level("INFO")
    usar("siempre")
    analizar(documento)
    assert "base64" not in caplog.text + str(list(LlamadaLLM.objects.values()))


# --- Límites


def test_maximo_por_llamada(modelo, servidor, documento):
    usar("siempre", max_imagenes=2)
    d = analizar(documento)
    clasificar, *extraer = enviadas(servidor)
    assert clasificar == [1, 4]  # principio y final
    assert extraer == [[1, 2], [3, 4]] and d.imagenes == 4


@pytest.mark.parametrize(
    ("numeros", "maximo", "esperado"),
    [([1, 2, 3], 5, {1, 2, 3}), ([1, 2, 3, 4], 2, {1, 4}), ([1, 2], 1, {2}), ([], 3, set())],
)  # fmt: skip
def test_elegir(numeros, maximo, esperado):
    assert elegir(numeros, maximo) == esperado


@pytest.mark.parametrize("maximo", [1, 2, 3])
@pytest.mark.parametrize("caracteres", [5, 12, 1000])
def test_los_bloques_respetan_ambos_limites(maximo, caracteres):
    config = ConfigLLM(max_imagenes=maximo)
    vision = Vision([1, 2, 4, 5], lambda n: b"", config)
    paginas = [(1, "a" * 20), (2, ""), (3, ""), (4, "b" * 3), (5, "c" * 11)]
    bloques = list(analisis.bloques(paginas, caracteres, vision))
    for b in bloques:
        assert sum(len(t) for _, t in b) <= caracteres
        assert len({n for n, _ in b} & vision.paginas) <= maximo
    for n, texto in paginas:
        assert "".join(t for b in bloques for m, t in b if m == n) == texto
    # Una página sin texto va si se puede ver (2) y no va si no (3).
    presentes = {n for b in bloques for n, _ in b}
    assert presentes == {1, 2, 4, 5}


# --- Páginas sin texto


def test_documento_ilegible_para_el_ocr(modelo, servidor, documento):
    """Sin visión no se llama al modelo; con ella, puede verlo."""
    Pagina.objects.update(origen="ocr", texto_ocr="")
    assert "no tiene texto legible" in analizar(documento).motivo
    assert servidor.peticiones == []
    usar("ocr")
    d = analizar(documento)
    assert d.tipo_nombre == "DNI" and enviadas(servidor)[0] == [1, 2, 3, 4]


def test_ilegible_y_el_servidor_rechaza_las_imagenes(modelo, documento, gestor):
    Pagina.objects.update(origen="ocr", texto_ocr="")
    usar("ocr")
    modelo["rechaza"] = (400, "{}")
    d = analizar(documento)
    assert d.estado == "analizado" and "no tiene texto legible" in d.motivo and d.aviso == AVISO


# --- Evidencia


def test_lo_leido_en_la_imagen_se_senala(modelo, documento):
    """El OCR leyó mal; el modelo lo ve bien. Se acepta, pero hay que comprobarlo."""
    usar("ocr")
    modelo["nif"] = {
        "nif": {"valor": "00000000T", "pagina": 2, "cita": "NIF: 00000000T"}, "caducidad": NADA
    }  # fmt: skip
    v = analizar(documento).valores.get(clave="nif")
    assert (v.valor, v.valido, v.cita_verificada, v.pagina) == ("00000000T", True, False, 2)
    assert v.problema == "Leído en la imagen: no coincide con el texto reconocido"


@pytest.mark.parametrize("pagina", [1, 9, None])
def test_sin_imagen_de_esa_pagina_sigue_siendo_no_encontrado(modelo, documento, pagina):
    usar("ocr")
    modelo["nif"] = {
        "nif": {"valor": "00000000T", "pagina": pagina, "cita": "x00000000T"}, "caducidad": NADA
    }  # fmt: skip
    v = analizar(documento).valores.get(clave="nif")
    assert v.problema == "No se ha encontrado en el documento" and v.pagina is None


def test_lo_que_coincide_con_el_texto_se_verifica_igual(modelo, documento):
    usar("siempre")
    v = analizar(documento).valores.get(clave="nif")
    assert v.cita_verificada and v.problema == ""


def test_datos_del_resumen_que_no_estan_en_el_texto(modelo, documento, dni):
    dni.generar_resumen = True
    dni.save()
    modelo["texto"] = {"texto": "NIF 00000000T"}
    usar("ocr")
    v = analizar(documento).valores.get(clave="_resumen")
    assert v.problema == "Datos que no figuran en el texto reconocido: NIF 00000000T"


# --- Servidor o modelo que no las admite


@pytest.mark.parametrize("codigo", [400, 404, 413, 415, 422, 500])
def test_rechazo_sigue_con_texto(modelo, servidor, documento, gestor, codigo):
    usar("siempre")
    modelo["rechaza"] = (codigo, "{}")
    d = analizar(documento)
    assert (d.estado, d.tipo_nombre, d.imagenes, d.aviso) == ("analizado", "DNI", 0, AVISO)
    assert d.valores.get(clave="nif").cita_verificada
    # Tras el rechazo no se vuelve a intentar con imágenes.
    con_imagen = [bool(x) for x in enviadas(servidor)]
    assert con_imagen == sorted(con_imagen, reverse=True) and con_imagen[-2:] == [False, False]
    assert AVISO in gestor.get(f"/documentos/{d.pk}/").content.decode()
    assert AVISO in gestor.get("/solicitudes/2026-001234-000001/").content.decode()


def test_rechazo_a_mitad(modelo, servidor, documento):
    usar("siempre", max_imagenes=2)
    total = []

    def extraer(cuerpo):
        total.append(1)
        if len(total) == 2 and imagenes_de(cuerpo):
            return (400, "{}")
        return {"nif": CITA_NIF, "caducidad": NADA}

    modelo["nif"] = extraer
    d = analizar(documento)
    assert d.estado == "analizado" and d.aviso == AVISO
    assert d.valores.get(clave="nif").valor == "12345678Z"


@pytest.mark.parametrize("codigo", [401, 403, 429, 503])
def test_otros_errores_no_son_un_rechazo(modelo, servidor, documento, codigo):
    usar("siempre")
    modelo["rechaza"] = (codigo, "{}")
    d = analizar(documento)
    assert d.estado == "error" and d.aviso == ""
    assert all(enviadas(servidor))  # nunca probó sin imágenes


def test_un_400_sin_imagenes_es_un_error(modelo, servidor, documento):
    modelo["tipo"] = (400, "{}")
    for modo in ("nunca", "siempre"):
        servidor.peticiones.clear()
        usar(modo)
        Pagina.objects.update(origen="nativo")
        documento.fichero.archivo.storage.delete("a")  # nada que dibujar
        assert "rechaza la petición" in analizar(documento).error
    assert len(servidor.peticiones) == 1


def test_una_respuesta_invalida_no_es_un_rechazo(modelo, servidor, documento):
    usar("siempre")
    modelo["tipo"] = "no es json"
    assert analizar(documento).estado == "error"
    assert len(servidor.peticiones) == llm.INTENTOS


def test_un_nuevo_analisis_limpia_el_aviso(modelo, documento):
    usar("siempre")
    modelo["rechaza"] = (400, "{}")
    analizar(documento)
    usar("nunca")
    d = analizar(documento)
    assert (d.aviso, d.imagenes) == ("", 0)


def test_con_el_tipo_corregido(modelo, servidor, documento, dni):
    Documento.objects.update(tipo_corregido=True, tipo_manual=dni)
    usar("ocr")
    assert analizar(documento).imagenes == 3 and enviadas(servidor) == [[2, 3, 4]]


# --- Probar conexión y configuración


def modelo_que_lee(ve):
    """Simula un modelo con o sin visión: lee la imagen con el OCR de verdad."""

    def responder(cuerpo):
        contenido = cuerpo["messages"][0]["content"]
        if isinstance(contenido, str):
            return {"ciudad": "Valencia"}
        if ve == "rechaza":
            return (400, "{}")
        if ve == "inventa":
            return "12345"
        jpeg = base64.b64decode(contenido[1]["image_url"]["url"].split(",")[1])
        import subprocess

        r = subprocess.run(  # noqa: S603
            ["tesseract", "-", "-", "-l", "spa", "--psm", "7"],  # noqa: S607
            input=jpeg, capture_output=True,
        )  # fmt: skip
        return r.stdout.decode()

    return responder


@pytest.mark.parametrize(
    ("ve", "texto"),
    [("sí", "Imágenes: admitidas"), ("inventa", "no admitidas"), ("rechaza", "no admitidas")],
)
def test_probar_conexion(config, servidor, monkeypatch, ve, texto):
    monkeypatch.setattr(llm.secrets, "randbelow", lambda n: 38461 - 10000)
    servidor.responder = modelo_que_lee(ve)
    assert texto in llm.probar(config)


def test_el_numero_de_la_prueba_cambia(config, servidor):
    vistos = set()

    def responder(cuerpo):
        vistos.add(json.dumps(cuerpo["messages"][0]["content"]))
        return "x"

    servidor.responder = responder
    for _ in range(2):
        llm.probar(config)
    assert sum("image_url" in v for v in vistos) == 2


def test_se_configura_en_la_administracion(admin, config, servidor):
    datos = {
        "url": servidor.url, "modelo": "m", "proxy_modo": "entorno", "ca_sistema": "on",
        "tls_estricto": "on", "formato": "esquema", "max_caracteres": 40000,
        "max_salida": 4000, "tiempo_maximo": 5, "concurrencia": 2, "vision": "ocr",
        "max_imagenes": 3, "lado_imagen": 800, "guardar": "",
    }  # fmt: skip
    assert "Envía al servidor del LLM imágenes" in admin.get("/admin/llm/").content.decode()
    admin.post("/admin/llm/", datos)
    c = ConfigLLM.actual()
    assert (c.vision, c.max_imagenes, c.lado_imagen) == ("ocr", 3, 800)
    for malo in ({"vision": "x"}, {"max_imagenes": 0}, {"lado_imagen": 100}):
        admin.post("/admin/llm/", datos | malo)
    assert ConfigLLM.actual().vision == "ocr" and ConfigLLM.actual().lado_imagen == 800


# --- Evaluación


def test_evaluar_compara_modos(modelo, servidor, dni, tmp_path):
    from .test_ingesta import hacer_zip

    contenido = hacer_zip({"a.jpg": codificar(pdfs.imagen(), "JPEG")}).getvalue()
    (tmp_path / "2026-001234-000001.zip").write_bytes(contenido)
    etiquetas = {"2026-001234-000001.zip": {"a.jpg": {"tipo": "DNI"}}}
    (tmp_path / "etiquetas.json").write_text(json.dumps(etiquetas))
    for modo, esperado in (("nunca", []), ("ocr", [1]), ("siempre", [1])):
        servidor.peticiones.clear()
        assert "Tipos: 1 de 1" in evaluar(tmp_path, "--vision", modo)
        assert enviadas(servidor)[0] == esperado
    assert ConfigLLM.objects.get().vision == "nunca"  # no cambia la configuración
    assert not Fichero.objects.exists()
