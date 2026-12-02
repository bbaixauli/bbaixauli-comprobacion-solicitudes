"""Entrada de un ZIP, sea desde la web o, más adelante, desde un script."""

import hashlib
import logging
import re
import stat
import unicodedata
import zipfile
import zlib
from pathlib import PurePosixPath

from django.core.files.base import File
from django.core.files.temp import NamedTemporaryFile
from django.db import transaction
from django.db.models import Max

from configuracion.models import LimitesSubida, TipoExpediente

from .models import Envio, Fichero, Solicitud

log = logging.getLogger(__name__)
MB = 1024 * 1024
BLOQUE = MB
NUMERO = re.compile(r"[0-9]{4}-[0-9]{6}-[0-9]{6}")
IGNORADOS = {".ds_store", "thumbs.db", "desktop.ini"}


class ErrorIngesta(Exception):
    """El mensaje se muestra al gestor."""


def numero_expediente(nombre):
    nombre = nombre.replace("\\", "/").rsplit("/", 1)[-1]
    encontrado = NUMERO.match(nombre)
    if not encontrado or not nombre.lower().endswith(".zip") or nombre[encontrado.end()].isalnum():
        raise ErrorIngesta("El nombre debe empezar por AAAA-TTTTTT-NNNNNN y terminar en .zip")
    return encontrado.group()


def huella(archivo):
    h = hashlib.sha256()
    archivo.seek(0)
    while bloque := archivo.read(BLOQUE):
        h.update(bloque)
    archivo.seek(0)
    return h.hexdigest()


def _nombre(info):
    """Nombre de la entrada. Sin la marca UTF-8, Windows en español usa la página 850."""
    nombre = info.orig_filename
    if not info.flag_bits & 0x800:
        datos = nombre.encode("cp437", "replace")
        try:
            nombre = datos.decode("utf-8")
        except UnicodeDecodeError:
            nombre = datos.decode("cp850")
    return unicodedata.normalize("NFC", nombre.replace("\\", "/"))


def revisar_zip(archivo, limites):
    """Comprueba el índice del ZIP y devuelve [(ruta, entrada)] de sus ficheros."""
    try:
        with zipfile.ZipFile(archivo) as z:
            entradas = z.infolist()
    except (zipfile.BadZipFile, zlib.error, ValueError, EOFError, OSError, NotImplementedError):
        raise ErrorIngesta("El fichero no es un ZIP válido o está dañado") from None
    ficheros, vistos, total = [], set(), 0
    for info in entradas:
        ruta = _nombre(info)
        partes = ruta.split("/")
        if (
            ruta.startswith("/")
            or ".." in partes
            or re.match(r"[A-Za-z]:", ruta)
            or any(unicodedata.category(ch) in ("Cc", "Cs") for ch in ruta)
            or stat.S_ISLNK(info.external_attr >> 16)
        ):
            raise ErrorIngesta("El ZIP contiene rutas no permitidas")
        if info.flag_bits & 0x1:
            raise ErrorIngesta("El ZIP está cifrado")
        if ruta.endswith("/"):
            continue
        if partes[0] == "__MACOSX" or partes[-1].lower() in IGNORADOS:
            continue
        ruta = str(PurePosixPath(ruta))
        if len(ruta) > 1024:
            raise ErrorIngesta("El ZIP contiene rutas demasiado largas")
        if ruta in vistos:
            raise ErrorIngesta("El ZIP contiene ficheros con el mismo nombre")
        vistos.add(ruta)
        total += info.file_size
        ficheros.append((ruta, info))
        if len(ficheros) > limites.max_ficheros:
            raise ErrorIngesta(f"El ZIP tiene más de {limites.max_ficheros} ficheros")
        if total > limites.max_descomprimido_mb * MB:
            raise ErrorIngesta(f"El ZIP descomprimido supera {limites.max_descomprimido_mb} MB")
    if not ficheros:
        raise ErrorIngesta("El ZIP está vacío")
    return ficheros


def ingestar_zip(archivo, nombre, usuario):
    """Valida y guarda un ZIP. La extracción y el OCR se hacen en segundo plano."""
    from .tasks import extraer_envio

    numero = numero_expediente(nombre)
    limites = LimitesSubida.actual()
    archivo.seek(0, 2)
    if archivo.tell() > limites.max_zip_mb * MB:
        raise ErrorIngesta(f"El ZIP supera {limites.max_zip_mb} MB")
    tipo = TipoExpediente.objects.filter(codigo=numero[5:11]).first()
    if tipo is None:
        raise ErrorIngesta(f"El tipo de expediente {numero[5:11]} no está configurado")
    if not tipo.activo:
        raise ErrorIngesta(f"El tipo de expediente {numero[5:11]} no está activo")
    archivo.seek(0)
    revisar_zip(archivo, limites)
    sha = huella(archivo)

    envio = Envio(nombre_original=nombre[-255:], sha256=sha, usuario=usuario)
    try:
        with transaction.atomic():
            Solicitud.objects.get_or_create(numero=numero)
            # El bloqueo evita dos envíos simultáneos con la misma versión.
            solicitud = Solicitud.objects.select_for_update().get(numero=numero)
            ultima = solicitud.envios.aggregate(v=Max("version"))["v"] or 0
            envio.solicitud, envio.version = solicitud, ultima + 1
            envio.archivo.save("envio.zip", File(archivo), save=False)
            envio.save()
            solicitud.estado = Solicitud.Estado.PROCESANDO
            solicitud.save(update_fields=["estado"])
            extraer_envio.defer(envio_id=envio.pk)
    except BaseException:
        if envio.archivo:
            envio.archivo.storage.delete(envio.archivo.name)
        raise
    log.info("Envío %s de %s recibido por el usuario %s", envio.version, numero, usuario.pk)
    return envio


def extraer(envio):
    """Extrae los ficheros, todo o nada. Uno dañado queda en error sin impedir el resto."""
    limites = LimitesSubida.actual()
    restante = limites.max_descomprimido_mb * MB
    creados = []
    try:
        with envio.archivo.open() as archivo, transaction.atomic():
            entradas = revisar_zip(archivo, limites)
            with zipfile.ZipFile(archivo) as z:
                for ruta, info in entradas:
                    fichero = Fichero(envio=envio, ruta_original=ruta)
                    creados.append(fichero)
                    try:
                        restante -= _extraer_uno(z, info, fichero, restante)
                    except (
                        zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError,
                    ):  # fmt: skip
                        fichero.estado = Fichero.Estado.ERROR
                        fichero.error = "El fichero está dañado dentro del ZIP"
                    fichero.save()
            envio.estado = Envio.Estado.EXTRAIDO
            envio.save(update_fields=["estado"])
    except BaseException:
        for fichero in creados:
            if fichero.archivo:
                fichero.archivo.storage.delete(fichero.archivo.name)
        raise


def _extraer_uno(z, info, fichero, restante):
    h, escrito = hashlib.sha256(), 0
    with NamedTemporaryFile() as temporal:
        with z.open(info) as origen:
            while bloque := origen.read(BLOQUE):
                escrito += len(bloque)
                # El tamaño declarado en el índice puede ser falso.
                if escrito > restante:
                    raise ErrorIngesta("El ZIP descomprimido supera el límite")
                h.update(bloque)
                temporal.write(bloque)
        temporal.seek(0)
        cabecera = temporal.read(1024)
        temporal.seek(0)
        fichero.sha256 = h.hexdigest()
        if b"%PDF-" not in cabecera:
            fichero.estado = Fichero.Estado.NO_PROCESADO
        fichero.archivo.save("fichero", File(temporal), save=False)
    return escrito
