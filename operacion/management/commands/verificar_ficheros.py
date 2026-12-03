from django.core.management.base import BaseCommand, CommandError

from solicitudes.ingesta import huella
from solicitudes.models import Envio, Fichero


class Command(BaseCommand):
    help = "Comprueba que todos los ficheros guardados existen y no han cambiado."

    def handle(self, **opciones):
        total = mal = 0
        for modelo in (Envio, Fichero):
            for o in modelo.objects.exclude(archivo="").iterator():
                total += 1
                try:
                    with o.archivo.open() as f:
                        correcto = huella(f) == o.sha256
                except OSError:
                    correcto = False
                if not correcto:
                    mal += 1
                    self.stderr.write(f"{modelo.__name__} {o.pk}: falta o ha cambiado")
        self.stdout.write(f"Ficheros comprobados: {total}. Con problemas: {mal}")
        if mal:
            raise CommandError("Hay ficheros con problemas")
