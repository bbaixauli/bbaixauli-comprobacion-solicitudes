from datetime import timedelta

from django.utils import timezone

from .acciones import ACCIONES, REPETICION_MINUTOS
from .models import Evento
from .registro import registrar


def _expediente(ruta, kwargs):
    """Número de expediente al que pertenece el objeto de la URL."""
    from solicitudes.models import Documento, Fichero, Informe

    if "numero" in kwargs and "pk" not in kwargs:
        return str(kwargs["numero"])[:18]
    origen = {
        "ficheros": (Fichero, "envio__solicitud__numero"),
        "documentos": (Documento, "fichero__envio__solicitud__numero"),
        "informes": (Informe, "solicitud__numero"),
    }.get(ruta.split("/")[0])
    if origen is None or "pk" not in kwargs:
        return ""
    modelo, campo = origen
    return modelo.objects.filter(pk=kwargs["pk"]).values_list(campo, flat=True).first() or ""


class AuditoriaMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        usuario = request.user
        respuesta = self.get_response(request)
        coincidencia = request.resolver_match
        if coincidencia is None or not usuario.is_authenticated:
            return respuesta
        # Si no se puede registrar, la petición falla: no hay accesos sin rastro.
        self._registrar(request, usuario, coincidencia, respuesta)
        return respuesta

    def _registrar(self, request, usuario, coincidencia, respuesta):
        consulta = request.method in ("GET", "HEAD")
        accion = ACCIONES.get(coincidencia.url_name, (None, None))[0 if consulta else 1]
        ruta, kwargs = coincidencia.route, coincidencia.kwargs
        detalle = ""
        if respuesta.status_code == 403:
            accion, detalle = "acceso denegado", coincidencia.url_name or ""
        elif accion is None or respuesta.status_code >= 400:
            return
        objeto = "/".join(
            [coincidencia.url_name or "", *(str(v) for v in kwargs.values() if isinstance(v, int))]
        )[:60]
        if consulta and respuesta.status_code != 403:
            desde = timezone.now() - timedelta(minutes=REPETICION_MINUTOS)
            if Evento.objects.filter(
                usuario=usuario, accion=accion, objeto=objeto, fecha__gte=desde,
                expediente=_expediente(ruta, kwargs),
            ).exists():  # fmt: skip
                return
        registrar(accion, usuario, request, _expediente(ruta, kwargs), objeto, detalle)
