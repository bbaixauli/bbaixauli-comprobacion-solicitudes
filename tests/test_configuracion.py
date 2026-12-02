import os
import subprocess
import sys

import pytest

BUENA = "c29sby1kZXNhcnJvbGxvLXNvbG8tZGVzYXJyb2xsby4="


@pytest.mark.parametrize(
    ("clave", "valido"), [("", False), ("corta", False), ("ñ" * 44, False), (BUENA, True)]
)
def test_clave_maestra_obligatoria_sin_debug(clave, valido):
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-c", "import config.settings"],
        env={**os.environ, "DEBUG": "0", "SECRET_KEY": "x", "CLAVE_MAESTRA": clave},
        capture_output=True,
        text=True,
    )
    assert (r.returncode == 0) is valido
    if not valido:
        assert "CLAVE_MAESTRA ausente" in r.stderr


@pytest.mark.parametrize(
    ("debug", "clave", "valido"),
    [
        ("0", "", False),
        ("0", "una-clave", True),
        ("1", "", True),
    ],
)
def test_secret_key_obligatoria_sin_debug(debug, clave, valido):
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-c", "import config.settings"],
        env={**os.environ, "DEBUG": debug, "SECRET_KEY": clave, "CLAVE_MAESTRA": BUENA},
        capture_output=True,
        text=True,
    )
    assert (r.returncode == 0) is valido
    if not valido:
        assert "SECRET_KEY es obligatoria" in r.stderr
