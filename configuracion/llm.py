import logging
import ssl

import httpx2
import openai

from cuentas.cifrado import ErrorCifrado

log = logging.getLogger(__name__)


class LLMNoDisponible(Exception):
    """El mensaje se muestra al administrador: no debe contener secretos ni documentos."""


def crear_cliente(config):
    """Cliente OpenAI contra el proxy. Quien lo crea debe cerrarlo (usar con `with`)."""
    verificar = True
    if config.ca_pem.strip():
        verificar = ssl.create_default_context(cadata=config.ca_pem)
    return openai.OpenAI(
        base_url=config.url,
        api_key=config.clave,
        timeout=config.tiempo_maximo,
        max_retries=0,
        # Sin redirecciones: la clave y los documentos solo van a la URL configurada.
        http_client=httpx2.Client(
            verify=verificar, timeout=config.tiempo_maximo, follow_redirects=False
        ),
    )


def probar(config):
    """Pide una respuesta mínima al modelo. Devuelve un mensaje para el administrador."""
    try:
        with crear_cliente(config) as cliente:
            r = cliente.chat.completions.create(
                model=config.modelo,
                messages=[{"role": "user", "content": "Responde solo: OK"}],
                max_tokens=16,
            )
        if not getattr(r, "choices", None):
            raise LLMNoDisponible("La respuesta no tiene el formato esperado. Revisa la URL base")
    except LLMNoDisponible:
        raise
    except ErrorCifrado as e:
        raise LLMNoDisponible(str(e)) from e
    except ssl.SSLError as e:
        raise LLMNoDisponible("El certificado de la CA no es válido") from e
    except openai.APITimeoutError as e:
        raise LLMNoDisponible("El servidor no ha respondido a tiempo") from e
    except openai.APIConnectionError as e:
        raise LLMNoDisponible(
            "No se puede conectar con el servidor o su certificado no es válido"
        ) from e
    except openai.APIStatusError as e:
        raise LLMNoDisponible(_mensaje_http(e.status_code)) from e
    except (openai.OpenAIError, ValueError, TypeError) as e:
        log.warning("Respuesta inesperada del LLM: %s", type(e).__name__)
        raise LLMNoDisponible(
            "La respuesta no tiene el formato esperado. Revisa la URL base"
        ) from e
    return "Conexión correcta"


def _mensaje_http(codigo):
    if codigo in (401, 403):
        return f"Clave incorrecta o sin permiso para el modelo (HTTP {codigo})"
    if 300 <= codigo < 400:
        return f"El servidor redirige a otra dirección (HTTP {codigo}). Revisa la URL base"
    if codigo in (400, 404):
        return f"No existe el modelo o la URL base no es correcta (HTTP {codigo})"
    if codigo == 429:
        return "El servidor está saturado o se ha superado el límite (HTTP 429)"
    return f"El servidor ha devuelto un error (HTTP {codigo})"
