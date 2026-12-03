"""Variables de los prompts de informe."""

import re

VARIABLES = {
    "expediente": "número de expediente",
    "tipo_expediente": "nombre del tipo de expediente",
    "fecha": "fecha de generación",
    "documentos": "documentos esperados, los encontrados y sus datos",
    "faltan": "documentos obligatorios que faltan",
    "no_reconocidos": "documentos no reconocidos",
    "sin_analizar": "ficheros y documentos que no se han podido analizar",
    "informacion": "todo lo anterior",
}
# Con alguna de estas, el prompt ya incluye la información; si no, se añade al final.
DE_DATOS = {"documentos", "faltan", "no_reconocidos", "sin_analizar", "informacion"}
PREDEFINIDO = """Redacta un informe breve sobre la documentación de la solicitud.
Indica qué documentación obligatoria falta, los datos principales de cada documento y cualquier
incidencia que deba revisar una persona. No propongas una resolución."""

_VARIABLE = re.compile(r"\{\{\s*([^{}]*?)\s*\}\}")


class VariableDesconocida(Exception):
    def __init__(self, nombres):
        lista = ", ".join(f"{{{{{n}}}}}" for n in nombres)
        super().__init__(f"El prompt usa variables que no existen: {lista}")


def usadas(texto):
    return list(dict.fromkeys(_VARIABLE.findall(texto)))


def comprobar(texto):
    if desconocidas := [n for n in usadas(texto) if n not in VARIABLES]:
        raise VariableDesconocida(desconocidas)


def rellenar(texto, valores):
    """Sustituye en una sola pasada: lo que contengan los valores no se interpreta."""
    comprobar(texto)
    if not DE_DATOS & set(usadas(texto)):
        texto += "\n\n{{informacion}}"
    return _VARIABLE.sub(lambda m: valores[m[1]], texto)
