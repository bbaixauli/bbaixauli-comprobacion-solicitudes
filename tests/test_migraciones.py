import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor


@pytest.mark.django_db
def test_no_faltan_migraciones():
    call_command("makemigrations", check=True, dry_run=True)


@pytest.mark.django_db
def test_base_de_datos_vacia_queda_migrada():
    # pytest-django crea la base de datos vacía y aplica todas las migraciones.
    ejecutor = MigrationExecutor(connection)
    assert ejecutor.migration_plan(ejecutor.loader.graph.leaf_nodes()) == []
    tablas = connection.introspection.table_names()
    assert {"solicitudes_solicitud", "cuentas_usuario", "procrastinate_jobs"} <= set(tablas)
