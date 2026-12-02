import logging
import tempfile

from procrastinate.contrib.django import app

from configuracion.models import LimitesSubida

from . import ingesta, ocr
from .models import Documento, Envio, Fichero, Pagina

log = logging.getLogger(__name__)


@app.task(queue="diagnostico")
def diagnostico(texto):
    """Comprueba de extremo a extremo que la cola y el worker funcionan."""
    log.info("Tarea de diagnóstico ejecutada: %s", texto)
    return texto


@app.task(queue="ingesta")
def extraer_envio(envio_id):
    envio = Envio.objects.select_related("solicitud").get(pk=envio_id)
    try:
        if envio.estado == Envio.Estado.PENDIENTE:
            ingesta.extraer(envio)
        # Después de confirmar: en el worker la cola usa otra conexión y, dentro de la
        # transacción, la tarea podría empezar antes de que el fichero exista. Si se repite
        # la extracción, se vuelven a encolar los pendientes; procesar dos veces es inocuo.
        for fichero in envio.ficheros.filter(estado=Fichero.Estado.PENDIENTE):
            procesar_fichero.defer(fichero_id=fichero.pk)
    except ingesta.ErrorIngesta as e:
        _error(envio, str(e))
    except Exception:
        log.exception("Error al extraer el envío %s", envio_id)
        _error(envio, "Error interno al extraer el ZIP")
    envio.solicitud.recalcular_estado()


@app.task(queue="ingesta")
def procesar_fichero(fichero_id):
    # La actualización condicional impide que dos tareas procesen el mismo fichero.
    E = Fichero.Estado
    if not Fichero.objects.filter(pk=fichero_id, estado=E.PENDIENTE).update(
        estado=E.PROCESANDO, error=""
    ):
        return
    fichero = Fichero.objects.select_related("envio__solicitud").get(pk=fichero_id)
    try:
        _leer(fichero)
        fichero.estado = E.PROCESADO
    except ocr.ErrorLectura as e:
        fichero.estado, fichero.error = E.ERROR, str(e)
    except Exception:
        log.exception("Error al procesar el fichero %s", fichero_id)
        fichero.estado, fichero.error = E.ERROR, "Error interno al procesar el fichero"
    fichero.save(update_fields=["estado", "error", "num_paginas"])
    fichero.envio.solicitud.recalcular_estado()


def _leer(fichero):
    with fichero.archivo.open() as archivo:
        if ingesta.huella(archivo) != fichero.sha256:
            raise ocr.ErrorLectura("El fichero guardado no coincide con el original")
    ruta = fichero.archivo.path
    fichero.num_paginas = ocr.numero_paginas(ruta)
    maximo = LimitesSubida.actual().max_paginas
    if fichero.num_paginas > maximo:
        raise ocr.ErrorLectura(f"El PDF tiene más de {maximo} páginas")
    fichero.paginas.all().delete()
    fallidas = []
    with tempfile.TemporaryDirectory() as carpeta:
        for numero in range(1, fichero.num_paginas + 1):
            pagina = Pagina(fichero=fichero, numero=numero)
            try:
                nativo, reconocido = ocr.leer_pagina(ruta, numero, carpeta)
            except ocr.ErrorLectura as e:
                pagina.origen, pagina.error = Pagina.Origen.ERROR, str(e)
                fallidas.append(str(numero))
            else:
                pagina.texto_nativo, pagina.texto_ocr = nativo, reconocido or ""
                if reconocido is None:
                    pagina.origen = Pagina.Origen.NATIVO
                else:
                    pagina.origen = Pagina.Origen.MIXTO if nativo else Pagina.Origen.OCR
            pagina.save()
    Documento.objects.get_or_create(fichero=fichero, pagina_inicio=None, pagina_fin=None)
    if fallidas:
        raise ocr.ErrorLectura(f"No se han podido leer las páginas: {', '.join(fallidas)}")


def _error(envio, mensaje):
    envio.estado, envio.error = Envio.Estado.ERROR, mensaje
    envio.save(update_fields=["estado", "error"])
