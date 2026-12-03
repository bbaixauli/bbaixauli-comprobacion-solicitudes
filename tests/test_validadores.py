import pytest

from solicitudes import validadores as v


@pytest.mark.parametrize(
    ("f", "entrada", "salida"),
    [
        (v.nif, "12345678Z", "12345678Z"), (v.nif, "12.345.678-z", "12345678Z"),
        (v.nif, "X1234567L", "X1234567L"), (v.nif, "Y1234567X", "Y1234567X"),
        (v.nif, "ES12345678Z", "12345678Z"), (v.nif, "A58818501", "A58818501"),
        (v.nif, "Q2826000H", "Q2826000H"), (v.nif, "P4625200C", "P4625200C"),
        (v.iban, "ES91 2100 0418 4502 0005 1332", "ES9121000418450200051332"),
        (v.iban, "IBAN: es9121000418450200051332", "ES9121000418450200051332"),
        (v.iban, "DE89370400440532013000", "DE89370400440532013000"),
        (v.fecha, "02/12/2026", "2026-12-02"), (v.fecha, "2-1-2026", "2026-01-02"),
        (v.fecha, "02 12 2026", "2026-12-02"), (v.fecha, "2026-12-02", "2026-12-02"),
        (v.fecha, "2 de diciembre de 2026", "2026-12-02"),
        (v.fecha, "València, 2 de març de 2026", "2026-03-02"),
        (v.fecha, "1 d'agost de 2026", "2026-08-01"), (v.fecha, "3 d’abril del 2026", "2026-04-03"),
        (v.fecha, "29/02/2028", "2028-02-29"),
        (v.importe, "1.234,56 €", "1234.56"), (v.importe, "1,234.56", "1234.56"),
        (v.importe, "1.234", "1234.00"), (v.importe, "12,5 euros", "12.50"),
        (v.importe, "-3.50 EUR", "-3.50"), (v.importe, "1.234.567,8", "1234567.80"),
        (v.importe, "1 234,56", "1234.56"), (v.numero, "007", "7"), (v.numero, "3,5", "3.5"),
        (v.si_no, "SÍ", "Sí"), (v.si_no, "x", "Sí"), (v.si_no, "No", "No"),
        (v.texto, " a\n  b ", "a b"),
    ],
)  # fmt: skip
def test_valido(f, entrada, salida):
    assert f(entrada) == salida


@pytest.mark.parametrize(
    ("f", "entrada"),
    [
        (v.nif, "12345678A"), (v.nif, "1234567Z"), (v.nif, ""), (v.nif, "X1234567A"),
        (v.nif, "A58818502"), (v.nif, "A5881850A"), (v.nif, "Q28260008"), (v.nif, "1234567８Z"),
        (v.iban, "ES9121000418450200051333"), (v.iban, "ES91"), (v.iban, "12"),
        (v.iban, "ES912100041845020005133"), (v.iban, "ES91210004184502000513A2"),
        (v.fecha, "31/02/2026"), (v.fecha, "02/12/26"), (v.fecha, "29/02/2027"),
        (v.fecha, "2 de marte de 2026"), (v.fecha, "ayer"), (v.fecha, ""), (v.fecha, "0/0/2026"),
        (v.importe, "mil euros"), (v.importe, ""), (v.importe, "1,2,3,4.5.6"), (v.importe, "--3"),
        (v.importe, "9" * 40), (v.numero, "1e5"), (v.numero, "٣"), (v.si_no, "quizá"),
    ],
)  # fmt: skip
def test_invalido(f, entrada):
    with pytest.raises(v.ValorInvalido):
        f(entrada)


def test_compactar():
    assert v.compactar("Muñoz  Íñigo-1.234,50 €") == "munozinigo123450"
