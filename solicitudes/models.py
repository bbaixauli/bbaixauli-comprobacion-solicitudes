import uuid

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Substr

PATRON_NUMERO = r"^[0-9]{4}-[0-9]{6}-[0-9]{6}$"
PATRON_SHA256 = r"^[0-9a-f]{64}$"


def ruta_envio(instancia, nombre):
    # El nombre original no se usa en disco: procede del usuario.
    return f"envios/{uuid.uuid4().hex}.zip"


def ruta_fichero(instancia, nombre):
    return f"ficheros/{uuid.uuid4().hex}"


class SolicitudQuerySet(models.QuerySet):
    def visibles_para(self, usuario):
        """Punto único de control de acceso; por ahora todo gestor ve todo."""
        if usuario.is_authenticated and usuario.es_gestor:
            return self.all()
        return self.none()


class Solicitud(models.Model):
    class Estado(models.TextChoices):
        RECIBIDA = "recibida", "Recibida"
        PROCESANDO = "procesando", "Procesando"
        REVISABLE = "revisable", "Revisable"
        ERROR = "error", "Error"

    numero = models.CharField(
        "número de expediente",
        max_length=18,
        unique=True,
        validators=[RegexValidator(r"\A[0-9]{4}-[0-9]{6}-[0-9]{6}\Z")],
    )
    anyo = models.GeneratedField(
        expression=Substr("numero", 1, 4),
        output_field=models.CharField(max_length=4),
        db_persist=True,
    )
    # Guarda el propio código, de modo que la base de datos puede comprobar que coincide
    # con el del número de expediente.
    tipo = models.ForeignKey(
        "configuracion.TipoExpediente",
        models.PROTECT,
        to_field="codigo",
        related_name="solicitudes",
    )
    secuencial = models.GeneratedField(
        expression=Substr("numero", 13, 6),
        output_field=models.CharField(max_length=6),
        db_persist=True,
    )
    estado = models.CharField(max_length=12, choices=Estado, default=Estado.RECIBIDA)
    creada = models.DateTimeField(auto_now_add=True)

    objects = SolicitudQuerySet.as_manager()

    class Meta:
        verbose_name_plural = "solicitudes"
        ordering = ["-creada", "-pk"]
        indexes = [models.Index(fields=["tipo", "anyo"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(numero__regex=PATRON_NUMERO), name="solicitud_numero_valido"
            ),
            models.CheckConstraint(
                condition=Q(tipo=Substr("numero", 6, 6)), name="solicitud_tipo_coincide"
            ),
        ]

    def __str__(self):
        return self.numero

    def save(self, *args, **kwargs):
        if not self.tipo_id:
            self.tipo_id = self.numero[5:11]
        super().save(*args, **kwargs)


class Envio(models.Model):
    """Cada ZIP recibido. Una nueva subida crea otra versión."""

    solicitud = models.ForeignKey(Solicitud, models.CASCADE, related_name="envios")
    version = models.PositiveIntegerField()
    nombre_original = models.CharField(max_length=255)
    archivo = models.FileField(upload_to=ruta_envio)
    sha256 = models.CharField(max_length=64)
    usuario = models.ForeignKey(settings.AUTH_USER_MODEL, models.PROTECT, related_name="envios")
    recibido = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "envío"
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["solicitud", "version"], name="envio_version_unica"),
            models.CheckConstraint(condition=Q(version__gte=1), name="envio_version_positiva"),
            models.CheckConstraint(
                condition=Q(sha256__regex=PATRON_SHA256), name="envio_sha256_valido"
            ),
        ]

    def __str__(self):
        return f"{self.solicitud} v{self.version}"


class Fichero(models.Model):
    """Fichero contenido en un ZIP; el original nunca se modifica."""

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PROCESANDO = "procesando", "Procesando"
        PROCESADO = "procesado", "Procesado"
        NO_PROCESADO = "no_procesado", "No procesado"
        ERROR = "error", "Error"

    envio = models.ForeignKey(Envio, models.CASCADE, related_name="ficheros")
    ruta_original = models.CharField("ruta dentro del ZIP", max_length=1024)
    archivo = models.FileField(upload_to=ruta_fichero)
    sha256 = models.CharField(max_length=64)
    estado = models.CharField(max_length=12, choices=Estado, default=Estado.PENDIENTE)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["ruta_original"]
        constraints = [
            models.UniqueConstraint(fields=["envio", "ruta_original"], name="fichero_ruta_unica"),
            models.CheckConstraint(
                condition=Q(sha256__regex=PATRON_SHA256), name="fichero_sha256_valido"
            ),
        ]

    def __str__(self):
        return self.ruta_original


class Documento(models.Model):
    """Documento lógico: un rango de páginas, o el fichero entero si no hay rango."""

    fichero = models.ForeignKey(Fichero, models.CASCADE, related_name="documentos")
    pagina_inicio = models.PositiveIntegerField("página inicial", null=True, blank=True)
    pagina_fin = models.PositiveIntegerField("página final", null=True, blank=True)

    class Meta:
        ordering = ["fichero", "pagina_inicio"]
        constraints = [
            models.CheckConstraint(
                condition=Q(pagina_inicio__isnull=True, pagina_fin__isnull=True)
                | Q(
                    pagina_inicio__isnull=False,
                    pagina_fin__isnull=False,
                    pagina_inicio__gte=1,
                    pagina_fin__gte=F("pagina_inicio"),
                ),
                name="documento_rango_valido",
            )
        ]

    def __str__(self):
        if self.pagina_inicio is None:
            return str(self.fichero)
        return f"{self.fichero} ({self.pagina_inicio}-{self.pagina_fin})"
