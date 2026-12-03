import base64
import io
import json
import logging
import re
import secrets
import time
from contextlib import contextmanager
from dataclasses import dataclass

import httpx2
import openai
from django.db import connection
from PIL import Image, ImageDraw, ImageFont

from config.diagnostico import TIEMPO, causa, diagnosticar_url
from config.tls import CANoValida, contexto
from cuentas.cifrado import ErrorCifrado

log = logging.getLogger(__name__)
INTENTOS = 3
ESPERAS = (2, 8)
# Espacio de los bloqueos consultivos de PostgreSQL que limitan las llamadas simultáneas.
BLOQUEO = 74100


class LLMNoDisponible(Exception):
    """El mensaje se muestra al usuario: no debe contener secretos ni documentos."""

    def __init__(self, mensaje, transitorio=False, codigo=None):
        super().__init__(mensaje)
        self.transitorio = transitorio
        self.codigo = codigo  # HTTP, si el servidor ha contestado con un error


class RespuestaInvalida(LLMNoDisponible):
    """El modelo ha contestado, pero no lo que se le pide."""

    def __init__(self, mensaje="El modelo no ha respondido en el formato esperado"):
        super().__init__(mensaje, transitorio=True)


@dataclass
class Llamada:
    """Traza de una llamada. No guarda textos."""

    operacion: str
    modelo: str
    intento: int = 1
    tokens_entrada: int | None = None
    tokens_salida: int | None = None
    imagenes: int = 0
    duracion_ms: int = 0
    error: str = ""


def _cliente_http(config):
    verificar = contexto(config.ca_pem, config.ca_sistema, config.tls_estricto)
    entorno = config.proxy_modo == "entorno"
    return httpx2.Client(
        verify=verificar,
        timeout=config.tiempo_maximo,
        # Sin redirecciones: la clave y los documentos solo van a la URL configurada.
        follow_redirects=False,
        trust_env=entorno,
        proxy=None if entorno else config.proxy() or None,
    )


def crear_cliente(config):
    """Cliente OpenAI contra el proxy. Quien lo crea debe cerrarlo (usar con `with`)."""
    return openai.OpenAI(
        base_url=config.url,
        api_key=config.clave,
        timeout=config.tiempo_maximo,
        max_retries=0,
        http_client=_cliente_http(config),
    )


def diagnosticar(config):
    """Informe de la conexión, sin usar la clave."""

    def pedir():
        with _cliente_http(config) as c:
            return c.get(config.url.rstrip("/") + "/models", timeout=TIEMPO).status_code

    return diagnosticar_url(
        config.url,
        config.proxy(),
        lambda estricto: contexto(config.ca_pem, config.ca_sistema, estricto),
        config.tls_estricto,
        pedir,
    )


@contextmanager
def _errores():
    try:
        yield
    except LLMNoDisponible:
        raise
    except ErrorCifrado as e:
        raise LLMNoDisponible(str(e)) from e
    except CANoValida as e:
        raise LLMNoDisponible(str(e)) from e
    except openai.APITimeoutError as e:
        raise LLMNoDisponible("El servidor no ha respondido a tiempo", True) from e
    except openai.APIConnectionError as e:
        raise LLMNoDisponible(f"No se puede conectar con el servidor: {causa(e)}", True) from e
    except openai.APIStatusError as e:
        transitorio = e.status_code in (408, 409, 429) or e.status_code >= 500
        raise LLMNoDisponible(_mensaje_http(e.status_code), transitorio, e.status_code) from e
    except (openai.OpenAIError, ValueError, TypeError) as e:
        log.warning("Respuesta inesperada del LLM: %s", type(e).__name__)
        raise LLMNoDisponible(
            "La respuesta no tiene el formato esperado. Revisa la URL base"
        ) from e


def _mensaje_http(codigo):
    if codigo in (401, 403):
        return f"Clave incorrecta o sin permiso para el modelo (HTTP {codigo})"
    if 300 <= codigo < 400:
        return f"El servidor redirige a otra dirección (HTTP {codigo}). Revisa la URL base"
    if codigo in (400, 404):
        return (
            f"El servidor rechaza la petición (HTTP {codigo}). Revisa la URL base, el modelo, "
            "el formato de salida y el tamaño máximo de texto"
        )
    if codigo == 429:
        return "El servidor está saturado o se ha superado el límite (HTTP 429)"
    return f"El servidor ha devuelto un error (HTTP {codigo})"


@contextmanager
def _turno(config):
    """Espera un hueco entre las llamadas simultáneas permitidas, también entre procesos.

    Los bloqueos se liberan solos si el proceso muere.
    """
    with connection.cursor() as cursor:
        while True:
            for hueco in range(config.concurrencia):
                cursor.execute("SELECT pg_try_advisory_lock(%s, %s)", [BLOQUEO, hueco])
                if cursor.fetchone()[0]:
                    try:
                        yield
                    finally:
                        cursor.execute("SELECT pg_advisory_unlock(%s, %s)", [BLOQUEO, hueco])
                    return
            time.sleep(0.2)


def _formato(config, esquema):
    if esquema is None:
        return {}
    if config.formato == config.Formato.ESQUEMA:
        return {
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "respuesta", "strict": True, "schema": esquema},
            }
        }
    if config.formato == config.Formato.OBJETO:
        return {"response_format": {"type": "json_object"}}
    return {}


def sin_razonamiento(texto):
    return re.sub(r"<think>.*?</think>", "", texto or "", flags=re.S).strip()


def leer_json(texto):
    """Objeto JSON de la respuesta, tolerando razonamiento previo y bloques de código."""
    texto = sin_razonamiento(texto)
    bloque = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", texto, flags=re.S)
    try:
        datos = json.loads(bloque.group(1) if bloque else texto)
    except (ValueError, RecursionError) as e:
        raise RespuestaInvalida() from e
    if not isinstance(datos, dict):
        raise RespuestaInvalida()
    return datos


def _llamar(cliente, config, mensajes, esquema, llamada):
    r = cliente.chat.completions.create(
        model=config.modelo,
        messages=mensajes,
        max_tokens=config.max_salida,
        temperature=0,
        **_formato(config, esquema),
    )
    uso = getattr(r, "usage", None)
    if uso:
        llamada.tokens_entrada, llamada.tokens_salida = uso.prompt_tokens, uso.completion_tokens
    if not getattr(r, "choices", None):
        raise LLMNoDisponible("La respuesta no tiene el formato esperado. Revisa la URL base")
    if r.choices[0].finish_reason == "length":
        raise LLMNoDisponible("Respuesta cortada: aumenta los tokens máximos de salida")
    contenido = r.choices[0].message.content
    return sin_razonamiento(contenido) if esquema is None else leer_json(contenido)


def _contar(mensajes):
    return sum(
        parte["type"] == "image_url"
        for m in mensajes
        if isinstance(m["content"], list)
        for parte in m["content"]
    )


def completar(config, operacion, mensajes, esquema, validar, registrar=lambda llamada: None):
    """Pide un JSON (o texto, sin esquema), reintentando los fallos pasajeros.

    `validar` recibe el objeto o el texto y devuelve el resultado o lanza RespuestaInvalida.
    """
    if esquema is not None and config.formato != config.Formato.ESQUEMA:
        # Sin esquema en el servidor, se describe en las instrucciones.
        texto = json.dumps(esquema, ensure_ascii=False)
        sistema = f"{mensajes[0]['content']}\n\nResponde solo con un JSON según este esquema:\n"
        mensajes = [{"role": "system", "content": sistema + texto}, *mensajes[1:]]
    for intento in range(1, INTENTOS + 1):
        llamada = Llamada(operacion, config.modelo, intento, imagenes=_contar(mensajes))
        try:
            with _errores(), crear_cliente(config) as cliente, _turno(config):
                inicio = time.monotonic()
                try:
                    return validar(_llamar(cliente, config, mensajes, esquema, llamada))
                finally:
                    llamada.duracion_ms = round((time.monotonic() - inicio) * 1000)
        except LLMNoDisponible as e:
            llamada.error = str(e)
            if not e.transitorio or intento == INTENTOS:
                raise
        finally:
            registrar(llamada)
        time.sleep(ESPERAS[intento - 1])


# --- Prueba desde la administración

ESQUEMA_PRUEBA = {
    "type": "object",
    "properties": {"ciudad": {"type": "string", "enum": ["Valencia"]}},
    "required": ["ciudad"],
    "additionalProperties": False,
}


def probar(config):
    """Comprueba la conexión, los formatos de salida JSON y el contexto del modelo."""
    with _errores(), crear_cliente(config) as cliente:
        r = cliente.chat.completions.create(
            model=config.modelo,
            messages=[{"role": "user", "content": "Responde solo: OK"}],
            max_tokens=16,
        )
        if not getattr(r, "choices", None):
            raise LLMNoDisponible("La respuesta no tiene el formato esperado. Revisa la URL base")
        admitidos = [
            str(formato.label) for formato in config.Formato if _admite(cliente, config, formato)
        ]
        imagenes = "admitidas" if _ve(cliente, config) else "no admitidas"
        contexto = _contexto(cliente, config)
    formatos = ", ".join(admitidos) if admitidos else "ninguno"
    texto = f"{contexto} tokens" if contexto else "no informado por el servidor"
    return (
        f"Conexión correcta. Salida JSON admitida: {formatos}. Imágenes: {imagenes}. "
        f"Contexto: {texto}."
    )


def _admite(cliente, config, formato):
    prueba = type(config)(modelo=config.modelo, formato=formato, max_salida=config.max_salida)
    mensaje = (
        "Responde con un JSON con la clave «ciudad» y el valor «Valencia», según este esquema: "
        + json.dumps(ESQUEMA_PRUEBA)
    )
    try:
        datos = _llamar(
            cliente, prueba, [{"role": "user", "content": mensaje}], ESQUEMA_PRUEBA,
            Llamada("probar", config.modelo),
        )  # fmt: skip
    except (LLMNoDisponible, openai.OpenAIError, ValueError, TypeError):
        return False
    return datos == {"ciudad": "Valencia"}


def _ve(cliente, config):
    """Si el modelo lee un número que solo está en una imagen. No basta con que la acepte."""
    numero = str(secrets.randbelow(90000) + 10000)
    im = Image.new("RGB", (400, 160), "white")
    ImageDraw.Draw(im).text((60, 40), numero, fill="black", font=ImageFont.load_default(80))
    b = io.BytesIO()
    im.save(b, "JPEG", quality=90)
    url = "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
    contenido = [
        {"type": "text", "text": "¿Qué número hay en la imagen? Responde solo con sus cifras."},
        {"type": "image_url", "image_url": {"url": url}},
    ]
    try:
        r = cliente.chat.completions.create(
            model=config.modelo,
            messages=[{"role": "user", "content": contenido}],
            max_tokens=config.max_salida,
        )
        return numero in sin_razonamiento(r.choices[0].message.content)
    except (openai.OpenAIError, ValueError, TypeError, AttributeError, IndexError):
        return False


def _contexto(cliente, config):
    """LiteLLM informa del contexto en /model/info, si la clave tiene permiso."""
    try:
        datos = cliente.get("/model/info", cast_to=object)
        for modelo in datos["data"]:
            if modelo["model_name"] == config.modelo:
                valor = modelo["model_info"].get("max_input_tokens")
                return valor if isinstance(valor, int) else None
    except (openai.OpenAIError, ValueError, TypeError, KeyError, AttributeError):
        pass
    return None
