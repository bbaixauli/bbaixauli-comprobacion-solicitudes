"""Comprobación de certificados. Se puede ampliar o relajar, pero nunca desactivar."""

import ssl
from pathlib import Path

CA_SISTEMA = [
    ssl.get_default_verify_paths().cafile,
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/tls/certs/ca-bundle.crt",  # Red Hat
]


class CANoValida(Exception):
    """Distinto de un fallo al conectar: el problema es lo que se ha pegado en la aplicación."""


def contexto(ca_pem="", ca_sistema=True, estricto=True):
    """Contexto TLS que siempre comprueba el certificado y el nombre.

    Con `ca_pem`, confía en esa CA y, si `ca_sistema`, también en las del sistema. Sin
    `estricto` admite CA antiguas sin los atributos que exige Python 3.13.
    """
    ca_pem = ca_pem.strip()
    try:
        if ca_pem and not ca_sistema:
            c = ssl.create_default_context(cadata=ca_pem)
        else:
            c = ssl.create_default_context()
            if ca_pem:
                c.load_verify_locations(cadata=ca_pem)
    except (ssl.SSLError, ValueError, TypeError) as e:
        raise CANoValida("El certificado de la CA no es válido") from e
    if not estricto:
        c.verify_flags &= ~ssl.VERIFY_X509_STRICT
    return c


def pem_completo(ca_pem, ca_sistema):
    """PEM para bibliotecas que solo admiten un fichero: la CA propia y, si se pide, las demás."""
    if not ca_sistema:
        return ca_pem
    for ruta in CA_SISTEMA:
        if ruta and Path(ruta).is_file():
            return f"{ca_pem.strip()}\n{Path(ruta).read_text()}"
    return ca_pem
