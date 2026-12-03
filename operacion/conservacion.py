"""Borrado de solicitudes al cumplirse su plazo de conservación."""

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from auditoria.models import Evento
from auditoria.registro import registrar
from configuracion.models import TipoExpediente
from solicitudes.models import Envio, Fichero, Solicitud

from .models import ConfigConservacion

log = logging.getLogger(__name__)


def dias_de(tipo, config):
    """Días de conservación de un tipo, o None si no se borra."""
    if tipo.conservacion == TipoExpediente.Conservacion.SIEMPRE:
        return None
    if tipo.conservacion == TipoExpediente.Conservacion.DIAS:
        return tipo.conservacion_dias
    return config.dias


def vence(solicitud, config=None):
    dias = dias_de(solicitud.tipo, config or ConfigConservacion.actual())
    ultima = solicitud.envios.aggregate(u=Max("recibido"))["u"]
    return ultima + timedelta(days=dias) if dias and ultima and not solicitud.retenida else None


def vencidas_de(tipo, dias, margen=0):
    """Solicitudes de un tipo cuyo plazo vence en los próximos `margen` días o antes."""
    if not dias:
        return Solicitud.objects.none()
    limite = timezone.now() - timedelta(days=dias - margen)
    return (
        Solicitud.objects.filter(tipo=tipo, retenida=False)
        .annotate(ultima=Max("envios__recibido"))
        .filter(ultima__lt=limite)
    )


def vencidas(config=None, margen=0):
    config = config or ConfigConservacion.actual()
    for tipo in TipoExpediente.objects.all():
        yield from vencidas_de(tipo, dias_de(tipo, config), margen)


def borrar(solicitud_id):
    """Borra una solicitud si sigue vencida. Devuelve si se ha borrado."""
    with transaction.atomic():
        solicitud = (
            Solicitud.objects.select_for_update(of=["self"])
            .select_related("tipo")
            .filter(pk=solicitud_id)
            .first()
        )
        if solicitud is None or solicitud.estado == Solicitud.Estado.PROCESANDO:
            return False
        fecha = vence(solicitud)
        if fecha is None or fecha >= timezone.now():
            return False
        archivos = [
            f.archivo
            for modelo, filtro in (
                (Envio, {"solicitud": solicitud}), (Fichero, {"envio__solicitud": solicitud}),
            )
            for f in modelo.objects.filter(**filtro)
            if f.archivo
        ]  # fmt: skip
        registrar("borrar por conservación", expediente=solicitud.numero)
        solicitud.delete()
        # Solo si se confirma: mejor un fichero de más que una fila sin su fichero.
        transaction.on_commit(lambda: _borrar_archivos(archivos))
    return True


def _borrar_archivos(archivos):
    for archivo in archivos:
        try:
            archivo.storage.delete(archivo.name)
        except OSError:
            log.exception("No se ha podido borrar %s", archivo.name)


def purgar():
    """Borra lo vencido. Un fallo en una solicitud no impide el resto."""
    config, borradas = ConfigConservacion.actual(), 0
    for solicitud in list(vencidas(config)):
        try:
            borradas += borrar(solicitud.pk)
        except Exception:
            log.exception("No se ha podido borrar la solicitud %s", solicitud.pk)
    if config.dias_auditoria:
        limite = timezone.now() - timedelta(days=config.dias_auditoria)
        Evento.objects.filter(fecha__lt=limite).delete()
    return borradas
