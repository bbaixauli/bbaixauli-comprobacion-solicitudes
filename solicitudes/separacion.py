"""Ficheros con varios documentos: dónde empieza cada uno.

Se guarda la primera página de cada documento, de modo que los rangos siempre cubren el fichero
entero, sin huecos ni solapes.
"""

from django.db import transaction
from pydantic import BaseModel

from configuracion.llm import RespuestaInvalida

from .analisis import _validar, bloques, pedir
from .models import Documento, Fichero

MINIMO_POR_PAGINA = 300
MAXIMO_POR_PAGINA = 1500

SEPARAR = """
El fichero contiene páginas de uno o varios documentos independientes, uno detrás de otro: por
ejemplo, un DNI, una solicitud y un certificado escaneados juntos. De cada página se muestra el
principio. Indica los números de las páginas en las que empieza un documento.
- Las páginas siguientes de un mismo documento, sus anexos y su reverso no empiezan uno nuevo.
- Ante la duda, no separes.
Páginas que debes valorar: {paginas}.{contexto}"""


class Inicios(BaseModel):
    inicios: list[int]


class NoSePuedeSeparar(Exception):
    """El mensaje se muestra al gestor."""


def detectar(paginas, config, registrar, vision=None):
    """Páginas en las que empieza un documento. Siempre incluye la primera."""
    paginas = list(paginas)
    por_pagina = min(
        MAXIMO_POR_PAGINA, max(MINIMO_POR_PAGINA, config.max_caracteres // max(len(paginas), 1))
    )
    muestras = [(n, t.strip()[:por_pagina]) for n, t in paginas]
    inicios, anterior = {paginas[0][0]}, None
    for bloque in bloques(muestras, config.max_caracteres, vision):
        propias = [n for n, _ in bloque]
        contexto = ""
        if anterior is not None:
            # Para saber si la primera página continúa lo anterior.
            contexto = f"\nLa página {anterior[0]} es solo contexto: ya se ha valorado."
            bloque = [anterior, *bloque]
        esquema = {
            "type": "object",
            "properties": {"inicios": {"type": "array", "items": {"type": "integer"}}},
            "required": ["inicios"],
            "additionalProperties": False,
        }

        def validar(datos, propias=propias, previa=anterior):
            r = set(_validar(Inicios, datos).inicios)
            if not r <= {*propias, *([previa[0]] if previa else [])}:
                raise RespuestaInvalida("El modelo ha indicado páginas que no existen")
            return r & set(propias)

        instrucciones = SEPARAR.format(paginas=", ".join(map(str, propias)), contexto=contexto)
        inicios |= pedir(
            config, "separar", instrucciones, bloque, esquema, validar, registrar, vision,
            # La página de contexto no debe ocupar el sitio de una imagen por valorar.
            solo_texto=set() if anterior is None else {anterior[0]},
        )  # fmt: skip
        anterior = bloque[-1]
    return sorted(inicios)


def rangos(inicios, total):
    """[(inicio, fin)] a partir de las primeras páginas. Una sola: el fichero entero."""
    if not inicios or inicios[0] != 1 or sorted(set(inicios)) != list(inicios):
        raise NoSePuedeSeparar("Las páginas de inicio no son válidas")
    if inicios[-1] > total:
        raise NoSePuedeSeparar(f"El fichero solo tiene {total} páginas")
    if len(inicios) == 1:
        return [(None, None)]
    return list(zip(inicios, [n - 1 for n in inicios[1:]] + [total], strict=True))


def inicios_actuales(fichero):
    return sorted(d.pagina_inicio or 1 for d in fichero.documentos.all())


def con_trabajo(documento):
    """Si borrarlo perdería algo que ha hecho una persona."""
    return (
        documento.tipo_corregido
        or documento.reemplazado_por_id is not None
        or documento.correcciones.exists()
        or documento.reemplaza_a.exists()
    )


@transaction.atomic
def aplicar(fichero, inicios, manual, confirmar=False):
    """Ajusta los documentos del fichero. Devuelve los que hay que analizar.

    Los que conservan su rango no se tocan; los que empiezan en la misma página conservan sus
    correcciones.
    """
    from .tasks import preparar_analisis

    fichero = Fichero.objects.select_for_update().get(pk=fichero.pk)
    nuevos = rangos(inicios, fichero.num_paginas or 0)
    actuales = {d.pagina_inicio or 1: d for d in fichero.documentos.select_for_update()}
    sobran = [d for inicio, d in actuales.items() if inicio not in inicios]
    if any(con_trabajo(d) for d in sobran) and not confirmar:
        raise NoSePuedeSeparar(
            "Se perderían correcciones de documentos que dejan de existir. Confírmalo"
        )
    for d in sobran:
        d.delete()
    analizar = []
    for inicio, fin in nuevos:
        d = actuales.get(inicio or 1)
        if d is None:
            d = Documento.objects.create(fichero=fichero, pagina_inicio=inicio, pagina_fin=fin)
        elif (d.pagina_inicio, d.pagina_fin) == (inicio, fin):
            continue
        else:
            Documento.objects.filter(pk=d.pk).update(pagina_inicio=inicio, pagina_fin=fin)
            preparar_analisis(d)
        analizar.append(d)
    Fichero.objects.filter(pk=fichero.pk).update(separacion_manual=manual)
    return analizar


def se_puede_detectar(documento):
    """Solo ficheros sin separar de los que nadie ha decidido ni corregido nada."""
    fichero = documento.fichero
    return (
        documento.pagina_inicio is None
        and (fichero.num_paginas or 0) > 1
        and not fichero.separacion_manual
        and not con_trabajo(documento)
    )
