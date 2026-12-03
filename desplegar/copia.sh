#!/bin/bash
# Copia de la base de datos y de los ficheros.
#   desplegar/copia.sh DESTINO [COPIAS_A_CONSERVAR]
# Contiene datos personales: DESTINO debe estar cifrado y fuera de este equipo. No incluye .env:
# guarda CLAVE_MAESTRA aparte. Para otro proyecto o ficheros de Compose, usa COMPOSE_FILE,
# COMPOSE_PROJECT_NAME y COMPOSE_ENV_FILES.
set -euo pipefail
raiz=${1:?uso: copia.sh DESTINO [COPIAS_A_CONSERVAR]}
conservar=${2:-}
umask 077
mkdir -p "$raiz"
raiz=$(cd "$raiz" && pwd)
cd "$(dirname "$0")/.."
nombre=$(date +%Y%m%d-%H%M%S)
parcial="$raiz/.parcial-$nombre"
mkdir "$parcial"
trap 'rm -rf -- "${parcial:?}"' EXIT

# Primero la base de datos: los ficheros no cambian nunca, así que los que cita estarán en la
# copia que se hace después.
docker compose exec -T db pg_dump -U solicitudes -Fc solicitudes >"$parcial/base.dump"
docker compose exec -T web tar -C /datos -cf - . >"$parcial/datos.tar"
(cd "$parcial" && sha256sum base.dump datos.tar >SHA256SUMS)
mv "$parcial" "$raiz/$nombre"
trap - EXIT
echo "$raiz/$nombre"

if [ -n "$conservar" ]; then
  # Solo carpetas con el nombre que genera este guion.
  find "$raiz" -mindepth 1 -maxdepth 1 -type d -regextype posix-extended \
    -regex '.*/[0-9]{8}-[0-9]{6}' | sort -r | tail -n "+$((conservar + 1))" |
    while read -r vieja; do rm -rf -- "${vieja:?}"; done
fi
