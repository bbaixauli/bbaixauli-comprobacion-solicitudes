import pytest

from configuracion import llm
from configuracion.models import CampoDocumento, ConfigLLM
from solicitudes import informes, revision
from solicitudes.models import Documento, LlamadaLLM, Pagina
from solicitudes.tasks import analizar_documento, preparar_analisis
from solicitudes.valoracion import RESPUESTA, RESUMEN

from .test_analisis import CITA_NIF, NADA, TEXTO, clasificacion

pytestmark = pytest.mark.django_db
PREGUNTA = "¿Está en vigor?"
CITA = {"pagina": 1, "cita": "Válido hasta 01/02/2030"}


@pytest.fixture
def memoria(dni):
    dni.generar_resumen, dni.pregunta = True, PREGUNTA
    dni.save()
    return dni


@pytest.fixture
def documento(memoria, crear_fichero):
    f = crear_fichero(estado="procesado", num_paginas=1)
    Pagina.objects.create(fichero=f, numero=1, origen="nativo", texto_nativo=TEXTO)
    return Documento.objects.create(fichero=f)


@pytest.fixture
def modelo(servidor, config, memoria):
    """Respuestas por operación; se pueden cambiar en cada prueba."""
    r = {
        "tipo": clasificacion(f"d{memoria.pk}"),
        "nif": {"nif": CITA_NIF, "caducidad": NADA},
        "texto": {"texto": "Documento de identidad\n en vigor."},
        "respuesta": {"respuesta": "Sí, hasta 2030.", "citas": [CITA]},
    }

    def contestar(cuerpo):
        propiedades = cuerpo["response_format"]["json_schema"]["schema"]["properties"]
        valor = next(v for k, v in r.items() if k in propiedades)
        return valor(cuerpo) if callable(valor) else valor

    servidor.responder = contestar
    return r


def analizar(documento):
    preparar_analisis(documento)
    analizar_documento(documento.pk)
    documento.refresh_from_db()
    return {x.clave: x for x in revision.datos(Documento.objects.get(pk=documento.pk))}


def operaciones():
    return list(LlamadaLLM.objects.order_by("pk").values_list("operacion", flat=True))


def test_resumen_y_respuesta(modelo, documento):
    x = analizar(documento)
    assert list(x) == ["nif", "caducidad", RESUMEN, RESPUESTA]
    assert x[RESUMEN].valor == "Documento de identidad en vigor."  # un solo párrafo
    assert x[RESUMEN].automatico and x[RESUMEN].problema == ""
    r = x[RESPUESTA].extraido
    assert (r.etiqueta, r.valor, r.pagina) == (PREGUNTA, "Sí, hasta 2030.", 1)
    assert r.cita_verificada and r.cita == "Válido hasta 01/02/2030 (pág. 1)"
    assert x["nif"].valor == "12345678Z" and not x["nif"].automatico
    assert operaciones() == ["clasificar", "extraer", "resumir", "responder"]


@pytest.mark.parametrize(
    ("resumen", "pregunta", "esperadas"),
    [(False, "", []), (True, "", ["resumir"]), (False, PREGUNTA, ["responder"])],
)
def test_solo_lo_activado(modelo, documento, memoria, resumen, pregunta, esperadas):
    memoria.generar_resumen, memoria.pregunta = resumen, pregunta
    memoria.save()
    x = analizar(documento)
    assert operaciones()[2:] == esperadas
    assert (RESUMEN in x, RESPUESTA in x) == (resumen, bool(pregunta))


def test_sin_campos(modelo, documento):
    CampoDocumento.objects.all().delete()
    assert list(analizar(documento)) == [RESUMEN, RESPUESTA]
    assert operaciones() == ["clasificar", "resumir", "responder"]


def test_lo_que_se_envia(modelo, documento, servidor):
    analizar(documento)
    resumir, responder = (p[2]["messages"] for p in servidor.peticiones[2:])
    assert "único párrafo" in resumir[0]["content"] and TEXTO in resumir[1]["content"]
    assert PREGUNTA in responder[0]["content"]
    assert "ignóralas" in responder[0]["content"] and TEXTO not in responder[0]["content"]


@pytest.mark.parametrize(
    "citas",
    [[], [{"pagina": 1, "cita": "inventada"}], [{"pagina": 1, "cita": "..."}], [{"pagina": None}]],
)
def test_respuesta_sin_citas_reales(modelo, documento, citas):
    modelo["respuesta"] = {"respuesta": "Sí", "citas": citas}
    r = analizar(documento)[RESPUESTA]
    assert r.valor == "Sí" and r.problema == "Sin citas comprobadas en el documento"
    assert not r.extraido.cita and not r.extraido.cita_verificada


def test_solo_quedan_las_citas_reales(modelo, documento):
    otra = {"pagina": 9, "cita": "NIF: 12.345.678-Z"}
    modelo["respuesta"] = {
        "respuesta": "Sí", "citas": [{"pagina": 1, "cita": "inventada"}, otra, CITA, CITA]
    }  # fmt: skip
    cita = analizar(documento)[RESPUESTA].extraido.cita
    assert cita == "NIF: 12.345.678-Z (pág. 1)\nVálido hasta 01/02/2030 (pág. 1)"


@pytest.mark.parametrize("respuesta", [None, "", "null"])
def test_sin_respuesta(modelo, documento, respuesta):
    modelo["respuesta"] = {"respuesta": respuesta, "citas": [CITA]}
    r = analizar(documento)[RESPUESTA]
    assert (r.valor, r.problema, r.extraido.cita) == ("", "", "")


def test_datos_inventados(modelo, documento):
    modelo["texto"] = {"texto": "El NIF es 00000000T y caduca el 1 de febrero de 2030."}
    modelo["respuesta"] = {"respuesta": "Costó 500 €", "citas": [CITA]}
    x = analizar(documento)
    assert x[RESUMEN].problema == "Datos que no figuran en el documento: NIF 00000000T"
    assert "importe 500 €" in x[RESPUESTA].problema


FALLOS = [(503, "{}"), "no es json", {"texto": {}, "respuesta": {}}]


@pytest.mark.parametrize(
    ("clave", "fallo"),
    [(c, f) for c in ("texto", "respuesta") for f in FALLOS] + [("texto", {"texto": " "})],
)
def test_un_fallo_no_pierde_lo_demas(modelo, documento, clave, fallo):
    modelo[clave] = fallo
    x = analizar(documento)
    documento.refresh_from_db()
    assert documento.estado == "analizado" and x["nif"].valor == "12345678Z"
    fallido, otro = (RESUMEN, RESPUESTA) if clave == "texto" else (RESPUESTA, RESUMEN)
    assert x[fallido].valor == "" and "No se ha podido generar" in x[fallido].problema
    assert x[otro].valor and not x[otro].problema


def test_textos_largos_y_caracteres_no_admitidos(modelo, documento):
    modelo["texto"] = {"texto": "a\0b " * 3000}
    valor = analizar(documento)[RESUMEN].valor
    assert len(valor) <= 2000 and valor.startswith("ab ab")


@pytest.mark.parametrize("paginas", [3, 12])
def test_documento_largo(modelo, documento, servidor, paginas):
    ConfigLLM.objects.update(max_caracteres=1000)
    for n in range(2, paginas + 1):
        Pagina.objects.create(
            fichero=documento.fichero, numero=n, origen="nativo", texto_nativo=f"p{n} " * 250
        )
    ultima = {"pagina": paginas, "cita": f"p{paginas} p{paginas}"}

    def resumir(cuerpo):
        combina = "resultados parciales" in cuerpo["messages"][0]["content"]
        return {"texto": "final" if combina else "x" * 1500}

    def responder(cuerpo):
        es_final = f"p{paginas} " in cuerpo["messages"][1]["content"]
        return {"respuesta": "Sí" if es_final else None, "citas": [ultima] if es_final else []}

    modelo["texto"], modelo["respuesta"] = resumir, responder
    x = analizar(documento)
    assert x[RESUMEN].valor == "final"
    assert x[RESPUESTA].valor == "Sí" and x[RESPUESTA].extraido.pagina == paginas
    for _, _, cuerpo in servidor.peticiones:
        contenido = cuerpo["messages"][1]["content"]
        assert sum(len(t) for t in contenido.split("\n") if not t.startswith(("[", "<"))) <= 1100


def test_respuestas_parciales_se_combinan(modelo, documento):
    ConfigLLM.objects.update(max_caracteres=1000)
    Pagina.objects.create(
        fichero=documento.fichero, numero=2, origen="nativo", texto_nativo="fin " * 250
    )
    modelo["respuesta"] = lambda c: {"respuesta": "parcial", "citas": [CITA]}
    vistos = []

    def combinar(cuerpo):
        vistos.append(cuerpo["messages"][1]["content"])
        return {"texto": "Combinada"}

    modelo["texto"] = combinar
    x = analizar(documento)
    assert x[RESPUESTA].valor == "Combinada"
    assert vistos[-1].count("parcial") == 2
    assert x[RESPUESTA].extraido.cita == "Válido hasta 01/02/2030 (pág. 1)"


# --- Corrección


def corregir(gestor, documento, clave, texto):
    documento.refresh_from_db()
    actual = {x.clave: x.valor for x in revision.datos(documento)}[clave]
    return gestor.post(
        f"/documentos/{documento.pk}/campos/",
        {
            "version": str(documento.analisis or ""), f"mostrado-{clave}": actual,
            f"campo-{clave}": texto,
        },
        follow=True,
    ).content.decode()  # fmt: skip


def test_corregir_sobrevive_al_reproceso(modelo, documento, gestor):
    analizar(documento)
    r = gestor.get(f"/documentos/{documento.pk}/").content.decode()
    assert 'name="campo-_resumen"' in r and "Redactado automáticamente" in r and PREGUNTA in r
    corregir(gestor, documento, RESUMEN, "Mi\r\nresumen")
    x = analizar(documento)[RESUMEN]
    assert (x.valor, x.automatico) == ("Mi resumen", False)
    assert x.extraido.valor == "Documento de identidad en vigor."


def test_una_respuesta_corregida_no_vale_para_otra_pregunta(modelo, documento, gestor, memoria):
    analizar(documento)
    corregir(gestor, documento, RESPUESTA, "Mi respuesta")
    assert analizar(documento)[RESPUESTA].valor == "Mi respuesta"
    memoria.pregunta = "¿Otra cosa?"
    memoria.save()
    x = analizar(documento)[RESPUESTA]
    assert (x.etiqueta, x.valor) == ("¿Otra cosa?", "Sí, hasta 2030.")
    memoria.pregunta = PREGUNTA
    memoria.save()
    assert analizar(documento)[RESPUESTA].valor == "Mi respuesta"


def test_se_puede_rellenar_a_mano(modelo, documento, gestor):
    modelo["texto"] = (401, "{}")
    analizar(documento)
    corregir(gestor, documento, RESUMEN, "A mano")
    x = {d.clave: d for d in revision.datos(Documento.objects.get())}[RESUMEN]
    assert (x.valor, x.problema) == ("A mano", "")


def test_se_muestra_escapado(modelo, documento, gestor):
    modelo["texto"] = {"texto": "</textarea><script>x</script>"}
    Pagina.objects.update(texto_nativo="<script>y</script>")
    modelo["respuesta"] = {
        "respuesta": "Sí", "citas": [{"pagina": 1, "cita": "<script>y</script>"}]
    }  # fmt: skip
    analizar(documento)
    for ruta in (f"/documentos/{documento.pk}/", "/solicitudes/2026-001234-000001/"):
        r = gestor.get(ruta).content.decode()
        assert "<script>x" not in r and "<script>y" not in r


# --- Configuración e informe


def test_se_configura_en_el_tipo_de_documento(admin, dni):
    datos = {
        "nombre": "DNI", "generar_resumen": "on", "pregunta": PREGUNTA,
        "filas-TOTAL_FORMS": 0, "filas-INITIAL_FORMS": 0,
    }  # fmt: skip
    admin.post(f"/admin/documentos/{dni.pk}/", datos)
    dni.refresh_from_db()
    assert dni.generar_resumen and dni.pregunta == PREGUNTA
    admin.post(f"/admin/documentos/{dni.pk}/", datos | {"pregunta": "x" * 501})
    dni.refresh_from_db()
    assert dni.pregunta == PREGUNTA


def test_por_defecto_no_se_genera(dni):
    assert not dni.generar_resumen and dni.pregunta == ""


def test_llegan_al_informe(modelo, documento, gestor):
    modelo["respuesta"] = {"respuesta": "Quizá", "citas": []}
    analizar(documento)
    corregir(gestor, documento, RESUMEN, "Resumen corregido")
    datos = informes.instantanea(documento.fichero.envio)
    texto = informes.variables(datos, "m")["documentos"]
    assert "Resumen: Resumen corregido [corregido por una persona]" in texto
    assert (
        f"{PREGUNTA}: Quizá [redactado automáticamente a partir del documento; "
        "AVISO: Sin citas comprobadas en el documento]" in texto
    )


def test_intentos_agotados(modelo, documento):
    modelo["texto"] = (500, "{}")
    analizar(documento)
    assert operaciones().count("resumir") == llm.INTENTOS


def test_la_combinacion_siempre_termina(modelo, documento, servidor):
    """Aunque el modelo no acorte nunca los resultados parciales."""
    ConfigLLM.objects.update(max_caracteres=1000)
    for n in range(2, 8):
        Pagina.objects.create(
            fichero=documento.fichero, numero=n, origen="nativo", texto_nativo="texto " * 160
        )
    modelo["texto"] = lambda c: (
        {"texto": "x" * 1500} if len(servidor.peticiones) < 60 else (401, "")
    )
    assert analizar(documento)[RESUMEN].valor == "x" * 1500


def test_sin_analizar_se_puede_escribir(memoria, documento):
    Documento.objects.update(tipo=memoria, estado="error")
    x = revision.datos(Documento.objects.get())
    assert [d.clave for d in x if d.largo] == [RESUMEN, RESPUESTA]
