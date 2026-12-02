# bbaixauli-comprobacion-solicitudes
Comprueba solicitudes de procedimientos.

## Arranque
```sh
docker compose up --build
```
Estado: http://localhost:8000/salud/. Los valores por defecto son de desarrollo; para otros entornos, copia `.env.example` a `.env`.

## Desarrollo
Requiere [uv](https://docs.astral.sh/uv/) y un PostgreSQL accesible con un usuario que pueda crear bases de datos (variables `POSTGRES_*`).
```sh
export DEBUG=1 POSTGRES_PASSWORD=...
uv sync
uv run python manage.py migrate
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

**No subas expedientes ni datos personales al repositorio.**
