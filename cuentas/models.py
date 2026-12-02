from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

from .cifrado import cifrar, descifrar


class Usuario(AbstractUser):
    class Rol(models.TextChoices):
        NINGUNO = "", "Sin acceso"
        GESTOR = "gestor", "Gestor"
        ADMIN = "admin", "Administrador"

    rol = models.CharField(max_length=10, choices=Rol, default=Rol.NINGUNO, blank=True)
    # objectGUID identifica a la persona aunque cambie su nombre de usuario. Vacío: cuenta local.
    guid_ad = models.UUIDField("objectGUID", null=True, blank=True, unique=True, editable=False)

    @property
    def es_local(self):
        return self.guid_ad is None

    @property
    def es_gestor(self):
        """Un administrador también puede hacer todo lo que hace un gestor."""
        return self.is_active and self.rol in (self.Rol.GESTOR, self.Rol.ADMIN)

    @property
    def es_admin(self):
        return self.is_active and self.rol == self.Rol.ADMIN


class ConfigLDAP(models.Model):
    """Configuración única (pk=1) de Active Directory."""

    class Cifrado(models.TextChoices):
        LDAPS = "ldaps", "LDAPS"
        STARTTLS = "starttls", "StartTLS"

    activo = models.BooleanField("acceso por Active Directory activo", default=False)
    servidor = models.CharField(
        max_length=255,
        validators=[RegexValidator(r"\A[A-Za-z0-9.-]+\Z", "Solo el nombre o IP, sin ldap://")],
    )
    puerto = models.PositiveIntegerField(
        default=636, validators=[MinValueValidator(1), MaxValueValidator(65535)]
    )
    cifrado = models.CharField(max_length=10, choices=Cifrado, default=Cifrado.LDAPS)
    ca_pem = models.TextField(
        "certificado de la CA (PEM)",
        blank=True,
        help_text="Vacío: se usan las CA del sistema.",
    )
    base_dn = models.CharField("DN base de usuarios", max_length=500)
    usuario_enlace = models.CharField(
        "usuario de enlace", max_length=500, help_text="DN o usuario@dominio, de solo lectura."
    )
    clave_cifrada = models.TextField(editable=False)
    grupo_gestores = models.CharField("DN del grupo de gestores", max_length=500)
    grupo_admins = models.CharField("DN del grupo de administradores", max_length=500)
    tiempo_maximo = models.PositiveIntegerField(
        "tiempo máximo (s)",
        default=5,
        validators=[MinValueValidator(1), MaxValueValidator(30)],
    )

    class Meta:
        verbose_name = "configuración LDAP"
        constraints = [models.CheckConstraint(condition=Q(pk=1), name="config_ldap_unica")]

    def __str__(self):
        return self.servidor

    @classmethod
    def actual(cls):
        return cls.objects.filter(pk=1).first()

    @property
    def clave(self):
        return descifrar(self.clave_cifrada)

    @clave.setter
    def clave(self, valor):
        self.clave_cifrada = cifrar(valor)
