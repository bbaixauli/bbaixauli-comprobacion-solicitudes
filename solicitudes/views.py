from django.shortcuts import render
from django.views.decorators.http import require_safe

from .models import Solicitud


@require_safe
def inicio(request):
    solicitudes = Solicitud.objects.visibles_para(request.user)[:50]
    return render(request, "solicitudes/inicio.html", {"solicitudes": solicitudes})
