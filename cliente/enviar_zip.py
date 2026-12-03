#!/usr/bin/env python3
"""Envía a la API los ZIP de una carpeta. Solo necesita Python 3.9 o posterior.

    enviar_zip.py --url https://servidor --carpeta RUTA --token-fichero RUTA

Los enviados se mueven a «enviados» y los que no se admiten, a «rechazados» con el motivo. Nunca
se borra nada. Está pensado para ejecutarse cada pocos minutos (cron, programador de tareas o RPA).

Códigos de salida: 0 correcto; 1 hay rechazados; 2 error de configuración o de permisos;
3 quedan pendientes por un fallo pasajero.
"""

import argparse
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import stat
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

BLOQUE = 1024 * 1024
PASAJEROS = {408, 429, 500, 502, 503, 504, 507}
BLOQUEO_CADUCADO = 6 * 3600


class ErrorConfiguracion(Exception):
    pass


class FalloPasajero(Exception):
    def __init__(self, mensaje, espera=None):
        super().__init__(mensaje)
        self.espera = espera


class Rechazado(Exception):
    pass


def log(texto):
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} {texto}", flush=True)


def leer_token(ruta):
    ruta = Path(ruta)
    try:
        if os.name == "posix" and ruta.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            raise ErrorConfiguracion(f"{ruta} debe ser legible solo por su dueño (chmod 600)")
        token = ruta.read_text(encoding="utf-8").strip()
    except OSError as e:
        raise ErrorConfiguracion(f"No se puede leer el token: {e}") from e
    if not re.fullmatch(r"[A-Za-z0-9_\-]{20,200}", token):
        raise ErrorConfiguracion("El fichero del token no contiene un token")
    return token


class Cliente:
    def __init__(self, url, token, ca=None, tiempo=300, permitir_http=False):
        partes = urlsplit(url)
        if partes.scheme not in ("https", "http") or not partes.hostname:
            raise ErrorConfiguracion("La URL no es válida")
        if partes.scheme == "http" and not permitir_http:
            raise ErrorConfiguracion("Solo se envía por HTTPS")
        if partes.username or partes.query or partes.fragment:
            raise ErrorConfiguracion("La URL no admite usuario ni parámetros")
        self.partes, self.token, self.tiempo = partes, token, tiempo
        self.ruta = partes.path.rstrip("/") + "/api/v1/envios/"
        self.contexto = None
        if partes.scheme == "https":
            try:
                self.contexto = ssl.create_default_context(cafile=ca)
            except (OSError, ssl.SSLError) as e:
                raise ErrorConfiguracion(f"No se puede usar el certificado de la CA: {e}") from e

    def _conexion(self):
        p = self.partes
        if p.scheme == "https":
            return http.client.HTTPSConnection(
                p.hostname, p.port, timeout=self.tiempo, context=self.contexto
            )
        return http.client.HTTPConnection(p.hostname, p.port, timeout=self.tiempo)

    def enviar(self, ruta, sustituir=False):
        """Envía un ZIP y devuelve la respuesta. No sigue redirecciones: expondrían el token."""
        with open(ruta, "rb") as f:
            h = hashlib.sha256()
            while bloque := f.read(BLOQUE):
                h.update(bloque)
            f.seek(0)
            largo = os.fstat(f.fileno()).st_size
            limite = secrets.token_hex(16)
            nombre = Path(ruta).name.replace("\\", "_").replace('"', "_")
            inicio = (
                f'--{limite}\r\nContent-Disposition: form-data; name="modo"\r\n\r\n'
                f"{'sustituir' if sustituir else 'anadir'}\r\n"
                f'--{limite}\r\nContent-Disposition: form-data; name="fichero"; '
                f'filename="{nombre}"\r\nContent-Type: application/zip\r\n\r\n'
            ).encode()
            fin = f"\r\n--{limite}--\r\n".encode()

            def cuerpo():
                yield inicio
                while bloque := f.read(BLOQUE):
                    yield bloque
                yield fin

            cabeceras = {
                "Authorization": f"Bearer {self.token}",
                "Content-Type": f"multipart/form-data; boundary={limite}",
                "Content-Length": str(len(inicio) + largo + len(fin)),
            }
            estado, espera, datos = self._pedir(cuerpo(), cabeceras)
        return self._interpretar(estado, espera, datos, h.hexdigest())

    def _pedir(self, cuerpo, cabeceras):
        conexion = self._conexion()
        try:
            try:
                conexion.request("POST", self.ruta, body=cuerpo, headers=cabeceras)
            except (BrokenPipeError, ConnectionResetError):
                # El servidor puede contestar y cerrar sin leer todo: se intenta leer por qué.
                pass
            r = conexion.getresponse()
            return r.status, r.getheader("Retry-After"), r.read(BLOQUE)
        except ssl.SSLCertVerificationError as e:
            raise ErrorConfiguracion(f"Certificado no válido: {e.verify_message}") from e
        except (OSError, http.client.HTTPException) as e:
            raise FalloPasajero(f"{type(e).__name__}: {e}") from e
        finally:
            conexion.close()

    @staticmethod
    def _interpretar(estado, espera, datos, sha):
        try:
            r = json.loads(datos)
            if not isinstance(r, dict):
                r = {}
        except ValueError:
            r = {}
        mensaje = str(r.get("mensaje") or f"HTTP {estado}")
        if estado in (200, 201):
            # Que sea de verdad la API, y que haya llegado íntegro.
            if estado == 201 and r.get("sha256") != sha:
                raise FalloPasajero("El servidor no confirma el contenido recibido")
            if "aportacion" not in r:
                raise FalloPasajero("Respuesta inesperada del servidor")
            return r
        if estado in (401, 403) and r.get("error") not in (
            "tipo_no_permitido",
            "sustituir_no_permitido",
        ):
            raise ErrorConfiguracion(mensaje)
        if estado in PASAJEROS:
            segundos = int(espera) if espera and espera.isdigit() else None
            raise FalloPasajero(mensaje, segundos)
        if estado in (400, 403, 413, 422) and r.get("error"):
            raise Rechazado(mensaje)
        raise ErrorConfiguracion(f"Respuesta inesperada (HTTP {estado}): revisa la URL")


def mover(ruta, destino):
    destino.mkdir(parents=True, exist_ok=True)
    final, n = destino / ruta.name, 1
    while final.exists():
        n += 1
        final = destino / f"{ruta.stem}({n}){ruta.suffix}"
    os.replace(ruta, final)
    return final


def listos(carpeta, segundos):
    """ZIP que han dejado de crecer, del más antiguo al más reciente."""

    def foto():
        r = {}
        for p in carpeta.iterdir():
            if p.suffix.lower() == ".zip" and p.is_file() and not p.is_symlink():
                s = p.stat()
                r[p] = (s.st_size, s.st_mtime_ns)
        return r

    antes = foto()
    if antes and segundos:
        time.sleep(segundos)
    despues = foto()
    estables = [p for p, v in despues.items() if antes.get(p) == v and v[0]]
    return sorted(estables, key=lambda p: despues[p][1])


class Cerrojo:
    """Evita dos ejecuciones a la vez sobre la misma carpeta."""

    def __init__(self, carpeta):
        self.ruta = carpeta / ".enviando"

    def __enter__(self):
        try:
            if time.time() - self.ruta.stat().st_mtime > BLOQUEO_CADUCADO:
                self.ruta.unlink()  # de una ejecución interrumpida
        except FileNotFoundError:
            pass
        try:
            os.close(os.open(self.ruta, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            raise ErrorConfiguracion(
                f"Ya hay otra ejecución en marcha. Si no es así, borra {self.ruta}"
            ) from None
        return self

    def renovar(self):
        os.utime(self.ruta)

    def __exit__(self, *args):
        self.ruta.unlink(missing_ok=True)


def enviar_con_reintentos(cliente, ruta, intentos, sustituir):
    for n in range(1, intentos + 1):
        try:
            return cliente.enviar(ruta, sustituir)
        except FalloPasajero as e:
            if n == intentos:
                raise
            espera = min(e.espera if e.espera is not None else 5 * 3 ** (n - 1), 600)
            log(f"{ruta.name}: {e}. Se reintenta en {espera} s")
            time.sleep(espera)


def procesar(cliente, carpeta, estable, intentos, sustituir, cerrojo):
    rechazados = pendientes = 0
    for ruta in listos(carpeta, estable):
        cerrojo.renovar()
        dia = f"{datetime.now():%Y-%m-%d}"
        try:
            r = enviar_con_reintentos(cliente, ruta, intentos, sustituir)
        except Rechazado as e:
            rechazados += 1
            final = mover(ruta, carpeta / "rechazados" / dia)
            final.with_name(final.name + ".txt").write_text(f"{e}\n", encoding="utf-8")
            log(f"{ruta.name}: RECHAZADO: {e}")
        except FalloPasajero as e:
            # Los demás fallarán igual: se deja para la próxima ejecución.
            log(f"{ruta.name}: pendiente: {e}")
            pendientes += 1
            break
        else:
            mover(ruta, carpeta / "enviados" / dia)
            repetido = " (ya se había recibido)" if r.get("repetido") else ""
            log(f"{ruta.name}: enviado, aportación {r['aportacion']}{repetido}")
    return 3 if pendientes else 1 if rechazados else 0


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", required=True, help="Dirección de la aplicación, con https://")
    p.add_argument("--carpeta", required=True, type=Path)
    p.add_argument("--token-fichero", required=True, help="Fichero que contiene solo el token")
    p.add_argument("--ca", help="Certificado de la CA, si es interna")
    p.add_argument("--estable", type=float, default=10, help="Segundos sin cambios (10)")
    p.add_argument("--intentos", type=int, default=4)
    p.add_argument("--tiempo", type=float, default=300, help="Segundos de espera máxima (300)")
    p.add_argument("--sustituir", action="store_true", help="Sustituye en lugar de añadir")
    p.add_argument("--permitir-http", action="store_true", help="Solo para pruebas locales")
    a = p.parse_args(argv)
    try:
        if not a.carpeta.is_dir():
            raise ErrorConfiguracion(f"No existe la carpeta {a.carpeta}")
        cliente = Cliente(a.url, leer_token(a.token_fichero), a.ca, a.tiempo, a.permitir_http)
        with Cerrojo(a.carpeta) as cerrojo:
            return procesar(cliente, a.carpeta, a.estable, a.intentos, a.sustituir, cerrojo)
    except ErrorConfiguracion as e:
        log(f"ERROR: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
