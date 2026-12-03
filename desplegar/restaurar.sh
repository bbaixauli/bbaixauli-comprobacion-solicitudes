#!/bin/bash
# Restaura una copia en una instalación NUEVA (base de datos y volumen vacíos).
#   desplegar/restaurar.sh CARPETA_DE_LA_COPIA
# Antes: el mismo .env (al menos CLAVE_MAESTRA) y la misma versión del código o posterior.
set -euo pipefail
copia=$(cd "${1:?uso: restaurar.sh CARPETA_DE_LA_COPIA}" && pwd)
cd "$(dirname "$0")/.."
(cd "$copia" && sha256sum --check --quiet SHA256SUMS)
docker compose up --detach --wait db
psql() { docker compose exec -T db psql -U solicitudes -v ON_ERROR_STOP=1 "$@" solicitudes; }
if [ "$(psql -Atc "select count(*) from information_schema.tables where table_schema='public'")" != 0 ]; then
  echo "La base de datos no está vacía: no se restaura" >&2
  exit 1
fi
if [ -n "$(docker compose run --rm -T --no-deps --entrypoint ls web -A /datos)" ]; then
  echo "El volumen de ficheros no está vacío: no se restaura" >&2
  exit 1
fi
docker compose exec -T db pg_restore -U solicitudes --exit-on-error --single-transaction \
  --no-owner -d solicitudes <"$copia/base.dump"
docker compose run --rm -T --no-deps --entrypoint tar web -C /datos -xf - <"$copia/datos.tar"
docker compose up --detach --wait web worker worker-llm
docker compose exec -T web python manage.py verificar_ficheros
