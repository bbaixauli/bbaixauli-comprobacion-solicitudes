from .models import Evento
from .red import ip_cliente


def registrar(accion, usuario=None, request=None, expediente="", objeto="", detalle=""):
    identificado = usuario is not None and usuario.is_authenticated
    return Evento.objects.create(
        accion=accion,
        usuario=usuario if identificado else None,
        nombre=usuario.get_username() if identificado else "",
        ip=ip_cliente(request) if request else None,
        expediente=expediente,
        objeto=objeto,
        detalle=detalle,
    )
