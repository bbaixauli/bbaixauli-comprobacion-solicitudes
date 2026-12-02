import pytest
from procrastinate.contrib.django import app
from procrastinate.contrib.django.models import ProcrastinateJob

from solicitudes.tasks import diagnostico


@pytest.mark.django_db(transaction=True)
def test_el_worker_ejecuta_una_tarea_encolada(caplog):
    caplog.set_level("INFO", logger="solicitudes.tasks")
    pk = diagnostico.defer(texto="hola")
    assert ProcrastinateJob.objects.get(pk=pk).status == "todo"

    with app.replace_connector(app.connector.get_worker_connector()) as worker:
        worker.run_worker(wait=False, install_signal_handlers=False, listen_notify=False)

    assert ProcrastinateJob.objects.get(pk=pk).status == "succeeded"
    assert "Tarea de diagnóstico ejecutada: hola" in caplog.text
