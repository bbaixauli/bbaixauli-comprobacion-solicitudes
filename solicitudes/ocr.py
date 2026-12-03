"""Texto de cada página, aislando en subprocesos lo que toca contenido no confiable."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from django.conf import settings

TIEMPO_LECTURA = 60
TIEMPO_OCR = 180


class ErrorLectura(Exception):
    """El mensaje se muestra al gestor."""


def _ejecutar(orden, tiempo):
    # Entorno mínimo: estos procesos no deben heredar claves ni contraseñas.
    entorno = {k: os.environ[k] for k in ("PATH", "TESSDATA_PREFIX", "LANG") if k in os.environ}
    entorno["OMP_THREAD_LIMIT"] = "1"
    try:
        r = subprocess.run(  # noqa: S603
            orden,
            capture_output=True,
            timeout=tiempo,
            env=entorno,
            cwd=settings.BASE_DIR,
            stdin=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired as e:
        raise ErrorLectura("Se ha superado el tiempo máximo de proceso") from e
    if r.returncode != 0:
        raise ErrorLectura("No se ha podido procesar el contenido")
    return r.stdout.decode("utf-8", "replace")


def _extraer(*args):
    salida = _ejecutar(
        [sys.executable, "-m", "solicitudes.extraccion", *map(str, args)], TIEMPO_LECTURA
    )
    try:
        resultado = json.loads(salida)
    except ValueError as e:
        raise ErrorLectura("No se ha podido procesar el contenido") from e
    if "error" in resultado:
        raise ErrorLectura(resultado["error"])
    return resultado


def limpiar(texto):
    """PostgreSQL no admite NUL ni sustitutos sueltos."""
    texto = texto.replace("\0", "").replace("\r\n", "\n").replace("\f", "\n")
    return texto.encode("utf-8", "replace").decode().strip()


def numero_paginas(ruta):
    return _extraer("info", ruta)["paginas"]


def imagen_pagina(ruta, numero):
    """PNG de una página, para verla sin abrir el PDF en el navegador."""
    with tempfile.TemporaryDirectory() as carpeta:
        imagen = Path(carpeta) / "pagina.png"
        _extraer("imagen", ruta, numero, imagen)
        return imagen.read_bytes()


def leer_pagina(ruta, numero, carpeta):
    """Devuelve (texto nativo, texto de OCR o None si no hacía falta)."""
    imagen = Path(carpeta) / f"{numero}.png"
    try:
        r = _extraer("pagina", ruta, numero, imagen)
        nativo, reconocido = limpiar(r["texto"]), None
        if r["ocr"]:
            # psm 1: detecta también la orientación de la página.
            orden = ["tesseract", str(imagen), "-", "-l", settings.OCR_IDIOMAS, "--psm", "1"]
            reconocido = limpiar(_ejecutar(orden, TIEMPO_OCR))
        return nativo, reconocido
    finally:
        imagen.unlink(missing_ok=True)
