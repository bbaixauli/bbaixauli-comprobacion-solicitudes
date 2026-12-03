"""Recupera lo que se quedó a medias porque un worker se interrumpió.

Es huérfano lo que está en curso sin una tarea viva que lo procese. Se espera un poco antes de
actuar: entre guardar un objeto y encolar su tarea pasa un instante.
"""

import logging
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone
from procrastinate.contrib.django.models import ProcrastinateJob

from solicitudes import tasks
from solicitudes.models import Documento, Envio, Fichero, Informe

log = logging.getLogger(__name__)
SIN_LATIDO = timedelta(minutes=2)
ESPERA = timedelta(minutes=2)
MAXIMO = 3
AGOTADO = "Se ha interrumpido varias veces. Revísalo y vuelve a intentarlo"
BLOQUEO = 74200

EN_CURSO = [
    (Envio, [Envio.Estado.PENDIENTE], tasks.extraer_envio, "envio_id"),
    (
        Fichero,
        [Fichero.Estado.PENDIENTE, Fichero.Estado.PROCESANDO],
        tasks.procesar_fichero,
        "fichero_id",
    ),
    (
        Documento,
        [Documento.Estado.PENDIENTE, Documento.Estado.ANALIZANDO],
        tasks.analizar_documento,
        "documento_id",
    ),
    (
        Informe,
        [Informe.Estado.PENDIENTE, Informe.Estado.GENERANDO],
        tasks.generar_informe,
        "informe_id",
    ),
]


def muertas():
    """Tareas en marcha cuyo worker ha dejado de dar señales."""
    limite = timezone.now() - SIN_LATIDO
    return ProcrastinateJob.objects.filter(status="doing").filter(
        Q(worker__isnull=True) | Q(worker__last_heartbeat__lt=limite)
    )


def _descartar_muertas():
    ids = list(muertas().values_list("pk", flat=True))
    with connection.cursor() as c:
        for pk in ids:
            c.execute("SELECT procrastinate_finish_job_v1(%s, 'failed', false)", [pk])
    return len(ids)


def _solicitud(objeto):
    if isinstance(objeto, Documento):
        return objeto.fichero.envio.solicitud
    return objeto.envio.solicitud if isinstance(objeto, Fichero) else objeto.solicitud


def _recuperar(modelo, objeto, estados, tarea, argumento):
    agotado = objeto.recuperaciones >= MAXIMO
    cambios = {"huerfano_desde": None}
    if agotado:
        cambios |= {"estado": modelo.Estado.ERROR, "error": AGOTADO}
    else:
        cambios |= {"estado": modelo.Estado.PENDIENTE, "recuperaciones": objeto.recuperaciones + 1}
    if modelo is Documento:
        cambios["analisis"] = None  # un análisis anterior que reviva no puede guardar
    # Si entretanto ha terminado, no se toca.
    if not modelo.objects.filter(pk=objeto.pk, estado__in=estados).update(**cambios):
        return False
    log.warning("%s %s interrumpido: %s", modelo.__name__, objeto.pk,
                "se da por fallido" if agotado else "se reintenta")  # fmt: skip
    if not agotado:
        tarea.defer(**{argumento: objeto.pk})
    _solicitud(objeto).recalcular_estado()
    return True


def recuperar():
    """Una pasada. Devuelve cuántos objetos se han recuperado o dado por fallidos."""
    with transaction.atomic():
        with connection.cursor() as c:
            c.execute("SELECT pg_try_advisory_xact_lock(%s)", [BLOQUEO])
            if not c.fetchone()[0]:
                return 0  # ya hay otra pasada en marcha
        _descartar_muertas()
        pendientes = []
        ahora = timezone.now()
        for modelo, estados, tarea, argumento in EN_CURSO:
            vivas = {
                args[argumento]
                for args in ProcrastinateJob.objects.filter(
                    task_name=tarea.name, status__in=["todo", "doing"]
                ).values_list("args", flat=True)
            }
            en_curso = modelo.objects.filter(estado__in=estados)
            # Ya no es huérfano: ha terminado o alguien lo está procesando.
            modelo.objects.exclude(huerfano_desde=None).exclude(
                pk__in=en_curso.exclude(pk__in=vivas).values("pk")
            ).update(huerfano_desde=None)
            huerfanos = en_curso.exclude(pk__in=vivas)
            huerfanos.filter(huerfano_desde=None).update(huerfano_desde=ahora)
            pendientes += [
                (modelo, o, estados, tarea, argumento)
                for o in huerfanos.filter(huerfano_desde__lte=ahora - ESPERA)
            ]
    # Fuera de la transacción: la cola del worker usa otra conexión.
    return sum(_recuperar(*p) for p in pendientes)
