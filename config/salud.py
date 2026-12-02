import logging

from django.db import DatabaseError, connection
from django.http import JsonResponse
from django.views.decorators.http import require_safe

log = logging.getLogger(__name__)


@require_safe
def salud(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except DatabaseError:
        log.exception("La base de datos no responde")
        return JsonResponse({"estado": "error"}, status=503)
    return JsonResponse({"estado": "ok"})
