from .models import Evento
from .red import ip_cliente


def registrar(accion, usuario=None, request=None, expediente="", objeto="", detalle="", nombre=""):
    identificado = usuario is not None and usuario.is_authenticated
    return Evento.objects.create(
        accion=accion,
        usuario=usuario if identificado else None,
        # Sin usuario, quien sea en su lugar: por ejemplo, un token.
        nombre=usuario.get_username() if identificado else nombre[:150],
        ip=ip_cliente(request) if request else None,
        expediente=expediente,
        objeto=objeto,
        detalle=detalle,
    )
