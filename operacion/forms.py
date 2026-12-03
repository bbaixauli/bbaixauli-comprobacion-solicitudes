from django import forms

from configuracion.models import TipoExpediente

from .conservacion import dias_de, vencidas_de
from .models import ConfigConservacion


class ConservacionForm(forms.ModelForm):
    confirmar = forms.BooleanField(
        label="Confirmo el borrado de las solicitudes ya vencidas", required=False
    )

    class Meta:
        model = ConfigConservacion
        fields = ["dias", "dias_auditoria"]

    def clean(self):
        datos = super().clean()
        if not self.errors:
            nueva = ConfigConservacion(dias=datos["dias"])
            total = sum(
                vencidas_de(t, dias_de(t, nueva)).count()
                for t in TipoExpediente.objects.filter(
                    conservacion=TipoExpediente.Conservacion.DEFECTO
                )
            )
            if total and "dias" in self.changed_data and not datos["confirmar"]:
                self.add_error("confirmar", f"Con este plazo se borrarían ya {total} solicitudes.")
        return datos
