#!/bin/bash
# Copia, destruye y restaura la instalación de Compose que dejó compose_ingesta.sh.
set -euo pipefail
destino=$(mktemp -d)
consulta() { docker compose exec -T db psql -U solicitudes -Atc "$1"; }
huella() {
  consulta "select count(*) from solicitudes_solicitud"
  consulta "select md5(string_agg(sha256, '' order by id)) from solicitudes_fichero"
  consulta "select md5(string_agg(texto_ocr, '' order by id)) from solicitudes_pagina"
  consulta "select md5(string_agg(valor, '' order by id)) from solicitudes_valorextraido"
  consulta "select md5(string_agg(texto, '' order by id)) from solicitudes_informe"
}
antes=$(huella)
copia=$(desplegar/copia.sh "$destino" 2 | tail -1)
test "$(stat -c %a "$copia")" = 700
# No se restaura encima de una instalación con datos.
if desplegar/restaurar.sh "$copia"; then exit 1; fi
docker compose down --volumes
# Ni una copia alterada.
cp -r "$copia" "$destino/alterada"
printf x >>"$destino/alterada/datos.tar"
if desplegar/restaurar.sh "$destino/alterada"; then exit 1; fi
desplegar/restaurar.sh "$copia"
test "$antes" = "$(huella)"
# Con la misma CLAVE_MAESTRA, los secretos se leen.
docker compose exec -T web python manage.py shell -c \
  "from configuracion.models import ConfigLLM; assert ConfigLLM.actual().clave == 'x'; print('secreto legible')"
curl --fail --silent http://localhost:8000/salud/
# Rotación: de tres copias quedan las dos últimas.
for _ in 1 2; do sleep 1; desplegar/copia.sh "$destino" 2 >/dev/null; done
test "$(find "$destino" -maxdepth 1 -name '2*' | wc -l)" = 2
test -d "$destino/alterada"
echo "Copia y restauración correctas"
