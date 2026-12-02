# bbaixauli-comprobacion-solicitudes
Comprueba solicitudes de procedimientos.

## Arranque
```sh
docker compose up --build
```
Estado: http://localhost:8000/salud/. Los valores por defecto son de desarrollo; para otros entornos, copia `.env.example` a `.env`.

## Primer acceso
Crea la cuenta local de emergencia y configura Active Directory desde la aplicación:
```sh
docker compose exec web python manage.py crear_cuenta_emergencia NOMBRE
```
- El rol se obtiene de los grupos de AD (también anidados) **al entrar**; un cambio de grupo se aplica en el siguiente acceso, como máximo a las 8 horas. El grupo principal de una cuenta no cuenta como pertenencia.
- Guarda `CLAVE_MAESTRA` fuera de la base de datos: sin ella no se recuperan los secretos cifrados.
- Fuera de desarrollo (`DEBUG=0`) las cookies exigen HTTPS.

## Desarrollo
Requiere [uv](https://docs.astral.sh/uv/), las cabeceras de libldap y libsasl, Tesseract con español y catalán (`libldap2-dev libsasl2-dev tesseract-ocr tesseract-ocr-spa tesseract-ocr-cat` en Debian) y un PostgreSQL accesible con un usuario que pueda crear bases de datos (variables `POSTGRES_*`).
```sh
export DEBUG=1 POSTGRES_PASSWORD=...
uv sync
uv run python manage.py migrate
uv run pytest
# Pruebas contra un Active Directory (Samba) en contenedor; sin esto se omiten:
bash tests/ad/preparar.sh /tmp/ca.pem && AD_PRUEBAS_CA=/tmp/ca.pem uv run pytest
# Pruebas en navegador; sin esto se omiten (NAVEGADOR=ruta usa un Chromium ya instalado):
uv run playwright install chromium && NAVEGADOR=1 uv run pytest -m navegador
uv run ruff check . && uv run ruff format --check .
```

**No subas expedientes ni datos personales al repositorio.**

## Evaluar el análisis
Mide el acierto con expedientes reales etiquetados, **fuera del repositorio**. Requiere el LLM y los tipos configurados; no guarda documentos ni resultados, pero los envía al LLM configurado.
```sh
uv run python manage.py evaluar /ruta/carpeta --minimo-tipos 90 --minimo-campos 85
```
`/ruta/carpeta` contiene los ZIP y `etiquetas.json`; el formato se explica en `manage.py evaluar --help`.
