import io
import struct
import threading
import zipfile

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from procrastinate.contrib.django.models import ProcrastinateJob

from configuracion.models import LimitesSubida, TipoExpediente
from solicitudes import ingesta
from solicitudes.ingesta import ErrorIngesta, ingestar_zip, numero_expediente
from solicitudes.models import Envio, Fichero, Solicitud
from solicitudes.tasks import extraer_envio

pytestmark = pytest.mark.django_db
NOMBRE = "2026-001234-000001.zip"
PDF = b"%PDF-1.4 ficticio"


def hacer_zip(ficheros=None, **opciones):
    """Con fecha fija: el mismo contenido da siempre los mismos bytes, y la misma huella.

    Con la hora actual, dos ZIP iguales creados a ambos lados de un salto de 2 segundos (la
    resolución de las fechas en ZIP) tendrían huellas distintas y no se darían por repetidos.
    """
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for nombre, datos in (ficheros or {"a.pdf": PDF}).items():
            info = nombre  # una prueba puede dar su propio ZipInfo
            if isinstance(nombre, str):
                info = zipfile.ZipInfo(nombre, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o600 << 16  # como writestr con un nombre
            z.writestr(info, datos, **opciones)
    b.seek(0)
    return b


@pytest.fixture
def usuario(crear_usuario):
    return crear_usuario("ana", "gestor")


@pytest.fixture
def limites(db):
    def fijar(**valores):
        LimitesSubida(pk=1, **valores).save()

    return fijar


def almacenados(datos):
    return [p for p in datos.rglob("*") if p.is_file()] if datos.exists() else []


# --- Nombre


@pytest.mark.parametrize(
    "nombre",
    ["2026-001234-000001.zip", "2026-001234-000001.ZIP", "2026-001234-000001_doc.zip",
     "2026-001234-000001 (1).zip", "2026-001234-000001-v2.zip",
     "C:\\fakepath\\2026-001234-000001.zip"],
)  # fmt: skip
def test_nombre_valido(nombre):
    assert numero_expediente(nombre) == "2026-001234-000001"


@pytest.mark.parametrize(
    "nombre",
    ["", ".zip", "doc.zip", "x2026-001234-000001.zip", "2026-001234-00001.zip",
     "2026-001234-0000012.zip", "2026-001234-000001a.zip", "2026-001234-000001ñ.zip",
     "2026-001234-000001", "2026-001234-000001.pdf", "2026_001234_000001.zip",
     "2026-001234-000001.zip.exe", "٢٠٢٦-001234-000001.zip"],
)  # fmt: skip
def test_nombre_invalido(nombre):
    with pytest.raises(ErrorIngesta, match="nombre"):
        numero_expediente(nombre)


# --- Rechazo de ZIP


def rechazado(zip_, usuario, mensaje, datos):
    with pytest.raises(ErrorIngesta, match=mensaje):
        ingestar_zip(zip_, NOMBRE, usuario)
    assert not Solicitud.objects.exists()
    assert not ProcrastinateJob.objects.exists()
    assert almacenados(datos) == []


def test_tipo_no_configurado(usuario, datos):
    rechazado(hacer_zip(), usuario, "no está configurado", datos)


def test_tipo_inactivo(tipo, usuario, datos):
    TipoExpediente.objects.update(activo=False)
    rechazado(hacer_zip(), usuario, "no está activo", datos)


@pytest.mark.parametrize(
    "ruta",
    ["../a.pdf", "a/../../b.pdf", "/etc/a.pdf", "..\\a.pdf", "\\\\equipo\\a.pdf", "C:\\a.pdf",
     "c:a.pdf", "a\nb.pdf", "a\x00b.pdf"],
)  # fmt: skip
def test_ruta_maliciosa(tipo, usuario, datos, ruta):
    if "\x00" in ruta:  # zipfile corta el nombre al escribir
        contenido = hacer_zip({"a#b.pdf": PDF}).getvalue().replace(b"a#b", b"a\0b")
        zip_ = io.BytesIO(contenido)
    else:
        zip_ = hacer_zip({ruta: PDF, "bueno.pdf": PDF})
    rechazado(zip_, usuario, "rutas no permitidas", datos)


def test_enlace_simbolico(tipo, usuario, datos):
    info = zipfile.ZipInfo("enlace.pdf")
    info.external_attr = 0o120777 << 16
    rechazado(hacer_zip({info: b"/etc/passwd"}), usuario, "rutas no permitidas", datos)


def test_ruta_demasiado_larga(tipo, usuario, datos):
    rechazado(hacer_zip({"a/" * 600 + "x.pdf": PDF}), usuario, "demasiado largas", datos)


def test_nombres_repetidos(tipo, usuario, datos):
    rechazado(hacer_zip({"a/b.pdf": PDF, "a\\b.pdf": PDF}), usuario, "mismo nombre", datos)


@pytest.mark.parametrize("contenido", [b"", b"no es un zip", b"PK\x03\x04 roto"])
def test_no_es_un_zip(tipo, usuario, datos, contenido):
    rechazado(io.BytesIO(contenido), usuario, "no es un ZIP válido", datos)


def test_zip_truncado(tipo, usuario, datos):
    rechazado(io.BytesIO(hacer_zip().getvalue()[:-30]), usuario, "no es un ZIP válido", datos)


@pytest.mark.parametrize("ficheros", [{"carpeta/": b""}, {"__MACOSX/a.pdf": PDF, "Thumbs.db": b""}])
def test_zip_vacio(tipo, usuario, datos, ficheros):
    rechazado(hacer_zip(ficheros), usuario, "vacío", datos)


def test_zip_sin_entradas(tipo, usuario, datos):
    b = io.BytesIO()
    zipfile.ZipFile(b, "w").close()
    rechazado(b, usuario, "vacío", datos)


def test_zip_cifrado(tipo, usuario, datos):
    contenido = bytearray(hacer_zip().getvalue())
    contenido[6] |= 1
    contenido[contenido.index(b"PK\x01\x02") + 8] |= 1
    rechazado(io.BytesIO(contenido), usuario, "cifrado", datos)


def test_bomba_declarada(tipo, usuario, datos, limites):
    limites(max_descomprimido_mb=1)
    bomba = hacer_zip({"a.pdf": b"0" * 3 * 1024 * 1024})
    assert len(bomba.getvalue()) < 10000
    rechazado(bomba, usuario, "descomprimido supera 1 MB", datos)


def test_bomba_repartida(tipo, usuario, datos, limites):
    limites(max_descomprimido_mb=1)
    partes = {f"{i}.pdf": b"0" * 400 * 1024 for i in range(3)}
    rechazado(hacer_zip(partes), usuario, "descomprimido supera", datos)


def test_demasiados_ficheros(tipo, usuario, datos, limites):
    limites(max_ficheros=2)
    zip_ = hacer_zip({f"{i}.pdf": PDF for i in range(3)})
    rechazado(zip_, usuario, "más de 2 ficheros", datos)


def test_zip_demasiado_grande(tipo, usuario, datos, limites, monkeypatch):
    monkeypatch.setattr(ingesta, "MB", 100)
    limites(max_zip_mb=1)
    rechazado(hacer_zip(), usuario, "Supera 1 MB", datos)


# --- Aceptación y extracción


def ingerir(usuario, ficheros=None, zip_=None, sustituye=False):
    envio = ingestar_zip(zip_ or hacer_zip(ficheros), NOMBRE, usuario, sustituye)
    extraer_envio(envio.pk)
    envio.refresh_from_db()
    return envio


def test_ingesta_completa(tipo, usuario, datos):
    zip_ = hacer_zip({"dir/a.pdf": PDF, "foto.jpg": b"\xff\xd8", "otro.zip": b"PK", "n.PDF": PDF})
    original = zip_.getvalue()
    envio = ingerir(usuario, zip_=zip_)
    assert envio.estado == "extraido"
    assert envio.archivo.read() == original
    assert envio.sha256 == ingesta.hashlib.sha256(original).hexdigest()
    estados = dict(envio.ficheros.values_list("ruta_original", "estado"))
    assert estados == {
        "dir/a.pdf": "pendiente", "foto.jpg": "no_procesado", "otro.zip": "no_procesado",
        "n.PDF": "pendiente",
    }  # fmt: skip
    for f in envio.ficheros.all():
        assert ingesta.huella(f.archivo.open()) == f.sha256
    # Los nombres recibidos no llegan al disco.
    assert not any("foto" in p.name or p.suffix == ".pdf" for p in almacenados(datos))
    nombres = ProcrastinateJob.objects.values_list("task_name", flat=True)
    assert sorted(n.rsplit(".")[-1] for n in nombres) == [
        "extraer_envio", "procesar_fichero", "procesar_fichero",
    ]  # fmt: skip
    assert Solicitud.objects.get().estado == "procesando"


def test_el_tipo_se_decide_por_el_contenido(tipo, usuario):
    envio = ingerir(usuario, {"sin_extension": PDF, "falso.pdf": b"hola"})
    assert dict(envio.ficheros.values_list("ruta_original", "estado")) == {
        "sin_extension": "pendiente", "falso.pdf": "no_procesado",
    }  # fmt: skip


def test_solo_ficheros_no_procesables_queda_revisable(tipo, usuario):
    ingerir(usuario, {"a.txt": b"hola"})
    assert Solicitud.objects.get().estado == "revisable"


@pytest.mark.parametrize("codificacion", ["cp850", "utf-8"])
def test_nombres_con_acentos_sin_marca_utf8(tipo, usuario, codificacion):
    nombre = "SOLICITUD_AÑO_Á.pdf".encode(codificacion)
    relleno = b"x" * len(nombre)
    contenido = hacer_zip({relleno.decode(): PDF}).getvalue().replace(relleno, nombre)
    envio = ingerir(usuario, zip_=io.BytesIO(contenido))
    assert envio.ficheros.get().ruta_original == "SOLICITUD_AÑO_Á.pdf"


def test_fichero_danado_no_bloquea_al_resto(tipo, usuario):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_STORED) as z:
        z.writestr("malo.pdf", b"%PDF-contenido-marcado")
        z.writestr("bueno.pdf", PDF)
    contenido = b.getvalue().replace(b"contenido-marcado", b"contenido-alterad")
    envio = ingerir(usuario, zip_=io.BytesIO(contenido))
    malo = envio.ficheros.get(ruta_original="malo.pdf")
    assert (malo.estado, malo.archivo.name, malo.sha256) == ("error", "", "")
    assert "dañado" in malo.error
    assert envio.ficheros.get(ruta_original="bueno.pdf").estado == "pendiente"


def test_metodo_de_compresion_desconocido(tipo, usuario):
    contenido = bytearray(hacer_zip().getvalue())
    central = contenido.index(b"PK\x01\x02")
    contenido[8:10] = contenido[central + 10 : central + 12] = struct.pack("<H", 97)
    envio = ingerir(usuario, zip_=io.BytesIO(contenido))
    assert envio.ficheros.get().estado == "error"


def test_limite_real_al_extraer(tipo, usuario, datos, limites):
    """El límite baja entre la subida y la extracción: no quedan restos."""
    envio = ingestar_zip(hacer_zip({"a.pdf": PDF, "b.pdf": b"x" * 2_000_000}), NOMBRE, usuario)
    limites(max_descomprimido_mb=1)
    extraer_envio(envio.pk)
    envio.refresh_from_db()
    assert envio.estado == "error" and "supera" in envio.error
    assert not Fichero.objects.exists()
    assert len(almacenados(datos)) == 1
    assert Solicitud.objects.get().estado == "error"


@pytest.mark.parametrize("partes", [[5000], [2500, 2500]])
def test_tamano_declarado_falso(tipo, usuario, datos, monkeypatch, partes):
    contenido = {f"{i}.pdf": b"x" * n for i, n in enumerate(partes)}
    envio = ingestar_zip(hacer_zip({"a.pdf": PDF} | contenido), NOMBRE, usuario)
    monkeypatch.setattr(ingesta, "MB", 4)  # 1000 MB pasan a ser 4000 bytes
    monkeypatch.setattr(ingesta, "revisar_zip", lambda a, n: [
        (i.filename, i) for i in zipfile.ZipFile(a).infolist()
    ])  # fmt: skip
    extraer_envio(envio.pk)
    envio.refresh_from_db()
    assert "supera el límite" in envio.error
    assert len(almacenados(datos)) == 1


def test_error_inesperado_al_extraer(tipo, usuario, datos, monkeypatch):
    envio = ingestar_zip(hacer_zip(), NOMBRE, usuario)
    envio.archivo.storage.delete(envio.archivo.name)
    extraer_envio(envio.pk)
    envio.refresh_from_db()
    assert envio.error == "Error interno al extraer el ZIP"


def test_error_al_guardar_no_deja_restos(tipo, usuario, datos, monkeypatch):
    def fallar(**_):
        raise RuntimeError("cola caída")

    monkeypatch.setattr("solicitudes.tasks.extraer_envio.defer", fallar)
    with pytest.raises(RuntimeError):
        ingestar_zip(hacer_zip(), NOMBRE, usuario)
    assert almacenados(datos) == []
    assert not Envio.objects.exists()


def test_extraer_dos_veces_no_duplica(tipo, usuario):
    envio = ingerir(usuario)
    extraer_envio(envio.pk)
    assert envio.ficheros.count() == 1


def test_segunda_subida_conserva_ambas(tipo, usuario, datos):
    uno = ingerir(usuario, {"a.pdf": PDF})
    dos = ingerir(usuario, {"b.pdf": PDF})
    assert (uno.version, dos.version) == (1, 2)
    assert uno.solicitud == dos.solicitud
    assert [f.ruta_original for f in uno.ficheros.all()] == ["a.pdf"]
    assert uno.archivo.name != dos.archivo.name
    assert len(almacenados(datos)) == 4


def test_un_envio_antiguo_no_cambia_el_estado(tipo, usuario):
    uno = ingerir(usuario)
    dos = ingerir(usuario, {"a.txt": b"hola"}, sustituye=True)
    assert uno.ficheros.get().estado == "pendiente"
    dos.solicitud.refresh_from_db()
    assert dos.solicitud.estado == "revisable"
    uno.estado = "error"
    uno.save()
    uno.solicitud.recalcular_estado()
    assert uno.solicitud.estado == "revisable"


@pytest.mark.django_db(transaction=True)
def test_subidas_simultaneas(datos):
    TipoExpediente.objects.create(codigo="001234", nombre="x")
    usuario = get_user_model().objects.create_user("ana", rol="gestor")
    errores = []
    salida = threading.Barrier(5)

    def subir():
        try:
            salida.wait()
            ingestar_zip(hacer_zip(), NOMBRE, usuario)
        except Exception as e:
            errores.append(e)
        finally:
            connection.close()

    hilos = [threading.Thread(target=subir) for _ in range(5)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert errores == []
    assert sorted(Envio.objects.values_list("version", flat=True)) == [1, 2, 3, 4, 5]


@pytest.mark.django_db(transaction=True)
def test_los_ficheros_se_encolan_tras_confirmar(datos, monkeypatch):
    """En el worker la cola usa otra conexión: solo ve lo confirmado."""
    TipoExpediente.objects.create(codigo="001234", nombre="x")
    usuario = get_user_model().objects.create_user("ana", rol="gestor")
    envio = ingestar_zip(hacer_zip({"a.pdf": PDF, "b.pdf": PDF}), NOMBRE, usuario)
    encolados = []

    def encolar(fichero_id):
        assert not connection.in_atomic_block
        encolados.append(fichero_id)

    monkeypatch.setattr("solicitudes.tasks.procesar_fichero.defer", encolar)
    extraer_envio(envio.pk)
    assert len(encolados) == 2


def test_repetir_la_extraccion_reencola_los_pendientes(tipo, usuario):
    envio = ingerir(usuario, {"a.pdf": PDF, "b.pdf": PDF})
    Fichero.objects.filter(ruta_original="b.pdf").update(estado="procesado")
    antes = ProcrastinateJob.objects.count()
    extraer_envio(envio.pk)
    assert ProcrastinateJob.objects.count() == antes + 1


@pytest.mark.django_db(transaction=True)
def test_worker_real_procesa_todos_los_ficheros(datos):
    from procrastinate.contrib.django import app

    from . import pdfs

    TipoExpediente.objects.create(codigo="001234", nombre="x")
    usuario = get_user_model().objects.create_user("ana", rol="gestor")
    contenido = {f"{i}.pdf": pdfs.pdf(pdfs.textual) for i in range(6)}
    for i in range(3):
        ingestar_zip(hacer_zip(contenido), f"2026-001234-00000{i}.zip", usuario)
    # Con wait=False el worker termina en cuanto la cola se vacía por un instante.
    while ProcrastinateJob.objects.filter(status="todo").exists():
        with app.replace_connector(app.connector.get_worker_connector()) as worker:
            worker.run_worker(
                wait=False, concurrency=4, install_signal_handlers=False, listen_notify=False
            )
    assert set(Fichero.objects.values_list("estado", flat=True)) == {"procesado"}
    assert Fichero.objects.count() == 18
    assert set(Solicitud.objects.values_list("estado", flat=True)) == {"revisable"}
