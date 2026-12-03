import ipaddress

from django.conf import settings


def ip_cliente(request):
    """IP del cliente. X-Forwarded-For solo cuenta si se declaran proxies de confianza.

    Cada proxy añade a la derecha la dirección que ve: lo que haya más a la izquierda lo
    puede escribir cualquiera.
    """
    ip = request.META.get("REMOTE_ADDR", "")
    if settings.NUM_PROXIES:
        cadena = [x.strip() for x in request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")]
        if len(cadena) >= settings.NUM_PROXIES and cadena[-settings.NUM_PROXIES]:
            ip = cadena[-settings.NUM_PROXIES]
    try:
        return str(ipaddress.ip_address(ip))
    except ValueError:
        return None
