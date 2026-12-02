import logging

from procrastinate.contrib.django import app

log = logging.getLogger(__name__)


@app.task(queue="diagnostico")
def diagnostico(texto):
    """Comprueba de extremo a extremo que la cola y el worker funcionan."""
    log.info("Tarea de diagnóstico ejecutada: %s", texto)
    return texto
