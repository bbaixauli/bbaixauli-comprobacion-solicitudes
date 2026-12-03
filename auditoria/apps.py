from django.apps import AppConfig


class AuditoriaConfig(AppConfig):
    name = "auditoria"

    def ready(self):
        from . import senales  # noqa: F401
