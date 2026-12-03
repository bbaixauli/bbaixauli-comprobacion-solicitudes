import json

import pytest
from django.db import IntegrityError, connection
from procrastinate.contrib.django.models import ProcrastinateJob

from configuracion.models import ConfigLLM, DocumentoEsperado, TipoDocumento, TipoExpediente
from solicitudes import analisis, revision, separacion
from solicitudes.models import (
    CorreccionValor,
    Documento,
    Fichero,
    LlamadaLLM,
    Pagina,
    Solicitud,
    SolicitudQuerySet,
)
from solicitudes.separacion import NoSePuedeSeparar, detectar, rangos
from solicitudes.tasks import analizar_documento, preparar_analisis, procesar_fichero

from . import pdfs
from .test_analisis import CITA_NIF, NADA, clasificacion, evaluar
from .test_ingesta import NOMBRE, hacer_zip, ingestar_zip
from .test_vision import imagenes_de

pytestmark = pytest.mark.django_db
TEXTOS = ["DNI 12.345.678-Z", "reverso del DNI", "PADRON", "PADRON segunda hoja", "SOLICITUD"]


@pytest.fixture
def padron(dni, tipo):
    t = TipoDocumento.objects.create(nombre="Padrón")
    DocumentoEsperado.objects.create(tipo_expediente=tipo, tipo_documento=t, orden=1)
    return t


@pytest.fixture
def fichero(padron, crear_fichero):
    f = crear_fichero(estado="procesado", num_paginas=len(TEXTOS))
    for n, t in enumerate(TEXTOS, 1):
        Pagina.objects.create(fichero=f, numero=n, origen="nativo", texto_nativo=t)
    return f


@pytest.fixture
def documento(fichero):
    return Documento.objects.create(fichero=fichero)


@pytest.fixture
def modelo(servidor, config, dni, padron):
    """Clasifica por el texto; si ve más de un tipo, avisa de que hay varios."""
    r = {"inicios": [1, 3, 5]}

    def contestar(cuerpo):
        texto = cuerpo["messages"][1]["content"]
        if not isinstance(texto, str):
            texto = json.dumps(texto)
        propiedades = cuerpo["response_format"]["json_schema"]["schema"]["properties"]
        if "inicios" in propiedades:
            v = r["inicios"]
            v = v(cuerpo) if callable(v) else v
            return {"inicios": v} if isinstance(v, list) else v
        if "tipo" not in propiedades:
            return {"nif": CITA_NIF if "12.345" in texto else NADA, "caducidad": NADA}
        vistos = [t for t in ("DNI", "PADRON", "SOLICITUD") if t in texto]
        tipo = {"DNI": f"d{dni.pk}", "PADRON": f"d{padron.pk}"}.get(vistos[0], "otro")
        return clasificacion(tipo, varios_documentos=len(vistos) > 1)

    servidor.responder = contestar
    return r


def analizar_pendientes():
    """Como el worker: hasta que no quede nada."""
    while d := Documento.objects.filter(estado="pendiente").first():
        analizar_documento(d.pk)


def documentos(fichero):
    return list(
        fichero.documentos.order_by("pagina_inicio").values_list(
            "pagina_inicio", "pagina_fin", "tipo_nombre"
        )
    )


def operaciones():
    return list(LlamadaLLM.objects.order_by("pk").values_list("operacion", flat=True))


# --- Detección


def test_separa_clasifica_y_extrae_cada_uno(modelo, documento, fichero):
    analizar_documento(documento.pk)
    # Aún no se ha extraído nada del conjunto.
    assert operaciones() == ["clasificar", "separar"]
    assert ProcrastinateJob.objects.filter(queue_name="llm", status="todo").count() == 3
    assert Solicitud.objects.get().estado == "procesando"
    analizar_pendientes()
    assert documentos(fichero) == [(1, 2, "DNI"), (3, 4, "Padrón"), (5, 5, "")]
    assert not Documento.objects.filter(varios_documentos=True).exists()
    primero = Documento.objects.get(pagina_inicio=1)
    assert primero.pk == documento.pk
    assert primero.valores.get(clave="nif").valor == "12345678Z"
    r = revision.revisar(fichero.envio)
    assert r.faltan == [] and len(r.otros) == 1
    assert Solicitud.objects.get().estado == "revisable"
    assert str(primero) == "a.pdf (1-2)"


def test_uno_solo_no_cambia(modelo, documento, fichero):
    Pagina.objects.filter(numero__gt=2).delete()
    Fichero.objects.update(num_paginas=2)
    analizar_documento(documento.pk)
    assert operaciones() == ["clasificar", "extraer"]
    assert documentos(fichero) == [(None, None, "DNI")]


def test_parecen_varios_pero_es_uno(modelo, documento, fichero):
    modelo["inicios"] = [1]
    analizar_documento(documento.pk)
    assert operaciones() == ["clasificar", "separar", "extraer"]
    assert documentos(fichero) == [(None, None, "DNI")]
    assert Documento.objects.get().varios_documentos  # se sigue avisando


def test_una_sola_pagina_no_se_separa(modelo, documento, fichero):
    Pagina.objects.filter(numero=1).update(texto_nativo="DNI y PADRON")
    Pagina.objects.filter(numero__gt=1).delete()
    Fichero.objects.update(num_paginas=1)
    analizar_documento(documento.pk)
    assert "separar" not in operaciones()


@pytest.mark.parametrize("malo", [[1, 99], [0], [-1, 3], "x", {"otra": 1}, {"inicios": ["a"]}])
def test_respuesta_incorrecta_sigue_como_uno(modelo, documento, fichero, malo):
    modelo["inicios"] = malo
    analizar_documento(documento.pk)
    d = Documento.objects.get()
    assert d.estado == "analizado" and d.tipo_nombre == "DNI"
    assert d.aviso.startswith("No se ha podido separar")
    assert d.valores.get(clave="nif").valor == "12345678Z"


def test_el_llm_falla_al_separar(modelo, documento, fichero):
    modelo["inicios"] = (401, "{}")
    analizar_documento(documento.pk)
    assert "Clave incorrecta" in Documento.objects.get().aviso


@pytest.mark.parametrize("inicios", [[3, 5], [5, 3, 3, 1], [1, 3, 5]])
def test_la_primera_pagina_siempre_empieza_uno(modelo, documento, fichero, inicios):
    modelo["inicios"] = inicios
    analizar_documento(documento.pk)
    assert [d[0] for d in documentos(fichero)] == [1, 3, 5]


@pytest.mark.parametrize(
    "decision", ["manual", "tipo", "correccion", "rango", "reemplaza", "reemplazado"]
)
def test_no_se_separa_lo_que_alguien_ha_decidido(
    modelo, documento, fichero, dni, crear_usuario, decision
):
    if decision == "manual":
        Fichero.objects.update(separacion_manual=True)
    elif decision == "tipo":
        Documento.objects.update(tipo_corregido=True, tipo_manual=dni)
    elif decision == "rango":
        Documento.objects.update(pagina_inicio=1, pagina_fin=5)
    elif decision == "correccion":
        CorreccionValor.objects.create(
            documento=documento, tipo_documento=dni, clave="nif", etiqueta="x", tipo="nif",
            usuario=crear_usuario("x"),
        )  # fmt: skip
    else:
        f = Fichero.objects.create(
            envio=fichero.envio, ruta_original="o", archivo="o", sha256="b" * 64
        )
        otro = Documento.objects.create(fichero=f, estado="analizado")
        a, b = (otro, documento) if decision == "reemplaza" else (documento, otro)
        Documento.objects.filter(pk=a.pk).update(reemplazado_por=b)
    analizar_documento(documento.pk)
    assert "separar" not in operaciones()
    assert fichero.documentos.count() == 1


def test_un_analisis_antiguo_no_separa(modelo, documento, fichero, monkeypatch):
    original = analisis.analizar

    def con_interrupcion(*args):
        r = original(*args)
        preparar_analisis(documento)
        return r

    monkeypatch.setattr(analisis, "analizar", con_interrupcion)
    analizar_documento(documento.pk)
    assert documentos(fichero) == [(None, None, "")]
    assert Documento.objects.get().estado == "pendiente"


def test_con_imagenes(modelo, documento, fichero, servidor, datos):
    datos.mkdir(exist_ok=True)
    (datos / "a").write_bytes(pdfs.pdf(*[pdfs.textual] * 5))
    ConfigLLM.objects.update(vision="siempre", max_imagenes=2)
    modelo["inicios"] = lambda c: [n for n, _ in imagenes_de(c) if n in (1, 3, 5)]
    analizar_documento(documento.pk)
    assert [d[0] for d in documentos(fichero)] == [1, 3, 5]
    for _, _, cuerpo in servidor.peticiones:
        assert len(imagenes_de(cuerpo)) <= 2


# --- Ficheros largos


@pytest.mark.parametrize("maximo", [1000, 2000, 100000])
def test_por_bloques_con_contexto(config, servidor, maximo):
    ConfigLLM.objects.update(max_caracteres=maximo)
    config.refresh_from_db()
    paginas = [(n, f"pagina{n} " * 60) for n in range(1, 31)]
    vistas = []

    def responder(cuerpo):
        import re

        sistema, texto = (m["content"] for m in cuerpo["messages"])
        propias = [int(x) for x in re.search(r"valorar: ([\d, ]+)", sistema)[1].split(", ")]
        mostradas = [int(x) for x in re.findall(r"\[Página (\d+)\]", texto)]
        assert len(texto) < maximo * 2 + 2000
        if vistas:
            assert mostradas == [propias[0] - 1, *propias] and "solo contexto" in sistema
        vistas.extend(propias)
        return {"inicios": [n for n in mostradas if n % 7 == 0]}

    servidor.responder = responder
    assert detectar(paginas, config, lambda x: None) == [1, 7, 14, 21, 28]
    assert vistas == list(range(1, 31))


def test_el_contexto_no_crea_documentos(config, servidor):
    """Si el modelo señala la página de contexto, ya valorada, no cuenta."""
    ConfigLLM.objects.update(max_caracteres=1000)
    config.refresh_from_db()
    paginas = [(n, "x" * 600) for n in range(1, 10)]
    import re

    def responder(cuerpo):
        mostradas = re.findall(r"\[Página (\d+)\]", cuerpo["messages"][1]["content"])
        propias = re.search(r"valorar: ([\d, ]+)", cuerpo["messages"][0]["content"])[1]
        contexto = [int(n) for n in mostradas if n not in propias.split(", ")]
        return {"inicios": contexto}

    servidor.responder = responder
    assert detectar(paginas, config, lambda x: None) == [1]


# --- Rangos


@pytest.mark.parametrize(
    ("inicios", "esperado"),
    [([1], [(None, None)]), ([1, 2], [(1, 1), (2, 5)]), ([1, 3, 5], [(1, 2), (3, 4), (5, 5)]),
     ([1, 2, 3, 4, 5], [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5)])],
)  # fmt: skip
def test_rangos(inicios, esperado):
    assert rangos(inicios, 5) == esperado


@pytest.mark.parametrize("inicios", [[], [2], [1, 1], [3, 1], [1, 6], [0, 1], [1, 4, 3]])
def test_rangos_invalidos(inicios):
    with pytest.raises(NoSePuedeSeparar):
        rangos(inicios, 5)


@pytest.mark.parametrize(("inicio", "fin"), [(None, None), (1, 2)])
def test_dos_documentos_no_empiezan_igual(fichero, inicio, fin):
    Documento.objects.create(fichero=fichero, pagina_inicio=inicio, pagina_fin=fin)
    with pytest.raises(IntegrityError):
        Documento.objects.create(
            fichero=fichero, pagina_inicio=inicio, pagina_fin=3 if fin else None
        )


# --- Separar a mano


@pytest.fixture
def separados(fichero, dni):
    return [
        Documento.objects.create(
            fichero=fichero,
            pagina_inicio=a,
            pagina_fin=b,
            estado="analizado",
            tipo=dni,
            tipo_nombre="DNI",
        )  # fmt: skip
        for a, b in ((1, 2), (3, 4), (5, 5))
    ]


def enviar(gestor, fichero, *inicios, **otros):
    datos = {"inicio": list(inicios)} | otros
    return gestor.post(f"/ficheros/{fichero.pk}/separar/", datos, follow=True).content.decode()


def estados(fichero):
    return {
        (d.pagina_inicio, d.pagina_fin): d.estado
        for d in fichero.documentos.order_by("pagina_inicio")
    }


def test_separar_uno_entero(gestor, fichero, documento):
    Documento.objects.update(estado="analizado")
    assert "Documentos en el fichero: 2" in enviar(gestor, fichero, 3)
    assert estados(fichero) == {(1, 2): "pendiente", (3, 5): "pendiente"}
    assert Fichero.objects.get().separacion_manual
    assert ProcrastinateJob.objects.count() == 2


def test_solo_se_analizan_los_que_cambian(gestor, fichero, separados):
    enviar(gestor, fichero, 3, 4, 5)
    assert estados(fichero) == {
        (1, 2): "analizado", (3, 3): "pendiente", (4, 4): "pendiente", (5, 5): "analizado"
    }  # fmt: skip
    assert {d.pk for d in separados} <= set(fichero.documentos.values_list("pk", flat=True))
    assert ProcrastinateJob.objects.count() == 2


def test_mover_un_limite(gestor, fichero, separados):
    enviar(gestor, fichero, 2, 5)
    assert estados(fichero) == {(1, 1): "pendiente", (2, 4): "pendiente", (5, 5): "analizado"}


def test_unir_todo(gestor, fichero, separados):
    enviar(gestor, fichero)
    assert estados(fichero) == {(None, None): "pendiente"}
    assert fichero.documentos.get().pk == separados[0].pk


def test_sin_cambios(gestor, fichero, separados):
    enviar(gestor, fichero, 3, 5)
    assert set(estados(fichero).values()) == {"analizado"}
    assert not ProcrastinateJob.objects.exists()


def corregir(d, dni, crear_usuario):
    CorreccionValor.objects.create(
        documento=d, tipo_documento=dni, clave="nif", etiqueta="x", tipo="nif", valor="v",
        usuario=crear_usuario("x"),
    )  # fmt: skip


def test_conservan_sus_correcciones(gestor, fichero, separados, dni, crear_usuario):
    corregir(separados[1], dni, crear_usuario)
    enviar(gestor, fichero, 3, 4, 5)
    assert CorreccionValor.objects.get().documento.pagina_fin == 3


def test_perder_correcciones_exige_confirmar(gestor, fichero, separados, dni, crear_usuario):
    corregir(separados[1], dni, crear_usuario)
    r = enviar(gestor, fichero, 5)
    assert "Se perderían correcciones" in r and 'name="confirmar"' in r
    assert 'value="3" checked' not in r and 'value="5" checked' in r  # conserva lo marcado
    assert fichero.documentos.count() == 3 and not ProcrastinateJob.objects.exists()
    enviar(gestor, fichero, 5, confirmar="on")
    assert estados(fichero) == {(1, 4): "pendiente", (5, 5): "analizado"}


@pytest.mark.parametrize("inicios", [["6"], ["99999"], ["1", "9"]])
def test_paginas_que_no_existen(gestor, fichero, separados, inicios):
    assert "solo tiene 5 páginas" in enviar(gestor, fichero, *inicios)
    assert len(estados(fichero)) == 3


@pytest.mark.parametrize("raro", ["x", "-2", "", "٣", "9" * 30, "3.5"])
def test_valores_raros_se_ignoran(gestor, fichero, separados, raro):
    enviar(gestor, fichero, 3, 5, raro)
    assert set(estados(fichero).values()) == {"analizado"}


@pytest.mark.parametrize("estado", ["pendiente", "analizando"])
def test_no_durante_el_analisis(gestor, fichero, separados, estado):
    Documento.objects.filter(pk=separados[2].pk).update(estado=estado)
    assert "se está analizando" in enviar(gestor, fichero, 2)
    assert list(estados(fichero)) == [(1, 2), (3, 4), (5, 5)]


def test_volver_a_detectar(modelo, gestor, fichero, separados):
    Fichero.objects.update(separacion_manual=True)
    modelo["inicios"] = [1, 4]
    enviar(gestor, fichero, detectar="")
    assert estados(fichero) == {(None, None): "pendiente"}
    assert not Fichero.objects.get().separacion_manual
    analizar_pendientes()
    assert [d[:2] for d in documentos(fichero)] == [(1, 3), (4, 5)]


def test_volver_a_detectar_uno_entero(modelo, gestor, fichero, documento):
    Documento.objects.update(estado="analizado")
    Fichero.objects.update(separacion_manual=True)
    enviar(gestor, fichero, detectar="")
    analizar_pendientes()
    assert len(documentos(fichero)) == 3


def test_la_decision_de_no_separar_se_respeta(modelo, gestor, fichero, documento):
    Documento.objects.update(estado="analizado")
    enviar(gestor, fichero)
    preparar_analisis(documento)
    analizar_pendientes()
    assert documentos(fichero) == [(None, None, "DNI")]


def test_pantalla(gestor, fichero, separados):
    r = gestor.get(f"/ficheros/{fichero.pk}/separar/").content.decode()
    assert r.count('type="checkbox"') == 5
    assert 'value="3" checked' in r and 'value="2" checked' not in r
    r = gestor.get(f"/documentos/{separados[1].pk}/").content.decode()
    assert "Separar documentos" in r and '<option value="3"' in r and '<option value="2"' not in r


def test_sin_documentos_o_no_visible(gestor, fichero, monkeypatch):
    assert gestor.get(f"/ficheros/{fichero.pk}/separar/").status_code == 404
    Documento.objects.create(fichero=fichero, estado="analizado")
    monkeypatch.setattr(SolicitudQuerySet, "visibles_para", lambda self, u: self.none())
    assert gestor.post(f"/ficheros/{fichero.pk}/separar/", {"inicio": 3}).status_code == 404
    assert fichero.documentos.count() == 1


def test_releer_el_fichero_conserva_la_separacion(tipo, crear_usuario):
    envio = ingestar_zip(
        hacer_zip({"a.pdf": pdfs.pdf(*[pdfs.textual] * 3)}), NOMBRE, crear_usuario("ana")
    )
    from solicitudes.tasks import extraer_envio

    extraer_envio(envio.pk)
    f = envio.ficheros.get()
    procesar_fichero(f.pk)
    Documento.objects.update(estado="analizado")
    separacion.aplicar(f, [1, 3], manual=True)
    Fichero.objects.update(estado="pendiente")
    procesar_fichero(f.pk)
    assert estados(f) == {(1, 2): "pendiente", (3, 3): "pendiente"}


@pytest.mark.django_db(transaction=True)
def test_worker_real(modelo, fichero, documento):
    from procrastinate.contrib.django import app

    analizar_documento.defer(documento_id=documento.pk)
    while ProcrastinateJob.objects.filter(status="todo").exists():
        with app.replace_connector(app.connector.get_worker_connector()) as worker:
            worker.run_worker(
                wait=False, concurrency=3, install_signal_handlers=False, listen_notify=False
            )
    connection.close()
    assert documentos(fichero) == [(1, 2, "DNI"), (3, 4, "Padrón"), (5, 5, "")]
    assert set(estados(fichero).values()) == {"analizado"}


# --- Evaluación


def test_evaluar_la_separacion(modelo, tmp_path):
    def con(texto):
        return lambda c: c.drawString(60, 700, f"{texto} con texto suficiente para no usar OCR")

    contenido = hacer_zip(
        {
            "varios.pdf": pdfs.pdf(con("DNI"), con("reverso"), con("PADRON")),
            "uno.pdf": pdfs.pdf(con("DNI"), con("reverso")),
            "mal.pdf": pdfs.pdf(con("DNI"), con("PADRON"), con("x")),
        }
    ).getvalue()
    (tmp_path / "2026-001234-000001.zip").write_bytes(contenido)
    etiquetas = {
        "varios.pdf": {"inicios": [1, 3]}, "uno.pdf": {"inicios": [1]},
        "mal.pdf": {"inicios": [1, 2]},
    }  # fmt: skip
    (tmp_path / "etiquetas.json").write_text(json.dumps({"2026-001234-000001.zip": etiquetas}))
    modelo["inicios"] = [1, 3]
    r = evaluar(tmp_path)
    assert "Separación: 2 de 3" in r and "Tipos: 0 de 0" in r
    assert TipoExpediente.objects.exists() and not Documento.objects.exists()
