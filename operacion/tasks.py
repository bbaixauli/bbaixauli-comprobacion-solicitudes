import logging

from django.db import connection
from procrastinate.contrib.django import app

from . import conservacion, recuperacion

log = logging.getLogger(__name__)


@app.periodic(cron="*/2 * * * *")
@app.task(queue="mantenimiento", queueing_lock="recuperar")
def recuperar(timestamp):
    if total := recuperacion.recuperar():
        log.warning("Recuperados: %s", total)


@app.periodic(cron="0 3 * * *", tzinfo="Europe/Madrid")
@app.task(queue="mantenimiento", queueing_lock="limpieza")
def limpieza(timestamp):
    log.info("Solicitudes borradas por conservación: %s", conservacion.purgar())
    with connection.cursor() as c:
        # Historial de tareas terminadas hace más de 30 días.
        c.execute(
            "DELETE FROM procrastinate_jobs j WHERE status IN ('succeeded', 'failed', 'cancelled',"
            " 'aborted') AND NOT EXISTS (SELECT 1 FROM procrastinate_events e WHERE"
            " e.job_id = j.id AND e.at > now() - interval '30 days')"
        )
