from django.contrib.auth.models import AbstractUser


class Usuario(AbstractUser):
    """Modelo propio desde el inicio: cambiarlo con datos existentes es muy costoso."""
