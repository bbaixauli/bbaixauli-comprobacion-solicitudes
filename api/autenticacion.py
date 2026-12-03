from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_not_required
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt

from auditoria.red import ip_cliente
from auditoria.registro import registrar

from . import limites
from .models import ConfigAPI, TokenAPI, huella


def error(estado, codigo, mensaje, espera=None):
    r = JsonResponse({"error": codigo, "mensaje": mensaje}, status=estado)
    if espera:
        r["Retry-After"] = str(espera)
    if estado == 401:
        r["WWW-Authenticate"] = "Bearer"
    return r


def _rechazar(request, estado, codigo, mensaje, token=None):
    if not limites.fallo_permitido(ip_cliente(request)):
        return error(429, "demasiados_fallos", "Demasiados intentos fallidos", 900)
    registrar(
        "API: acceso denegado", request=request, detalle=codigo, nombre=str(token) if token else ""
    )
    return error(estado, codigo, mensaje)


def con_token(vista):
    """Identifica al token **antes** de leer el cuerpo: nadie más puede llenar el disco."""

    @csrf_exempt  # no usa cookies; y el control CSRF leería el cuerpo
    @login_not_required
    @wraps(vista)
    def envoltura(request, *args, **kwargs):
        respuesta = _comprobar(request) or vista(request, *args, **kwargs)
        respuesta["Cache-Control"] = "no-store"
        return respuesta

    return envoltura


def _comprobar(request):
    if settings.SECURE_SSL_REDIRECT and not request.is_secure():
        # Sin redirigir: un cliente que siga la redirección no notaría que expone su token.
        return error(403, "https_obligatorio", "Usa HTTPS. Este token ha viajado sin cifrar")
    if not ConfigAPI.actual().activa:
        return error(403, "api_desactivada", "La API está desactivada")
    esquema, _, clave = request.headers.get("Authorization", "").partition(" ")
    token = None
    if esquema.lower() == "bearer" and clave.strip().isascii():
        token = TokenAPI.objects.filter(huella=huella(clave.strip())).first()
    if token is None or not token.vigente:
        return _rechazar(request, 401, "token_no_valido", "Token no válido", token)
    ip = ip_cliente(request)
    if not token.admite_ip(ip):
        return _rechazar(request, 403, "ip_no_permitida", "Dirección no permitida", token)
    if not limites.uso_permitido(token):
        return error(429, "demasiadas_peticiones", "Demasiadas peticiones", 60)
    TokenAPI.objects.filter(pk=token.pk).update(ultimo_uso=timezone.now(), ultima_ip=ip)
    request.token_api = token
    return None
