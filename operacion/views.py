import shutil
from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.db.models import Avg, Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from procrastinate.contrib.django.models import ProcrastinateJob, ProcrastinateWorker

from api.models import TokenAPI
from cuentas.permisos import solo_admin
from solicitudes.models import Documento, Envio, Fichero, Informe, LlamadaLLM, Solicitud

from . import conservacion, recuperacion
from .forms import ConservacionForm
from .models import ConfigConservacion

MAX_ERRORES = 25


def _errores():
    """Últimos errores, con enlace a su solicitud."""
    filas = []
    for modelo, camino in (
        (Envio, "solicitud"), (Fichero, "envio__solicitud"),
        (Documento, "fichero__envio__solicitud"), (Informe, "solicitud"),
    ):  # fmt: skip
        for o in (
            modelo.objects.filter(estado="error")
            .order_by("-pk")
            .values("pk", "error", f"{camino}__numero")[:MAX_ERRORES]
        ):
            filas.append(
                {
                    "tipo": modelo._meta.verbose_name, "pk": o["pk"], "error": o["error"],
                    "numero": o[f"{camino}__numero"],
                }
            )  # fmt: skip
    return filas


def _disco():
    try:
        uso = shutil.disk_usage(settings.MEDIA_ROOT)
    except OSError:
        return None
    return {"libre": uso.free, "porcentaje": round(100 * uso.used / uso.total)}


@solo_admin
@require_safe
def estado(request):
    ahora = timezone.now()
    ultimas = LlamadaLLM.objects.filter(creada__gte=ahora - timedelta(days=1))
    return render(
        request,
        "operacion/estado.html",
        {
            "workers": ProcrastinateWorker.objects.order_by("pk"),
            "limite_latido": ahora - recuperacion.SIN_LATIDO,
            "colas": ProcrastinateJob.objects.filter(status__in=["todo", "doing"])
            .values("queue_name")
            .annotate(
                espera=Count("pk", filter=Q(status="todo")),
                marcha=Count("pk", filter=Q(status="doing")),
            )
            .order_by("queue_name"),
            "interrumpidas": recuperacion.muertas().count(),
            "fallidas": ProcrastinateJob.objects.filter(status="failed").order_by("-pk")[:10],
            "errores": _errores(),
            "llm": ultimas.aggregate(
                total=Count("pk"),
                errores=Count("pk", filter=~Q(error="")),
                entrada=Sum("tokens_entrada"),
                salida=Sum("tokens_salida"),
                media=Avg("duracion_ms"),
            ),
            "disco": _disco(),
            "caducan": TokenAPI.objects.filter(
                revocado=None,
                caduca__gte=timezone.localdate(),
                caduca__lte=timezone.localdate() + timedelta(days=30),
            ),
            "vencen": sum(1 for _ in conservacion.vencidas(margen=30)),
        },
    )


@solo_admin
@require_POST
def recuperar_ahora(request):
    total = recuperacion.recuperar()
    messages.success(
        request,
        f"Recuperados: {total}. Lo detectado ahora se recupera pasados unos minutos.",
    )
    return redirect("estado")


@solo_admin
@require_http_methods(["GET", "POST"])
def config_conservacion(request):
    form = ConservacionForm(request.POST or None, instance=ConfigConservacion.actual())
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Conservación guardada")
        return redirect("conservacion")
    return render(
        request,
        "operacion/conservacion.html",
        {"form": form, "vencen": list(conservacion.vencidas(margen=30))[:200]},
    )


@solo_admin
@require_POST
def retener(request, numero):
    solicitud = get_object_or_404(Solicitud, numero=numero)
    retenida = request.POST.get("retenida") == "1"
    Solicitud.objects.filter(pk=solicitud.pk).update(retenida=retenida)
    messages.success(
        request, "La solicitud no se borrará" if retenida else "Se aplicará el plazo de su tipo"
    )
    return redirect("detalle", numero)
