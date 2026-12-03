"""Resumen y respuesta a la pregunta de un documento. Son un dato más, marcado como automático."""

from pydantic import BaseModel, Field

from configuracion.llm import LLMNoDisponible, RespuestaInvalida

from .analisis import MAX_CITA, SinTexto, Valor, _legibles, _localizar, _validar, bloques, pedir
from .contraste import sin_respaldo
from .validadores import compactar, parrafo

# No pueden coincidir con la clave de un campo: estas empiezan por letra.
RESUMEN, RESPUESTA = "_resumen", "_respuesta"
AUTOMATICOS = ("resumen", "respuesta")
MAX_TEXTO = 2000
MAX_CITAS = 3

RESUMIR = """
Es un documento de tipo «{tipo}». {descripcion}
Resume su contenido en un único párrafo de 120 palabras como máximo. Usa solo lo que dice el
documento, sin valorarlo ni añadir información."""

PREGUNTAR = """
Es un documento de tipo «{tipo}». {descripcion}
Responde a esta pregunta usando solo lo que dice el documento, en un párrafo breve:
{pregunta}
Indica hasta {citas} citas: fragmentos literales y breves del documento que respaldan la respuesta,
con su número de página. Si el documento no permite responder, devuelve null y ninguna cita."""

COMBINAR = """
El texto contiene resultados parciales de un mismo documento de tipo «{tipo}», por partes.
{objetivo}
Usa solo esos resultados y redacta un único párrafo."""


class Texto(BaseModel):
    texto: str


class Cita(BaseModel):
    pagina: int | None = None
    cita: str = ""


class Respuesta(BaseModel):
    respuesta: str | None = None
    citas: list[Cita] = Field(default_factory=list)


ESQUEMA_TEXTO = {
    "type": "object",
    "properties": {"texto": {"type": "string"}},
    "required": ["texto"],
    "additionalProperties": False,
}
ESQUEMA_RESPUESTA = {
    "type": "object",
    "properties": {
        "respuesta": {"type": ["string", "null"]},
        "citas": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "pagina": {"type": ["integer", "null"]},
                    "cita": {"type": "string"},
                },
                "required": ["pagina", "cita"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["respuesta", "citas"],
    "additionalProperties": False,
}


def _limpio(texto, maximo=MAX_TEXTO):
    return parrafo((texto or "").replace("\0", ""))[:maximo]


def _pedir_texto(instrucciones, paginas, config, registrar, operacion, vision=None):
    def validar(datos):
        texto = _limpio(_validar(Texto, datos).texto)
        if not texto:
            raise RespuestaInvalida("El modelo ha devuelto un texto vacío")
        return texto

    return pedir(
        config, operacion, instrucciones, paginas, ESQUEMA_TEXTO, validar, registrar, vision
    )


def _combinar(textos, tipo, objetivo, config, registrar, operacion):
    """Reduce los textos parciales a uno. Se acortan para que siempre converja."""
    instrucciones = COMBINAR.format(tipo=tipo.nombre, objetivo=objetivo)
    while len(textos) > 1:
        cortos = [(n, t[: config.max_caracteres // 3]) for n, t in enumerate(textos, 1)]
        textos = [
            _pedir_texto(instrucciones, bloque, config, registrar, operacion)
            for bloque in bloques(cortos, config.max_caracteres)
        ]
    return textos[0]


def resumir(paginas, tipo, config, registrar, vision=None):
    instrucciones = RESUMIR.format(tipo=tipo.nombre, descripcion=tipo.descripcion)
    textos = []
    for b in bloques(paginas, config.max_caracteres, vision):
        try:
            textos.append(_pedir_texto(instrucciones, b, config, registrar, "resumir", vision))
        except SinTexto:
            continue
    if not textos:
        raise SinTexto()
    texto = _combinar(textos, tipo, "Resume el documento completo.", config, registrar, "resumir")
    return Valor(RESUMEN, "Resumen", "resumen", 1000, literal=texto, valor=texto, valido=True)


def responder(paginas, tipo, config, registrar, vision=None):
    v = Valor(RESPUESTA, tipo.pregunta, "respuesta", 1001)
    instrucciones = PREGUNTAR.format(
        tipo=tipo.nombre, descripcion=tipo.descripcion, pregunta=tipo.pregunta, citas=MAX_CITAS
    )
    compactos = {}
    for numero, texto in paginas:
        compactos[numero] = compactos.get(numero, "") + compactar(texto)
    textos, citas = [], []
    for bloque in bloques(paginas, config.max_caracteres, vision):
        try:
            r = pedir(
                config, "responder", instrucciones, bloque, ESQUEMA_RESPUESTA,
                lambda datos: _validar(Respuesta, datos), registrar, vision,
            )  # fmt: skip
        except SinTexto:
            continue
        texto = _limpio(r.respuesta)
        if not texto or texto.lower() in ("null", "none"):
            continue
        textos.append(texto)
        for c in r.citas:
            cita = _limpio(c.cita, MAX_CITA)
            if pagina := _localizar(cita, c.pagina, compactos):
                citas.append((pagina, cita))
    if not textos:
        return v
    v.literal = v.valor = _combinar(
        textos, tipo, f"Responde a: {tipo.pregunta}", config, registrar, "responder"
    )
    v.valido = True
    if citas := list(dict.fromkeys(citas))[:MAX_CITAS]:
        v.pagina, v.cita = citas[0][0], "\n".join(f"{c} (pág. {p})" for p, c in citas)
        v.cita_verificada = True
    else:
        v.problema = "Sin citas comprobadas en el documento"
    return v


def valorar(paginas, tipo, config, registrar, vision=None):
    """Lo que tenga activado el tipo. Un fallo aquí no hace perder los campos extraídos."""
    if not _legibles(paginas, vision):
        return []
    fuente = "\n".join(t for _, t in paginas)
    pedidos = []
    if tipo.generar_resumen:
        pedidos.append((resumir, Valor(RESUMEN, "Resumen", "resumen", 1000)))
    if tipo.pregunta:
        pedidos.append((responder, Valor(RESPUESTA, tipo.pregunta, "respuesta", 1001)))
    valores = []
    for funcion, vacio in pedidos:
        try:
            v = funcion(paginas, tipo, config, registrar, vision)
        except LLMNoDisponible as e:
            v = vacio
            v.problema = f"No se ha podido generar: {e}"
        if datos := sin_respaldo(v.valor, fuente):
            donde = "el texto reconocido" if vision and vision.enviadas else "el documento"
            aviso = f"Datos que no figuran en {donde}: {', '.join(datos)}"
            v.problema = ". ".join(t for t in (v.problema, aviso) if t)
        valores.append(v)
    return valores
