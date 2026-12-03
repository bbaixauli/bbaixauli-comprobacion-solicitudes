from django import forms

from configuracion.models import TipoDocumento, TipoExpediente

from .models import Solicitud


class VariosFicheros(forms.ClearableFileInput):
    allow_multiple_selected = True


class CampoVariosFicheros(forms.FileField):
    widget = VariosFicheros

    def clean(self, data, initial=None):
        ficheros = data or [None]  # sin ficheros, el error habitual de campo obligatorio
        return [super(CampoVariosFicheros, self).clean(f, initial) for f in ficheros]


class SubidaForm(forms.Form):
    ficheros = CampoVariosFicheros(
        label="Ficheros ZIP",
        allow_empty_file=True,  # la ingesta da un mensaje por fichero
        widget=VariosFicheros(attrs={"accept": ".zip", "multiple": True}),
        help_text="El nombre debe empezar por el número de expediente: AAAA-TTTTTT-NNNNNN.",
    )


class FiltroForm(forms.Form):
    numero = forms.CharField(label="Número", required=False)
    tipo = forms.ModelChoiceField(
        TipoExpediente.objects.all(), required=False, empty_label="Todos", to_field_name="codigo"
    )
    estado = forms.ChoiceField(choices=[("", "Todos"), *Solicitud.Estado.choices], required=False)


class TipoForm(forms.Form):
    tipo = forms.ModelChoiceField(
        TipoDocumento.objects.none(),
        label="Tipo de documento",
        required=False,
        empty_label="Ninguno de los esperados",
    )

    def __init__(self, tipo_expediente, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["tipo"].queryset = TipoDocumento.objects.filter(
            esperados__tipo_expediente=tipo_expediente
        )
