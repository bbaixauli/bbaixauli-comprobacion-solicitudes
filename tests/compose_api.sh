#!/bin/bash
# Entrada automática sobre Compose, con curl y con el cliente de carpeta.
#   compose_api.sh URL [CA]    Deja creada la solicitud 2026-777777-000001
set -euo pipefail
url=${1:?uso: compose_api.sh URL [CA]}
ca=${2:-}
dir=$(mktemp -d)
umask 077
token() {
  docker compose exec -T web python manage.py shell -v 0 -c "
from django.utils import timezone
from api.models import ConfigAPI, TokenAPI
from configuracion.models import TipoExpediente
ConfigAPI(pk=1, activa=True, min_disco=1).save()
TipoExpediente.objects.get_or_create(codigo='777777', defaults={'nombre': 'API'})
t = TokenAPI(nombre='prueba $1', caduca=timezone.localdate(), todos_los_tipos=True)
print('TOKEN=' + t.generar()); t.save()" | sed -n 's/^TOKEN=//p'
}
token "$$" >"$dir/token"
printf 'Authorization: Bearer %s\n' "$(cat "$dir/token")" >"$dir/cabecera"
curl_=(curl --silent --header "@$dir/cabecera")
[ -n "$ca" ] && curl_+=(--cacert "$ca")
python3 - "$dir" <<'PY'
import sys, zipfile
for n in ("2026-777777-000001.zip", "malo.zip"):
    with zipfile.ZipFile(f"{sys.argv[1]}/{n}", "w") as z:
        z.writestr("a.txt", n)
PY
enviar() { "${curl_[@]}" -o "$dir/r" -w '%{http_code}' --form "fichero=@$1" "$url/api/v1/envios/"; }
test "$(enviar "$dir/2026-777777-000001.zip")" = 201
test "$(enviar "$dir/2026-777777-000001.zip")" = 200
test "$(enviar "$dir/malo.zip")" = 422
test "$(curl --silent ${ca:+--cacert "$ca"} -o /dev/null -w '%{http_code}' -X POST "$url/api/v1/envios/")" = 401
id=$("${curl_[@]}" --form "fichero=@$dir/2026-777777-000001.zip" "$url/api/v1/envios/" | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
for _ in $(seq 30); do
  "${curl_[@]}" "$url/api/v1/envios/$id/" | grep -q '"estado": "extraido"' && break
  sleep 1
done
"${curl_[@]}" "$url/api/v1/envios/$id/" | grep -q '"estado": "extraido"'

mkdir "$dir/entrada"
mv "$dir/2026-777777-000001.zip" "$dir/malo.zip" "$dir/entrada/"
args=(--url "$url" --carpeta "$dir/entrada" --token-fichero "$dir/token" --estable 1)
if [ -n "$ca" ]; then args+=(--ca "$ca"); else args+=(--permitir-http); fi
salida=0
python3 "$(dirname "$0")/../cliente/enviar_zip.py" "${args[@]}" || salida=$?
test "$salida" = 1
test -f "$dir"/entrada/enviados/*/2026-777777-000001.zip
test -f "$dir"/entrada/rechazados/*/malo.zip.txt
echo "API correcta"
