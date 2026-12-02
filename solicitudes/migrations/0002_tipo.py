import django.db.models.deletion
from django.db import migrations, models


def asignar_tipos(apps, schema_editor):
    """Crea, inactivos, los tipos de las solicitudes que ya existieran."""
    Solicitud = apps.get_model("solicitudes", "Solicitud")
    TipoExpediente = apps.get_model("configuracion", "TipoExpediente")
    for solicitud in Solicitud.objects.all():
        codigo = solicitud.numero[5:11]
        TipoExpediente.objects.get_or_create(
            codigo=codigo, defaults={"nombre": "Pendiente de configurar", "activo": False}
        )
        Solicitud.objects.filter(pk=solicitud.pk).update(tipo_id=codigo)


def campo(**opciones):
    return models.ForeignKey(
        to="configuracion.tipoexpediente",
        to_field="codigo",
        on_delete=django.db.models.deletion.PROTECT,
        related_name="solicitudes",
        **opciones,
    )


class Migration(migrations.Migration):
    dependencies = [("solicitudes", "0001_initial"), ("configuracion", "0001_initial")]

    operations = [
        migrations.AddField("solicitud", "tipo", campo(null=True)),
        migrations.RunPython(asignar_tipos, migrations.RunPython.noop),
    ]
