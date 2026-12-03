from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .forms import FiltroForm, SubidaForm
from .ingesta import ErrorIngesta, ingestar_zip
from .models import Documento, Fichero, Solicitud
from .tasks import analizar_documento, preparar_analisis, procesar_fichero


@require_safe
def inicio(request):
    solicitudes = Solicitud.objects.visibles_para(request.user).select_related("tipo")
    filtro = FiltroForm(request.GET)
    if filtro.is_valid():
        datos = filtro.cleaned_data
        if datos["numero"]:
            solicitudes = solicitudes.filter(numero__contains=datos["numero"])
        if datos["tipo"]:
            solicitudes = solicitudes.filter(tipo=datos["tipo"])
        if datos["estado"]:
            solicitudes = solicitudes.filter(estado=datos["estado"])
    pagina = Paginator(solicitudes, 50).get_page(request.GET.get("pagina"))
    parametros = request.GET.copy()
    parametros.pop("pagina", None)
    return render(
        request,
        "solicitudes/inicio.html",
        {"pagina": pagina, "filtro": filtro, "parametros": parametros.urlencode()},
    )


@require_http_methods(["GET", "POST"])
def subir(request):
    form = SubidaForm()
    if request.method == "POST":
        form = SubidaForm(request.POST, request.FILES)
        grandes = getattr(request, "ficheros_grandes", [])
        for nombre in grandes:
            messages.error(request, f"{nombre}: supera el tamaño máximo permitido")
        if form.is_valid():
            for fichero in form.cleaned_data["ficheros"]:
                try:
                    envio = ingestar_zip(fichero, fichero.name, request.user)
                except ErrorIngesta as e:
                    messages.error(request, f"{fichero.name}: {e}")
                else:
                    messages.success(
                        request, f"{envio.solicitud.numero}: recibido (versión {envio.version})"
                    )
            return redirect("inicio")
        if grandes:
            return redirect("subir")
    return render(request, "solicitudes/subir.html", {"form": form})


@require_safe
def detalle(request, numero):
    solicitud = get_object_or_404(
        Solicitud.objects.visibles_para(request.user).select_related("tipo"), numero=numero
    )
    envios = solicitud.envios.select_related("usuario")
    version = request.GET.get("version", "")
    if version.isascii() and version.isdigit() and len(version) < 9:
        envio = get_object_or_404(envios, version=int(version))
    else:
        envio = envios.first()
    ficheros = (
        envio.ficheros.annotate(leidas=Count("paginas")).order_by("ruta_original") if envio else []
    )
    documentos = (
        Documento.objects.filter(fichero__envio=envio)
        .select_related("fichero")
        .prefetch_related("valores")
        .order_by("fichero__ruta_original", "pagina_inicio")
    )
    return render(
        request,
        "solicitudes/detalle.html",
        {
            "solicitud": solicitud,
            "envios": envios,
            "envio": envio,
            "ficheros": ficheros,
            "documentos": documentos,
        },
    )


def _fichero(request, pk):
    visibles = Solicitud.objects.visibles_para(request.user)
    return get_object_or_404(
        Fichero.objects.select_related("envio__solicitud"),
        pk=pk,
        envio__solicitud__in=visibles,
    )


@require_safe
def texto(request, pk):
    fichero = _fichero(request, pk)
    paginas = Paginator(fichero.paginas.all(), 20).get_page(request.GET.get("pagina"))
    return render(request, "solicitudes/texto.html", {"fichero": fichero, "pagina": paginas})


@require_POST
def reintentar(request, pk):
    fichero = _fichero(request, pk)
    E = Fichero.Estado
    # Sin archivo no hay nada que reintentar: estaba dañado dentro del ZIP.
    en_error = Fichero.objects.filter(pk=pk, estado=E.ERROR).exclude(archivo="")
    with transaction.atomic():
        aceptado = en_error.update(estado=E.PENDIENTE)
        if aceptado:
            procesar_fichero.defer(fichero_id=pk)
    if aceptado:
        fichero.envio.solicitud.recalcular_estado()
        messages.success(request, "Se volverá a procesar el fichero")
    else:
        messages.error(request, "Este fichero no se puede reintentar")
    return redirect("detalle", fichero.envio.solicitud.numero)


@require_POST
def analizar(request, pk):
    visibles = Solicitud.objects.visibles_para(request.user)
    documento = get_object_or_404(
        Documento.objects.select_related("fichero__envio__solicitud"),
        pk=pk,
        fichero__envio__solicitud__in=visibles,
    )
    solicitud = documento.fichero.envio.solicitud
    with transaction.atomic():
        bloqueado = Documento.objects.select_for_update().get(pk=pk)
        aceptado = not bloqueado.en_curso
        if aceptado:
            preparar_analisis(documento)
            analizar_documento.defer(documento_id=pk)
    if aceptado:
        solicitud.recalcular_estado()
        messages.success(request, "Se volverá a analizar el documento")
    else:
        messages.error(request, "El documento ya se está analizando")
    return redirect("detalle", solicitud.numero)
