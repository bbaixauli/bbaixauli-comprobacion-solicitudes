"""Prueba de carga sobre Compose, con el LLM simulado. No forma parte de la suite.

docker compose exec -T -d web python -m tests.llm_simulado
docker compose exec -T web python -m tests.carga SOLICITUDES FICHEROS PAGINAS
"""

import concurrent.futures as cf
import io
import os
import statistics
import sys
import time
import urllib.request
import zipfile

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.contrib.sessions.backends.db import SessionStore  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from configuracion.models import (  # noqa: E402
    ConfigLLM,
    DocumentoEsperado,
    TipoDocumento,
    TipoExpediente,
)
from cuentas.models import Usuario  # noqa: E402
from solicitudes.ingesta import ingestar_zip  # noqa: E402
from solicitudes.models import Documento, Fichero, Solicitud  # noqa: E402


def pdf(paginas):
    def pagina(n):
        im = Image.new("L", (1654, 2339), 255)
        d = ImageDraw.Draw(im)
        for i in range(40):
            d.text((120, 100 + 50 * i), f"Línea {i} de la página {n} con texto de prueba",
                   fill=0, font=ImageFont.load_default(34))  # fmt: skip
        return im

    b = io.BytesIO()
    primera, *resto = (pagina(n) for n in range(paginas))
    primera.save(b, "PDF", resolution=200, save_all=True, append_images=resto)
    return b.getvalue()


def main(solicitudes, ficheros, paginas):
    tipo, _ = TipoExpediente.objects.get_or_create(codigo="999999", defaults={"nombre": "Carga"})
    doc, _ = TipoDocumento.objects.get_or_create(nombre="Carga")
    DocumentoEsperado.objects.get_or_create(tipo_expediente=tipo, tipo_documento=doc)
    llm = ConfigLLM(pk=1, url="http://web:9000/v1", modelo="m", concurrencia=5)
    llm.clave = "x"
    llm.save()
    usuario, _ = Usuario.objects.get_or_create(username="carga", rol="gestor")
    contenido = pdf(paginas)
    inicio = time.monotonic()
    for n in range(solicitudes):
        b = io.BytesIO()
        with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
            for f in range(ficheros):
                z.writestr(f"{f}.pdf", contenido + f"\n%{n}-{f}".encode())
        ingestar_zip(b, f"2026-999999-{n:06}.zip", usuario)
    print(f"Subidas: {solicitudes} en {time.monotonic() - inicio:.1f} s")

    sesion = SessionStore()
    sesion["_auth_user_id"] = str(usuario.pk)
    sesion["_auth_user_backend"] = "cuentas.backends.LocalBackend"
    sesion["_auth_user_hash"] = usuario.get_session_auth_hash()
    sesion.create()

    def pedir(ruta):
        p = urllib.request.Request(
            f"http://127.0.0.1:8000{ruta}", headers={"Cookie": f"sessionid={sesion.session_key}"}
        )
        t = time.monotonic()
        with urllib.request.urlopen(p, timeout=60) as r:  # noqa: S310
            r.read()
            return time.monotonic() - t, r.status

    # 20 personas consultando mientras se procesa.
    rutas = ["/", "/solicitudes/2026-999999-000000/"] * 200
    with cf.ThreadPoolExecutor(20) as grupo:
        r = list(grupo.map(pedir, rutas))
    tiempos = sorted(t for t, _ in r)
    print(
        f"Consultas: {len(r)}, errores {sum(s != 200 for _, s in r)}, "
        f"mediana {statistics.median(tiempos):.2f} s, p95 {tiempos[int(len(r) * 0.95)]:.2f} s"
    )
    while Solicitud.objects.filter(tipo=tipo).exclude(estado="revisable").exists():
        time.sleep(1)
        if time.monotonic() - inicio > 1500:
            print("No ha terminado a tiempo")
            break
    total = time.monotonic() - inicio
    paginas_totales = solicitudes * ficheros * paginas
    print(f"Procesado: {total:.0f} s, {paginas_totales} páginas, {paginas_totales / total:.1f}/s")
    mal = Fichero.objects.filter(envio__solicitud__tipo=tipo).exclude(estado="procesado").count()
    sin = Documento.objects.filter(fichero__envio__solicitud__tipo=tipo).exclude(estado="analizado")
    print(f"Ficheros sin procesar: {mal}. Documentos sin analizar: {sin.count()}")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:4]))
