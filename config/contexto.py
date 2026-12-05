from django.conf import settings


def aplicacion(request):
    """Datos comunes de la cabecera, la navegación y el pie."""
    coincidencia = getattr(request, "resolver_match", None)
    ruta = coincidencia.route if coincidencia else ""
    return {
        "aplicacion": {"nombre": settings.NOMBRE_APLICACION, "version": settings.VERSION},
        "seccion": "administracion" if ruta.startswith("admin/") else "solicitudes",
        "pagina_actual": coincidencia.url_name if coincidencia else "",
    }
