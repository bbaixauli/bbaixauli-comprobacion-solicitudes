"""Límite de intentos de acceso. Se cuenta cada intento antes de comprobarlo, de modo que
varios simultáneos no lo esquivan."""

import hashlib
import hmac
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from auditoria.red import ip_cliente

from .models import IntentoAcceso

VENTANA = timedelta(minutes=15)
POR_USUARIO_E_IP = 5
POR_USUARIO = 20
POR_IP = 50


def _huella(*partes):
    # No se guarda lo tecleado: puede ser una contraseña escrita en el campo equivocado.
    texto = "\x1f".join(partes)
    return hmac.new(settings.SECRET_KEY.encode(), texto.encode(), hashlib.sha256).hexdigest()


def anotar(request, usuario):
    """Anota el intento. Devuelve las marcas para borrarlas si se acierta, o None si se supera."""
    usuario = usuario.strip().casefold().split("@")[0]
    ip = ip_cliente(request) or ""
    limites = {
        _huella("ui", usuario, ip): POR_USUARIO_E_IP,
        _huella("u", usuario): POR_USUARIO,
        _huella("i", ip): POR_IP,
    }
    desde = timezone.now() - VENTANA
    IntentoAcceso.objects.filter(fecha__lt=desde).delete()
    marcas = IntentoAcceso.objects.bulk_create([IntentoAcceso(clave=c) for c in limites])
    superado = any(
        IntentoAcceso.objects.filter(clave=c, fecha__gte=desde).count() > maximo
        for c, maximo in limites.items()
    )
    if superado:
        # Los intentos rechazados no alargan el bloqueo.
        IntentoAcceso.objects.filter(pk__in=[m.pk for m in marcas]).delete()
        return None
    return marcas


def acierto(marcas):
    """Al entrar se olvidan los fallos de esa persona desde esa dirección."""
    IntentoAcceso.objects.filter(pk__in=[m.pk for m in marcas]).delete()
    IntentoAcceso.objects.filter(clave=marcas[0].clave).delete()
