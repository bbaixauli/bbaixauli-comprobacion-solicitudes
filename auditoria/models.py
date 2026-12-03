from django.conf import settings
from django.db import models


class Evento(models.Model):
    """Quién hizo qué y cuándo. No guarda contenido de documentos ni nombres de ficheros."""

    fecha = models.DateTimeField(auto_now_add=True, db_index=True)
    # El nombre se copia: el registro sobrevive al usuario. Vacío si lo hizo la aplicación.
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, models.SET_NULL, null=True, blank=True, related_name="+"
    )
    nombre = models.CharField("usuario", max_length=150, blank=True)
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    accion = models.CharField("acción", max_length=40)
    expediente = models.CharField(max_length=18, blank=True, db_index=True)
    objeto = models.CharField(max_length=60, blank=True)
    detalle = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-fecha", "-pk"]
        indexes = [models.Index(fields=["usuario", "accion", "objeto", "fecha"])]

    def __str__(self):
        return f"{self.fecha:%Y-%m-%d %H:%M} {self.nombre} {self.accion}"

    def save(self, *args, **kwargs):
        if self.pk is not None:
            raise TypeError("Un evento registrado no se modifica")
        super().save(*args, **kwargs)
