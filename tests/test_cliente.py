"""El cliente de carpeta, contra la aplicación real y contra un servidor que falla."""

import importlib.util
import json
import os
import ssl
import threading
import time
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from django.conf import settings
from django.utils import timezone

from api.models import ConfigAPI, TokenAPI
from configuracion.models import TipoExpediente
from solicitudes.models import Envio

from .test_ingesta import NOMBRE, PDF, hacer_zip
from .test_llm_conexion import certificado

ORIGEN = settings.BASE_DIR / "cliente" / "enviar_zip.py"
spec = importlib.util.spec_from_file_location("enviar_zip", ORIGEN)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)
TOKEN = "sol_" + "x" * 43


@pytest.fixture
def carpeta(tmp_path):
    c = tmp_path / "entrada"
    c.mkdir()
    return c


@pytest.fixture
def ejecutar(tmp_path, carpeta, monkeypatch):
    esperas = []
    monkeypatch.setattr(cli.time, "sleep", esperas.append)

    def ejecutar(url, *args, token=TOKEN, http=True):
        f = tmp_path / "token"
        f.write_text(token + "\n")
        f.chmod(0o600)
        extra = ["--permitir-http"] if http else []
        return cli.main(
            ["--url", url, "--carpeta", str(carpeta), "--token-fichero", str(f), "--estable", "0",
             *extra, *args]
        )  # fmt: skip

    ejecutar.esperas = esperas
    return ejecutar


def dejar(carpeta, nombre=NOMBRE, contenido=None):
    (carpeta / nombre).write_bytes(hacer_zip(contenido).getvalue())
    return carpeta / nombre


def arbol(carpeta):
    return sorted(
        (p.relative_to(carpeta).parts[0], p.name) for p in carpeta.rglob("*") if p.is_file()
    )


# --- Contra la aplicación


@pytest.fixture
def aplicacion(live_server):
    ConfigAPI(pk=1, activa=True, min_disco=1).save()
    TipoExpediente.objects.create(codigo="001234", nombre="x")
    t = TokenAPI(
        nombre="RPA", caduca=timezone.localdate() + timedelta(days=1), todos_los_tipos=True
    )
    clave = t.generar()
    t.save()
    return live_server.url, clave


@pytest.mark.django_db(transaction=True)
def test_recorrido(aplicacion, ejecutar, carpeta, capsys):
    url, clave = aplicacion
    dejar(carpeta)
    dejar(carpeta, "2026-001234-000002_Ñ ó.zip")
    dejar(carpeta, "malo.zip")
    (carpeta / "otra cosa.txt").write_text("x")
    assert ejecutar(url, token=clave) == 1
    assert arbol(carpeta) == [
        ("enviados", NOMBRE), ("enviados", "2026-001234-000002_Ñ ó.zip"),
        ("otra cosa.txt", "otra cosa.txt"), ("rechazados", "malo.zip"),
        ("rechazados", "malo.zip.txt"),
    ]  # fmt: skip
    assert Envio.objects.count() == 2
    assert Envio.objects.get(solicitud__numero="2026-001234-000002").nombre_original == (
        "2026-001234-000002_Ñ ó.zip"
    )
    motivo = next(carpeta.rglob("malo.zip.txt")).read_text(encoding="utf-8")
    assert "El nombre debe empezar" in motivo
    assert clave not in capsys.readouterr().out
    assert ejecutar(url, token=clave) == 0  # nada pendiente


@pytest.mark.django_db(transaction=True)
def test_reenvio_y_nombres_repetidos(aplicacion, ejecutar, carpeta, capsys):
    url, clave = aplicacion
    for _ in range(2):
        dejar(carpeta)
        assert ejecutar(url, token=clave) == 0
    assert "ya se había recibido" in capsys.readouterr().out
    assert [n for _, n in arbol(carpeta)] == [NOMBRE.replace(".zip", "(2).zip"), NOMBRE]
    assert Envio.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_contenido_integro(aplicacion, ejecutar, carpeta):
    url, clave = aplicacion
    contenido = dejar(carpeta, contenido={"a.pdf": PDF + os.urandom(3_000_000)}).read_bytes()
    assert ejecutar(url, token=clave) == 0
    with Envio.objects.get().archivo.open() as f:
        assert f.read() == contenido


@pytest.mark.django_db(transaction=True)
def test_token_malo_no_mueve_nada(aplicacion, ejecutar, carpeta):
    dejar(carpeta)
    dejar(carpeta, "2026-001234-000002.zip")
    assert ejecutar(aplicacion[0]) == 2
    assert [c for c, _ in arbol(carpeta)] == [NOMBRE, "2026-001234-000002.zip"]


@pytest.mark.django_db(transaction=True)
def test_sustituir_sin_permiso_se_rechaza(aplicacion, ejecutar, carpeta):
    dejar(carpeta)
    assert ejecutar(aplicacion[0], "--sustituir", token=aplicacion[1]) == 1
    assert ("rechazados", NOMBRE) in arbol(carpeta)


# --- Contra un servidor que falla


class Falso:
    """Responde por turnos: (código, cabeceras, cuerpo), o "cortar"."""

    def __init__(self, *turnos, tls=None):
        self.turnos, self.peticiones = list(turnos), []
        yo = self

        class M(BaseHTTPRequestHandler):
            def do_POST(self):
                turno = yo.turnos.pop(0) if yo.turnos else (500, {}, "")
                yo.peticiones.append(dict(self.headers))
                if turno == "cortar":
                    self.connection.close()
                    return
                codigo, cabeceras, cuerpo = turno
                if codigo != 413:
                    self.rfile.read(int(self.headers["Content-Length"]))
                if callable(cuerpo):
                    cuerpo = cuerpo()
                datos = (cuerpo if isinstance(cuerpo, str) else json.dumps(cuerpo)).encode()
                self.send_response(codigo)
                for k, v in cabeceras.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def log_message(self, *a):
                pass

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), M)
        esquema = "http"
        if tls:
            self.http.socket = tls.wrap_socket(self.http.socket, server_side=True)
            esquema = "https"
        self.url = f"{esquema}://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()


def bien(carpeta):
    import hashlib

    sha = hashlib.sha256((carpeta / NOMBRE).read_bytes()).hexdigest()
    return (201, {}, {"aportacion": 1, "sha256": sha})


@pytest.mark.parametrize(
    "fallo", ["cortar", (503, {}, ""), (500, {}, "<html>"), (429, {}, {"error": "x"}),
              (502, {}, ""), (201, {}, {"aportacion": 1, "sha256": "otra"}), (200, {}, "<html>")]
)  # fmt: skip
def test_se_recupera_de_un_fallo_pasajero(ejecutar, carpeta, fallo):
    dejar(carpeta)
    s = Falso(fallo, fallo, bien(carpeta))
    assert ejecutar(s.url) == 0
    assert len(s.peticiones) == 3 and ejecutar.esperas == [5, 15]
    assert arbol(carpeta) == [("enviados", NOMBRE)]


def test_respeta_la_espera_que_pide_el_servidor(ejecutar, carpeta):
    dejar(carpeta)
    s = Falso(
        (503, {"Retry-After": "42"}, ""), (429, {"Retry-After": "99999"}, ""),
        (503, {"Retry-After": "raro"}, ""), bien(carpeta),
    )  # fmt: skip
    assert ejecutar(s.url) == 0
    assert ejecutar.esperas == [42, 600, 45]


def test_si_no_se_recupera_queda_pendiente(ejecutar, carpeta):
    dejar(carpeta)
    dejar(carpeta, "2026-001234-000002.zip")
    s = Falso()
    assert ejecutar(s.url) == 3
    assert len(s.peticiones) == 4  # no insiste con los demás
    assert len(arbol(carpeta)) == 2 and not (carpeta / ".enviando").exists()


def test_servidor_caido(ejecutar, carpeta):
    dejar(carpeta)
    assert ejecutar("http://127.0.0.1:1") == 3


@pytest.mark.parametrize("codigo", [400, 413, 422])
def test_rechazo(ejecutar, carpeta, codigo):
    dejar(carpeta)
    s = Falso((codigo, {}, {"error": "x", "mensaje": "Motivo"}))
    assert ejecutar(s.url) == 1 and len(s.peticiones) == 1
    assert ("rechazados", NOMBRE) in arbol(carpeta)


@pytest.mark.parametrize(
    "respuesta", [(401, {}, {"error": "token_no_valido"}), (403, {}, {"error": "api_desactivada"}),
                  (403, {}, "<html>proxy"), (404, {}, "<html>"), (400, {}, "<html>proxy"),
                  (301, {"Location": "http://127.0.0.1:1/"}, ""), (302, {"Location": "/"}, "")]
)  # fmt: skip
def test_ante_un_error_de_configuracion_no_se_mueve_nada(ejecutar, carpeta, respuesta):
    dejar(carpeta)
    s = Falso(respuesta)
    assert ejecutar(s.url) == 2
    assert arbol(carpeta) == [(NOMBRE, NOMBRE)] and len(s.peticiones) == 1


def test_por_http_no_se_envia_nada(ejecutar, carpeta):
    dejar(carpeta)
    s = Falso(bien(carpeta))
    assert ejecutar(s.url, http=False) == 2
    assert s.peticiones == [] and arbol(carpeta) == [(NOMBRE, NOMBRE)]


def test_tls(ejecutar, carpeta, tmp_path):
    contexto, ca = certificado(tmp_path)
    (tmp_path / "ca.pem").write_text(ca)
    dejar(carpeta)
    s = Falso(bien(carpeta), tls=contexto)
    assert ejecutar(s.url, http=False) == 2  # CA desconocida: no se envía nada
    assert s.peticiones == []
    assert ejecutar(s.url, "--ca", str(tmp_path / "ca.pem"), http=False) == 0
    assert s.peticiones[0]["Authorization"] == f"Bearer {TOKEN}"
    assert isinstance(contexto, ssl.SSLContext)


# --- Configuración y carpeta


@pytest.mark.parametrize("url", ["ftp://x", "x", "https://", "https://u:p@x",
                                 "https://x?a=1"])  # fmt: skip
def test_url_no_valida(ejecutar, carpeta, url):
    dejar(carpeta)
    assert ejecutar(url, http=False) == 2


@pytest.mark.parametrize("token", ["", "corto", "con espacios " * 5, "x\ny" * 20])
def test_token_no_valido(ejecutar, token):
    assert ejecutar("https://x", token=token) == 2


def test_fichero_de_token_legible_por_otros(tmp_path, carpeta):
    f = tmp_path / "t"
    f.write_text(TOKEN)
    f.chmod(0o644)
    args = ["--url", "https://x", "--carpeta", str(carpeta), "--token-fichero"]
    assert cli.main([*args, str(f)]) == 2
    assert cli.main([*args, str(tmp_path / "no")]) == 2
    f.chmod(0o600)
    args[3] = str(tmp_path / "no existe")
    assert cli.main([*args, str(f)]) == 2


def test_una_ejecucion_a_la_vez(ejecutar, carpeta):
    dejar(carpeta)
    (carpeta / ".enviando").touch()
    s = Falso(bien(carpeta))
    assert ejecutar(s.url) == 2 and (carpeta / ".enviando").exists()
    viejo = time.time() - 7 * 3600
    os.utime(carpeta / ".enviando", (viejo, viejo))
    assert ejecutar(s.url) == 0 and not (carpeta / ".enviando").exists()


def test_no_se_envia_lo_que_aun_crece(carpeta, monkeypatch):
    crece, estable = dejar(carpeta, "a.zip"), dejar(carpeta, "b.ZIP")
    (carpeta / "vacio.zip").touch()
    os.symlink(estable, carpeta / "enlace.zip")
    (carpeta / "carpeta.zip").mkdir()

    def mientras(segundos):
        assert segundos == 7
        with open(crece, "ab") as f:
            f.write(b"x")
        dejar(carpeta, "nuevo.zip")

    monkeypatch.setattr(cli.time, "sleep", mientras)
    assert cli.listos(carpeta, 7) == [estable]


def test_del_mas_antiguo_al_mas_reciente(carpeta):
    for n, nombre in enumerate(("c.zip", "a.zip", "b.zip")):
        os.utime(dejar(carpeta, nombre), (n, n))
    assert [p.name for p in cli.listos(carpeta, 0)] == ["c.zip", "a.zip", "b.zip"]


def test_solo_biblioteca_estandar():
    import ast
    import sys

    arbol_ = ast.parse(ORIGEN.read_text())
    modulos = {
        (n.module if isinstance(n, ast.ImportFrom) else a.name).split(".")[0]
        for n in ast.walk(arbol_)
        if isinstance(n, ast.Import | ast.ImportFrom)
        for a in n.names
    }
    assert modulos <= set(sys.stdlib_module_names)
