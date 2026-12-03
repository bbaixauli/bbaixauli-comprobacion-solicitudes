from django.core.management.base import BaseCommand

from operacion import conservacion


class Command(BaseCommand):
    help = "Borra las solicitudes cuyo plazo de conservación ha vencido (tarea diaria)."

    def add_arguments(self, parser):
        parser.add_argument("--simular", action="store_true", help="Solo muestra qué se borraría")

    def handle(self, simular, **opciones):
        if simular:
            for s in conservacion.vencidas():
                self.stdout.write(s.numero)
            return
        self.stdout.write(f"Borradas: {conservacion.purgar()}")
