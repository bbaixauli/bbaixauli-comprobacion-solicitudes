import os
import subprocess
import sys

import pytest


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
        env={**os.environ, "DEBUG": debug, "SECRET_KEY": clave},
        capture_output=True,
        text=True,
    )
    assert (r.returncode == 0) is valido
    if not valido:
        assert "SECRET_KEY es obligatoria" in r.stderr
