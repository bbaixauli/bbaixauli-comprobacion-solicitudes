import logging

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_safe

from config.tls import CANoValida
from cuentas.permisos import solo_admin

from . import llm
from .forms import (
    CamposFormSet,
    ClonarForm,
    ConfigLLMForm,
    EsperadosFormSet,
    LimitesForm,
    TipoDocumentoForm,
    TipoExpedienteForm,
)
from .models import ConfigLLM, LimitesSubida, TipoDocumento, TipoExpediente

log = logging.getLogger(__name__)
formulario = require_http_methods(["GET", "POST"])


def _registrar(request, accion, objeto):
    log.info(
        "%s %s %s por el usuario %s", accion, type(objeto).__name__, objeto.pk, request.user.pk
    )


def _editar(request, objeto, Formulario, Filas, plantilla, destino):
    form = Formulario(request.POST or None, instance=objeto)
    filas = Filas(request.POST or None, instance=form.instance, prefix="filas")
    if request.method == "POST":
        # Se validan ambos para mostrar todos los errores a la vez.
        validos = [form.is_valid(), filas.is_valid()]
        if all(validos):
            with transaction.atomic():
                guardado = form.save()
                filas.save()
            _registrar(request, "Guardado", guardado)
            messages.success(request, "Cambios guardados")
            return redirect(destino, guardado.pk)
        # Un formulario no válido puede haber modificado el objeto en memoria.
        if objeto is not None:
            objeto = type(objeto).objects.get(pk=objeto.pk)
    return render(request, plantilla, {"form": form, "filas": filas, "objeto": objeto})


def _borrar(request, objeto, volver, en_uso):
    if request.method == "POST":
        pk = objeto.pk
        try:
            objeto.delete()
        except ProtectedError:
            messages.error(request, en_uso)
        else:
            objeto.pk = pk
            _registrar(request, "Borrado", objeto)
            messages.success(request, "Borrado")
        return redirect(volver)
    return render(request, "configuracion/borrar.html", {"objeto": objeto, "volver": volver})


# --- Tipos de expediente


@solo_admin
@require_safe
def expedientes(request):
    tipos = TipoExpediente.objects.annotate(num_documentos=Count("esperados"))
    return render(request, "configuracion/expedientes.html", {"tipos": tipos})


@solo_admin
@formulario
def expediente(request, pk=None):
    objeto = get_object_or_404(TipoExpediente, pk=pk) if pk else None
    return _editar(
        request,
        objeto,
        TipoExpedienteForm,
        EsperadosFormSet,
        "configuracion/expediente.html",
        "expediente",
    )


@solo_admin
@formulario
def expediente_clonar(request, pk):
    original = get_object_or_404(TipoExpediente, pk=pk)
    form = ClonarForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        copia = original.clonar(**form.cleaned_data)
        _registrar(request, "Clonado", copia)
        messages.success(request, "Copia creada como inactiva: revísala y actívala")
        return redirect("expediente", copia.pk)
    return render(request, "configuracion/clonar.html", {"form": form, "objeto": original})


@solo_admin
@formulario
def expediente_borrar(request, pk):
    return _borrar(
        request,
        get_object_or_404(TipoExpediente, pk=pk),
        "expedientes",
        "No se puede borrar: hay solicitudes de este tipo. Puedes desactivarlo.",
    )


# --- Tipos de documento


@solo_admin
@require_safe
def documentos(request):
    tipos = TipoDocumento.objects.annotate(
        num_campos=Count("campos", distinct=True), num_usos=Count("esperados", distinct=True)
    )
    return render(request, "configuracion/documentos.html", {"tipos": tipos})


@solo_admin
@formulario
def documento(request, pk=None):
    objeto = get_object_or_404(TipoDocumento, pk=pk) if pk else None
    return _editar(
        request,
        objeto,
        TipoDocumentoForm,
        CamposFormSet,
        "configuracion/documento.html",
        "documento",
    )


@solo_admin
@formulario
def documento_borrar(request, pk):
    return _borrar(
        request,
        get_object_or_404(TipoDocumento, pk=pk),
        "documentos",
        "No se puede borrar: lo usa algún tipo de expediente o alguna corrección.",
    )


# --- LLM y límites


@solo_admin
@formulario
def config_llm(request):
    diagnostico = None
    form = ConfigLLMForm(request.POST or None, instance=ConfigLLM.actual())
    if request.method == "POST" and form.is_valid():
        if "diagnosticar" in request.POST:
            try:
                diagnostico = llm.diagnosticar(form.instance)
            except CANoValida as e:
                messages.error(request, str(e))
        elif "probar" in request.POST:
            try:
                messages.success(request, llm.probar(form.instance))
            except llm.LLMNoDisponible as e:
                messages.error(request, str(e))
        else:
            _registrar(request, "Guardado", form.save())
            messages.success(request, "Configuración guardada")
            return redirect("config_llm")
    return render(
        request,
        "configuracion/simple.html",
        {"form": form, "titulo": "LLM", "probar": True, "diagnostico": diagnostico},
    )


@solo_admin
@formulario
def limites(request):
    form = LimitesForm(request.POST or None, instance=LimitesSubida.actual())
    if request.method == "POST" and form.is_valid():
        _registrar(request, "Guardado", form.save())
        messages.success(request, "Límites guardados")
        return redirect("limites")
    return render(
        request, "configuracion/simple.html", {"form": form, "titulo": "Límites de subida"}
    )
