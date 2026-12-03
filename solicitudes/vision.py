"""Imágenes de página para modelos con visión. Es opcional: ver ConfigLLM.vision."""

import base64
from functools import lru_cache

from configuracion.llm import LLMNoDisponible

# Así rechaza el servidor un contenido que no admite, también a través de LiteLLM.
RECHAZO = {400, 404, 413, 415, 422, 500}
AVISO = "El servidor ha rechazado las imágenes: se ha analizado solo el texto"
EN_MEMORIA = 20


class Vision:
    """Páginas de un documento que se pueden enviar como imagen.

    `dibujar` recibe el número de página y devuelve un JPEG, o None si no se puede.
    """

    def __init__(self, paginas, dibujar, config):
        self._paginas = set(paginas)
        self._dibujar = lru_cache(EN_MEMORIA)(dibujar)
        self.maximo = config.max_imagenes
        self.rechazada = False
        self.enviadas = set()

    @property
    def aviso(self):
        return AVISO if self.rechazada else ""

    @property
    def paginas(self):
        return set() if self.rechazada else self._paginas

    def partes(self, numero):
        """Parte del mensaje con la imagen de la página, si la hay."""
        if numero not in self.paginas:
            return []
        jpeg = self._dibujar(numero)
        if jpeg is None:
            return []
        self.enviadas.add(numero)
        url = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()
        return [{"type": "image_url", "image_url": {"url": url}}]


def elegir(numeros, maximo):
    """Las primeras y la última, que suelen bastar para saber qué es un documento."""
    if len(numeros) <= maximo:
        return set(numeros)
    return {*numeros[: maximo - 1], numeros[-1]}


def es_rechazo(error):
    return isinstance(error, LLMNoDisponible) and error.codigo in RECHAZO
