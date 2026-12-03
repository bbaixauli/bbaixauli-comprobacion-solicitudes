from django import forms
from django.core.paginator import Paginator
from django.shortcuts import render
from django.views.decorators.http import require_safe

from cuentas.permisos import solo_admin

from .models import Evento


class FiltroForm(forms.Form):
    usuario = forms.CharField(required=False)
    expediente = forms.CharField(required=False)
    accion = forms.CharField(label="Acción", required=False)
    desde = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))
    hasta = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}))


@solo_admin
@require_safe
def auditoria(request):
    eventos = Evento.objects.all()
    filtro = FiltroForm(request.GET)
    if filtro.is_valid():
        d = filtro.cleaned_data
        for campo, busqueda in (
            ("usuario", "nombre__icontains"), ("expediente", "expediente__contains"),
            ("accion", "accion__icontains"), ("desde", "fecha__date__gte"),
            ("hasta", "fecha__date__lte"),
        ):  # fmt: skip
            if d[campo]:
                eventos = eventos.filter(**{busqueda: d[campo]})
    pagina = Paginator(eventos, 100).get_page(request.GET.get("pagina"))
    parametros = request.GET.copy()
    parametros.pop("pagina", None)
    return render(
        request,
        "auditoria/auditoria.html",
        {"pagina": pagina, "filtro": filtro, "parametros": parametros.urlencode()},
    )
