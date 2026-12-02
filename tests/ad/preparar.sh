#!/bin/bash
# Arranca el AD de pruebas y deja su CA en el fichero indicado.
set -euo pipefail
ca=${1:?uso: preparar.sh fichero-ca}
docker build -q --load -t ad-pruebas "$(dirname "$0")"
docker rm -f ad-pruebas >/dev/null 2>&1 || true
docker run -d --name ad-pruebas -p 127.0.0.1:3890:389 -p 127.0.0.1:6360:636 ad-pruebas >/dev/null
for _ in $(seq 90); do
  if docker exec ad-pruebas ldbsearch -H ldap://127.0.0.1 -s base -b '' dnsHostName >/dev/null 2>&1 \
    && docker logs ad-pruebas 2>&1 | grep -q 'AD listo'; then
    docker exec ad-pruebas cat /var/lib/samba/private/tls/ca.pem >"$ca"
    echo "AD de pruebas disponible"
    exit 0
  fi
  sleep 1
done
docker logs ad-pruebas
exit 1
