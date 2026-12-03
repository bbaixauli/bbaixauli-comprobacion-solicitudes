#!/bin/sh
# Crea .env con secretos aleatorios. No pisa uno existente: perder CLAVE_MAESTRA impide
# recuperar los secretos guardados.
set -eu
cd "$(dirname "$0")/.."
destino=${1:-.env}
if [ -e "$destino" ]; then
  echo "$destino ya existe: no se modifica" >&2
  exit 1
fi
umask 077
aleatorio() { head -c "$1" /dev/urandom | base64 | tr -d '\n' | tr '+/' '-_'; }
cat >"$destino" <<FIN
DEBUG=0
SECRET_KEY=$(aleatorio 50)
CLAVE_MAESTRA=$(aleatorio 32)
POSTGRES_PASSWORD=$(aleatorio 24)
FIN
echo "Creado $destino. Guarda una copia de CLAVE_MAESTRA fuera de este equipo."
