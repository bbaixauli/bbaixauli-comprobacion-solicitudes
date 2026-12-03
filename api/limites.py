import os
import shutil
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from cuentas.intentos import VENTANA, _huella
from cuentas.models import IntentoAcceso

FALLOS_POR_IP = 20


def _anotar(clave, ventana, maximo):
    """Anota un uso. Devuelve si cabe dentro del máximo."""
    ahora = timezone.now()
    IntentoAcceso.objects.filter(fecha__lt=ahora - VENTANA).delete()
    marca = IntentoAcceso.objects.create(clave=clave)
    if IntentoAcceso.objects.filter(clave=clave, fecha__gte=ahora - ventana).count() > maximo:
        marca.delete()
        return False
    return True


def fallo_permitido(ip):
    """Solo cuentan los fallos: un token válido no se ve afectado por otros."""
    return _anotar(_huella("api", ip or ""), VENTANA, FALLOS_POR_IP)


def uso_permitido(token):
    return _anotar(_huella("token", str(token.pk)), timedelta(minutes=1), token.por_minuto)


def saturado(config):
    """Motivo por el que no se admiten envíos, o cadena vacía."""
    if ProcrastinateJob.objects.filter(status="todo").count() >= config.max_cola:
        return "Hay demasiadas tareas en espera"
    os.makedirs(settings.MEDIA_ROOT, exist_ok=True)
    uso = shutil.disk_usage(settings.MEDIA_ROOT)
    if 100 * uso.free < config.min_disco * uso.total:
        return "Queda poco espacio en disco"
    return ""
