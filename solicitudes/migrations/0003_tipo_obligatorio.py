import django.db.models.deletion
from django.db import migrations, models
from django.db.models import Q
from django.db.models.functions import Substr


class Migration(migrations.Migration):
    # Aparte de la 0002: PostgreSQL no permite alterar una tabla con comprobaciones de clave
    # ajena pendientes en la misma transacción.
    dependencies = [("solicitudes", "0002_tipo")]

    operations = [
        migrations.AlterField(
            "solicitud",
            "tipo",
            models.ForeignKey(
                to="configuracion.tipoexpediente",
                to_field="codigo",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="solicitudes",
            ),
        ),
        migrations.RemoveIndex("solicitud", "solicitudes_codigo__130829_idx"),
        migrations.RemoveField("solicitud", "codigo_tipo"),
        migrations.AddIndex(
            "solicitud",
            models.Index(fields=["tipo", "anyo"], name="solicitudes_tipo_id_fa7ec5_idx"),
        ),
        migrations.AddConstraint(
            "solicitud",
            models.CheckConstraint(
                condition=Q(tipo=Substr("numero", 6, 6)), name="solicitud_tipo_coincide"
            ),
        ),
    ]
