import pytest

from solicitudes.contraste import sin_respaldo

FUENTE = """Expediente: 2026-001234-000001
NIF: 12345678Z. NIE: X1234567L. CIF: A58818501
IBAN: ES9121000418450200051332
Caducidad: 2030-02-01. Presupuesto: 45000.00. Cuota: 1234.5"""


@pytest.mark.parametrize(
    "texto",
    [
        "12.345.678-Z, 12345678 Z, 12345678z y 12345678-Z", "X-1234567-L", "A-58818501",
        "ES91 2100 0418 4502 0005 1332", "01/02/2030, 1-2-2030, 1 de febrero de 2030",
        "1 de febrer del 2030 y 1 FEBRERO 2030", "45.000 €, 45.000,00 euros, 45000€, 45.000,0 EUR",
        "€ 1.234,50 y 1.234,5", "expediente 2026-001234-000001",
        "Ley 39/2015, artículo 23.1, año 2026, 3 documentos, 10 días, página 2 de 5, 50 %",
        "Teléfono 961234567", "",
    ],
)  # fmt: skip
def test_respaldado(texto):
    assert sin_respaldo(texto, FUENTE) == []


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("NIF 12345678A", ["NIF 12345678A"]), ("12345678a", ["NIF 12345678a"]),
        ("con 12.345.679-S.", ["NIF 12.345.679-S"]),
        ("B12345674", ["NIF B12345674"]), ("Y1234567X", ["NIF Y1234567X"]),
        ("ES91 2100 0418 4502 0005 1333", ["IBAN ES91 2100 0418 4502 0005 1333"]),
        ("02/02/2030", ["fecha 02/02/2030"]), ("1 de marzo de 2030", ["fecha 1 de marzo de 2030"]),
        ("1 de març de 2030", ["fecha 1 de marc de 2030"]), ("31/02/2030", ["fecha 31/02/2030"]),
        ("45.001 €", ["importe 45.001 €"]), ("4.500 euros", ["importe 4.500 euros"]),
        ("€ 12", ["importe € 12"]), ("total 1.234,51", ["importe 1.234,51"]),
        ("45000,01", ["importe 45000,01"]),
        ("2026-001234-000002", ["expediente 2026-001234-000002"]),
        ("12345678A y otra vez 12345678A", ["NIF 12345678A"]),
    ],
)  # fmt: skip
def test_sin_respaldo(texto, esperado):
    assert sin_respaldo(texto, FUENTE) == esperado


@pytest.mark.parametrize("texto", ["1" * 20000, "1.1" * 10000, "ES91 " * 5000, "1 de " * 5000,
                                   "12.345." * 5000, "A 1234567 " * 3000])  # fmt: skip
def test_textos_hostiles_no_bloquean(texto):
    import time

    inicio = time.monotonic()
    sin_respaldo(texto, texto)
    assert time.monotonic() - inicio < 3
