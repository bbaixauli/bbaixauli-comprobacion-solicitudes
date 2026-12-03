#!/bin/bash
# Ingesta real con el worker de Compose: todos los ficheros deben acabar procesados.
set -euo pipefail
docker compose exec -T -d web python -m tests.llm_simulado
docker compose exec -T web python - <<'PY'
import io, zipfile, django
from PIL import Image, ImageDraw, ImageFont
from pillow_heif import register_heif_opener
register_heif_opener()
import os
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from configuracion.models import (
    CampoDocumento, ConfigLLM, DocumentoEsperado, TipoDocumento, TipoExpediente,
)
from cuentas.models import Usuario
from solicitudes.ingesta import ingestar_zip

im = Image.new("L", (1654, 2339), 255)
ImageDraw.Draw(im).text((150, 200), "SOLICITUD DE AYUDA", fill=0, font=ImageFont.load_default(70))
pdf = io.BytesIO()
im.save(pdf, "PDF", resolution=200)
jpeg, heic = io.BytesIO(), io.BytesIO()
im.rotate(90, expand=True).save(jpeg, "JPEG")
im.convert("RGB").save(heic, "HEIF")
contenidos = [pdf.getvalue(), pdf.getvalue() + b"\n", jpeg.getvalue(), heic.getvalue()]
tipo = TipoExpediente.objects.create(codigo="001234", nombre="Prueba")
doc = TipoDocumento.objects.create(nombre="Solicitud")
CampoDocumento.objects.create(tipo_documento=doc, clave="titulo", etiqueta="Título")
DocumentoEsperado.objects.create(tipo_expediente=tipo, tipo_documento=doc)
llm = ConfigLLM(pk=1, url="http://web:9000/v1", modelo="m", tiempo_maximo=20)
llm.clave = "x"
llm.save()
usuario, _ = Usuario.objects.get_or_create(username="prueba", rol="gestor")
for i in range(3):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for j in range(4):
            # Dos PDF, un JPEG girado y un HEIC, todos con el mismo texto.
            z.writestr(f"{j}.bin", contenidos[j])
    ingestar_zip(b, f"2026-001234-00000{i}.zip", usuario)
PY
consulta() { docker compose exec -T db psql -U solicitudes -Atc "$1"; }
for _ in $(seq 60); do
  [ "$(consulta "select count(*) from solicitudes_solicitud where estado='revisable'")" = 3 ] && break
  sleep 2
done
consulta "select estado, count(*) from solicitudes_fichero group by 1"
[ "$(consulta "select count(*) from solicitudes_fichero where estado='procesado'")" = 12 ]
[ "$(consulta "select count(*) from solicitudes_pagina where texto_ocr like '%SOLICITUD DE AYUDA%'")" = 12 ]
consulta "select estado, error, count(*) from solicitudes_documento group by 1, 2"
[ "$(consulta "select count(*) from solicitudes_documento where tipo_nombre='Solicitud'")" = 12 ]
[ "$(consulta "select count(*) from solicitudes_valorextraido where cita_verificada and valido")" = 12 ]
[ "$(consulta "select count(*) from solicitudes_llamadallm where error=''")" = 24 ]

# Informe con los datos extraídos.
docker compose exec -T web python - <<'PY'
import os, django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()
from cuentas.models import Usuario
from solicitudes import informes
from solicitudes.models import Solicitud
from solicitudes.tasks import generar_informe
i = informes.preparar(Solicitud.objects.first(), Usuario.objects.get(username="prueba"))
generar_informe.defer(informe_id=i.pk)
PY
for _ in $(seq 20); do
  [ "$(consulta "select count(*) from solicitudes_informe where estado='listo' and texto='Informe con AYUDA'")" = 1 ] && exit 0
  sleep 1
done
consulta "select estado, error, texto from solicitudes_informe"
exit 1
