from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

DIAS = [MinValueValidator(1), MaxValueValidator(36500)]


class ConfigConservacion(models.Model):
    """Plazos (fila única, pk=1). Sin plazo no se borra nada."""

    dias = models.PositiveIntegerField(
        "días de conservación de las solicitudes",
        null=True,
        blank=True,
        validators=DIAS,
        help_text="Desde la última aportación. Vacío: no se borran. Cada tipo puede cambiarlo.",
    )
    dias_auditoria = models.PositiveIntegerField(
        "días de conservación de la auditoría", null=True, blank=True, validators=DIAS,
        help_text="Vacío: no se borra.",
    )  # fmt: skip

    class Meta:
        verbose_name = "configuración de conservación"
        constraints = [models.CheckConstraint(condition=Q(pk=1), name="conservacion_unica")]

    def __str__(self):
        return "Conservación"

    @classmethod
    def actual(cls):
        return cls.objects.filter(pk=1).first() or cls(pk=1)
