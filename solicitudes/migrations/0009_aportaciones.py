import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("solicitudes", "0008_valoracion"),
    ]

    operations = [
        # Hasta ahora cada envío sustituía a los anteriores: se conserva ese significado.
        migrations.AddField(
            "envio",
            "sustituye",
            models.BooleanField("sustituye a las anteriores", default=True),
        ),
        migrations.AlterField(
            "envio",
            "sustituye",
            models.BooleanField("sustituye a las anteriores", default=False),
        ),
    ]
