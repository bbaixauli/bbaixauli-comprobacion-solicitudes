# Instalación

## Requisitos
- Docker o Podman con Docker Compose 2.24 o posterior.
- Memoria: 2 GB de base y hasta 3 GB por documento en proceso, en el peor caso.
- Un proxy que ponga el HTTPS.
- Acceso desde los contenedores a Active Directory (LDAPS o StartTLS) y a LiteLLM.

## Configuración
```sh
desplegar/generar_env.sh     # crea .env con secretos aleatorios
```
Completa `.env` con los valores de [.env.example](../.env.example):

| Variable | Significado |
|---|---|
| `DEBUG` | `0` fuera de desarrollo. Obliga a HTTPS y a definir los secretos |
| `SECRET_KEY` | Firma las sesiones. Cambiarla las cierra todas |
| `CLAVE_MAESTRA` | Cifra las contraseñas guardadas (LDAP y LLM). **Guárdala también fuera de este equipo**: sin ella hay que volver a introducirlas |
| `POSTGRES_PASSWORD` | Contraseña de la base de datos. Se fija al crearla |
| `ALLOWED_HOSTS` | Nombres por los que se accede, separados por comas. Incluye solo los reales |
| `CSRF_TRUSTED_ORIGINS` | Los mismos con `https://` y, si no es el 443, el puerto |
| `PROXY_HTTPS` | `1` si el proxy fija siempre `X-Forwarded-Proto` |
| `NUM_PROXIES` | Proxies que añaden `X-Forwarded-For`. Con un valor mayor que el real, la IP se podría falsear |
| `HSTS_SEGUNDOS` | Por defecto un año. `0` lo desactiva |
| `WORKER_CONCURRENCIA` | Documentos en OCR a la vez; cada uno usa un núcleo |
| `WORKER_LLM_CONCURRENCIA` | Análisis en curso o en espera. El límite de llamadas se fija en la aplicación |
| `PUERTO` | Puerto local de `web`, solo en `127.0.0.1` |

## Arranque
```sh
docker compose up --build --detach --wait web worker worker-llm
docker compose exec web python manage.py crear_cuenta_emergencia NOMBRE
```
La cuenta local permite entrar si Active Directory no está disponible o mal configurado. Usa una contraseña larga y guárdala.

Después, en la aplicación: **Active Directory**, **LLM**, **Límites**, **Conservación** y, si hay entrada automática, **API**.

## Proxy
Debe **fijar** estas cabeceras, descartando las que envíe el cliente, y admitir el tamaño máximo de ZIP configurado:
- `X-Forwarded-Proto: https`
- `X-Forwarded-For`: la dirección del cliente
- `Host`: el nombre público

Si se usa la API, es preferible que el proxy **rechace** `/api/` por HTTP en lugar de redirigirlo: un cliente que siga la redirección no notaría que su token ha viajado sin cifrar.

Nadie debe llegar a `web` sin pasar por el proxy. Comprobación de estado: `/salud/`, que responde también por HTTP.

## Pruebas con HTTPS
[compose.https.yaml](../compose.https.yaml) añade Caddy con una CA propia:

```sh
desplegar/generar_env.sh
docker compose -f compose.yaml -f compose.https.yaml up --build
```

Abre <https://localhost:8443>. El navegador avisará de que no conoce la CA. Para que confíe en ella, impórtala solo en equipos de prueba:

```sh
docker compose -f compose.yaml -f compose.https.yaml cp proxy:/data/caddy/pki/authorities/local/root.crt ca.crt
```

`NOMBRE_HTTPS`, `PUERTO_HTTPS` y `PUERTO_HTTP` cambian el nombre y los puertos. Si ya usabas el Compose de desarrollo, la contraseña de su base de datos será otra: usa otro proyecto (`-p pruebas`) o borra sus volúmenes.

## Active Directory
Hacen falta el servidor, una cuenta de solo lectura, el DN base y los DN de los grupos de gestores y administradores. Si la CA es interna, su certificado en PEM.
- Se admiten grupos anidados. El grupo principal de una cuenta no cuenta.
- El rol se lee al entrar: un cambio de grupo tarda como máximo 8 horas.
- Un dominio y un servidor.

## Actualizar
Haz una [copia](operacion.md#copias) y después:
```sh
git pull && docker compose up --build --detach --wait web worker worker-llm
```
Las migraciones se aplican solas. Para volver atrás, restaura la copia con la versión anterior del código.
