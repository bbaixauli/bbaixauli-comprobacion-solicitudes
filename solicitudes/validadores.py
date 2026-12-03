"""Normaliza y valida los valores extraídos. Es código, no depende del LLM."""

import datetime
import re
import unicodedata
from decimal import Decimal, InvalidOperation

LETRAS_NIF = "TRWAGMYFPDXBNJZSQVHLCKE"
MESES = {
    nombre: numero
    for numero, nombres in enumerate(
        [
            "enero gener", "febrero febrer", "marzo marc", "abril", "mayo maig", "junio juny",
            "julio juliol", "agosto agost", "septiembre setiembre setembre", "octubre",
            "noviembre novembre", "diciembre desembre",
        ],
        1,
    )
    for nombre in nombres.split()
}  # fmt: skip


class ValorInvalido(Exception):
    pass


def sin_acentos(texto):
    descompuesto = unicodedata.normalize("NFKD", texto.casefold())
    return "".join(ch for ch in descompuesto if not unicodedata.combining(ch))


def compactar(texto):
    """Solo letras y cifras, sin acentos: compara textos con distinto espaciado u OCR."""
    return "".join(ch for ch in sin_acentos(texto) if ch.isalnum())


def nif(texto):
    valor = re.sub(r"[\s.\-]", "", texto.upper())
    valor = re.sub(r"^ES(?=[0-9A-Z]{9}$)", "", valor)
    if re.fullmatch(r"[0-9]{8}[A-Z]", valor):
        valido = LETRAS_NIF[int(valor[:8]) % 23] == valor[8]
    elif re.fullmatch(r"[XYZ][0-9]{7}[A-Z]", valor):
        numero = str("XYZ".index(valor[0])) + valor[1:8]
        valido = LETRAS_NIF[int(numero) % 23] == valor[8]
    elif re.fullmatch(r"[KLM][0-9]{7}[A-Z]", valor):
        valido = LETRAS_NIF[int(valor[1:8]) % 23] == valor[8] or _control_cif(valor)
    elif re.fullmatch(r"[ABCDEFGHJNPQRSUVW][0-9]{7}[0-9A-J]", valor):
        valido = _control_cif(valor)
    else:
        raise ValorInvalido("No tiene formato de NIF, NIE o CIF")
    if not valido:
        raise ValorInvalido("El dígito o letra de control no es correcto")
    return valor


def _control_cif(valor):
    pares = sum(int(d) for d in valor[2:8:2])
    impares = sum(sum(map(int, str(int(d) * 2))) for d in valor[1:8:2])
    control = (10 - (pares + impares) % 10) % 10
    letra = "JABCDEFGHI"[control]
    if valor[0] in "PQRSNWKLM":
        return valor[8] == letra
    if valor[0] in "ABEH":
        return valor[8] == str(control)
    return valor[8] in (letra, str(control))


def iban(texto):
    valor = re.sub(r"[\s.\-]", "", texto.upper())
    valor = re.sub(r"^IBAN:?", "", valor)
    if not re.fullmatch(r"[A-Z]{2}[0-9]{2}[0-9A-Z]{11,30}", valor):
        raise ValorInvalido("No tiene formato de IBAN")
    if valor.startswith("ES") and not re.fullmatch(r"ES[0-9]{22}", valor):
        raise ValorInvalido("Un IBAN español tiene 24 caracteres")
    if int("".join(str(int(ch, 36)) for ch in valor[4:] + valor[:4])) % 97 != 1:
        raise ValorInvalido("Los dígitos de control no son correctos")
    return valor


def fecha(texto):
    valor = sin_acentos(texto).strip()
    if m := re.fullmatch(r"([0-9]{4})[-/.]([0-9]{1,2})[-/.]([0-9]{1,2})", valor):
        partes = m.groups()
    elif m := re.fullmatch(r"([0-9]{1,2})\s*[-/. ]\s*([0-9]{1,2})\s*[-/. ]\s*([0-9]{4})", valor):
        partes = m.groups()[::-1]
    elif m := re.search(
        r"\b([0-9]{1,2})\s*(?:de\s+|d['’]\s*)?([a-z]+)\s*(?:de[l]?\s+)?([0-9]{4})\b", valor
    ):
        if m[2] not in MESES:
            raise ValorInvalido("No se reconoce el mes")
        partes = (m[3], MESES[m[2]], m[1])
    elif re.fullmatch(r"[0-9]{1,2}[-/.][0-9]{1,2}[-/.][0-9]{2}", valor):
        raise ValorInvalido("El año tiene solo dos cifras")
    else:
        raise ValorInvalido("No se reconoce la fecha")
    try:
        return datetime.date(*map(int, partes)).isoformat()
    except ValueError as e:
        raise ValorInvalido("La fecha no existe") from e


def numero(texto):
    valor = re.sub(r"(?i)(€|euros?|eur)", "", texto)
    valor = re.sub(r"[\s']", "", valor)
    if not re.fullmatch(r"[-+]?[0-9][0-9.,]*", valor):
        raise ValorInvalido("No es un número")
    coma, punto = valor.rfind(","), valor.rfind(".")
    if coma >= 0 and punto >= 0:
        miles = "." if coma > punto else ","
        valor = valor.replace(miles, "").replace(",", ".")
    elif re.fullmatch(r"[-+]?[0-9]{1,3}(\.[0-9]{3})+", valor):
        valor = valor.replace(".", "")  # 1.234 son mil doscientos treinta y cuatro
    else:
        valor = valor.replace(",", ".")
    try:
        return format(Decimal(valor), "f")
    except InvalidOperation as e:
        raise ValorInvalido("No es un número") from e


def importe(texto):
    valor = Decimal(numero(texto))
    if abs(valor) >= Decimal(10) ** 15:
        raise ValorInvalido("El importe es demasiado grande")
    return format(valor.quantize(Decimal("0.01")), "f")


def si_no(texto):
    valor = compactar(texto)
    if valor in ("si", "s", "yes", "true", "x", "marcado"):
        return "Sí"
    if valor in ("no", "n", "false", "sinmarcar"):
        return "No"
    raise ValorInvalido("No es sí o no")


def parrafo(valor):
    return " ".join(valor.split())


def texto(valor):
    return parrafo(valor)


VALIDADORES = {
    "texto": texto,
    "fecha": fecha,
    "importe": importe,
    "numero": numero,
    "si_no": si_no,
    "nif": nif,
    "iban": iban,
    "resumen": parrafo,
    "respuesta": parrafo,
}
