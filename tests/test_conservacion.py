from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.utils import timezone

from auditoria.models import Evento
from configuracion.models import TipoExpediente
from operacion import conservacion
from operacion.models import ConfigConservacion
from solicitudes.models import Documento, Envio, Fichero, LlamadaLLM, Solicitud

from .test_configuracion_tipos import datos_expediente, filas
from .test_ingesta import NOMBRE, PDF, almacenados, hacer_zip, ingerir, ingestar_zip

pytestmark = pytest.mark.django_db
RUTA = "/solicitudes/2026-001234-000001/"


@pytest.fixture
def solicitud(tipo, crear_usuario):
    envio = ingerir(crear_usuario("ana", "gestor"), {"a.pdf": PDF, "b.txt": b"x"})
    f = envio.ficheros.get(ruta_original="a.pdf")
    Fichero.objects.filter(pk=f.pk).update(estado="procesado")
    d = Documento.objects.create(fichero=f, estado="analizado")
    LlamadaLLM.objects.create(documento=d, operacion="x", modelo="m")
    envio.solicitud.recalcular_estado()
    return Solicitud.objects.get()


def antiguedad(dias):
    Envio.objects.update(recibido=timezone.now() - timedelta(days=dias))


def plazo(dias):
    ConfigConservacion(pk=1, dias=dias).save()


def tipo_con(conservacion_, dias=None):
    TipoExpediente.objects.update(conservacion=conservacion_, conservacion_dias=dias)


@pytest.mark.parametrize(
    ("defecto", "conserva", "propio", "dias", "se_borra"),
    [
        (None, "defecto", None, 9999, False),  # sin plazo no se borra nunca
        (30, "defecto", None, 31, True), (30, "defecto", None, 29, False),
        (30, "dias", 100, 31, False), (30, "dias", 10, 11, True), (None, "dias", 10, 11, True),
        (30, "siempre", None, 9999, False), (30, "siempre", 10, 9999, False),
        (30, "defecto", 10, 20, False),
    ],
)  # fmt: skip
def test_plazo(solicitud, defecto, conserva, propio, dias, se_borra):
    plazo(defecto)
    tipo_con(conserva, propio)
    antiguedad(dias)
    assert conservacion.purgar() == int(se_borra)
    assert Solicitud.objects.exists() is not se_borra


def test_borra_todo_y_deja_rastro(solicitud, datos, django_capture_on_commit_callbacks):
    assert len(almacenados(datos)) == 3
    plazo(30)
    antiguedad(31)
    Evento.objects.all().delete()
    with django_capture_on_commit_callbacks(execute=True):
        conservacion.purgar()
    assert almacenados(datos) == []
    for modelo in (Solicitud, Envio, Fichero, Documento):
        assert not modelo.objects.exists()
    assert LlamadaLLM.objects.get().documento is None  # las estadísticas se conservan
    e = Evento.objects.get()
    assert (e.accion, e.expediente, e.nombre) == (
        "borrar por conservación", "2026-001234-000001", "",
    )  # fmt: skip


def test_cuenta_desde_la_ultima_aportacion(solicitud, crear_usuario):
    plazo(30)
    antiguedad(31)
    ingerir(crear_usuario("eva", "gestor"), {"c.txt": b"c"})
    assert conservacion.purgar() == 0


def test_retenida(solicitud, admin):
    plazo(30)
    antiguedad(31)
    admin.post("/admin/retener/2026-001234-000001/", {"retenida": "1"})
    assert conservacion.purgar() == 0
    assert "retenida: no se borra" in admin.get(RUTA).content.decode()
    admin.post("/admin/retener/2026-001234-000001/", {"retenida": "0"})
    assert conservacion.purgar() == 1


def test_en_proceso_no_se_borra(solicitud):
    plazo(30)
    antiguedad(31)
    Solicitud.objects.update(estado="procesando")
    assert conservacion.purgar() == 0


def test_se_comprueba_de_nuevo_al_borrar(solicitud, crear_usuario):
    """Entre listar y borrar puede llegar documentación o retenerse."""
    plazo(30)
    antiguedad(31)
    pk = [s.pk for s in conservacion.vencidas()]
    antiguedad(0)
    assert pk and not conservacion.borrar(pk[0])
    assert not conservacion.borrar(999999)


def test_un_fallo_no_impide_las_demas(solicitud, crear_usuario, monkeypatch):
    ingestar_zip(hacer_zip(), "2026-001234-000002.zip", crear_usuario("eva", "gestor"))
    Solicitud.objects.update(estado="revisable")
    plazo(30)
    antiguedad(31)
    original = conservacion.borrar

    def falla(pk):
        if pk == solicitud.pk:
            raise RuntimeError
        return original(pk)

    monkeypatch.setattr(conservacion, "borrar", falla)
    assert conservacion.purgar() == 1
    assert Solicitud.objects.get() == solicitud


def test_si_no_se_confirma_no_se_borran_ficheros(solicitud, datos, monkeypatch):
    plazo(30)
    antiguedad(31)

    def fallar(self):
        raise RuntimeError

    monkeypatch.setattr(Solicitud, "delete", fallar)
    assert conservacion.purgar() == 0
    assert len(almacenados(datos)) == 3


def test_fichero_ya_borrado_del_disco(solicitud, datos, django_capture_on_commit_callbacks):
    for p in almacenados(datos)[:1]:
        p.unlink()
    plazo(30)
    antiguedad(31)
    with django_capture_on_commit_callbacks(execute=True):
        assert conservacion.purgar() == 1


def test_auditoria(solicitud):
    Evento.objects.update(fecha=timezone.now() - timedelta(days=50))
    conservacion.purgar()
    assert Evento.objects.exists()
    ConfigConservacion(pk=1, dias_auditoria=40).save()
    conservacion.purgar()
    assert not Evento.objects.exists()


# --- Orden y pantallas


def test_orden_purgar(solicitud):
    plazo(30)
    antiguedad(31)
    salida = StringIO()
    call_command("purgar", "--simular", stdout=salida)
    assert "2026-001234-000001" in salida.getvalue() and Solicitud.objects.exists()
    call_command("purgar", stdout=salida)
    assert "Borradas: 1" in salida.getvalue()


def test_reducir_el_plazo_exige_confirmar(solicitud, admin):
    antiguedad(31)
    r = admin.post("/admin/conservacion/", {"dias": 30}).content.decode()
    assert "se borrarían ya 1 solicitudes" in r and ConfigConservacion.actual().dias is None
    admin.post("/admin/conservacion/", {"dias": 30, "confirmar": "on"})
    assert ConfigConservacion.actual().dias == 30
    # Ya aceptado: cambiar otra cosa no vuelve a preguntar.
    admin.post("/admin/conservacion/", {"dias": 30, "dias_auditoria": 9})
    assert ConfigConservacion.actual().dias_auditoria == 9


def test_ampliar_no_pregunta(solicitud, admin):
    antiguedad(31)
    admin.post("/admin/conservacion/", {"dias": 60})
    assert ConfigConservacion.actual().dias == 60


def test_el_defecto_no_afecta_a_tipos_con_plazo_propio(solicitud, admin):
    antiguedad(31)
    tipo_con("siempre")
    admin.post("/admin/conservacion/", {"dias": 30})
    assert ConfigConservacion.actual().dias == 30


@pytest.mark.parametrize("dias", ["0", "-1", "x", "40000"])
def test_plazo_invalido(admin, dias):
    admin.post("/admin/conservacion/", {"dias": dias, "confirmar": "on"})
    assert not ConfigConservacion.objects.exists()


def test_en_el_tipo_de_expediente(solicitud, admin, tipo):
    antiguedad(31)
    ruta = f"/admin/expedientes/{tipo.pk}/"
    datos = datos_expediente(conservacion="dias") | filas()
    assert "Indica los días" in admin.post(ruta, datos).content.decode()
    datos["conservacion_dias"] = 30
    assert "se borrarían ya 1" in admin.post(ruta, datos).content.decode()
    tipo.refresh_from_db()
    assert tipo.conservacion == "defecto"
    admin.post(ruta, datos | {"confirmar": "on"})
    tipo.refresh_from_db()
    assert (tipo.conservacion, tipo.conservacion_dias) == ("dias", 30)


def test_volver_al_plazo_por_defecto_tambien_pregunta(solicitud, admin, tipo):
    tipo_con("siempre")
    plazo(30)
    antiguedad(31)
    r = admin.post(f"/admin/expedientes/{tipo.pk}/", datos_expediente() | filas())
    assert "se borrarían ya 1" in r.content.decode()


def test_clonar_copia_el_plazo(tipo):
    tipo_con("dias", 7)
    tipo.refresh_from_db()
    copia = tipo.clonar("000009", "x")
    assert (copia.conservacion, copia.conservacion_dias) == ("dias", 7)


def test_se_muestra_la_fecha(solicitud, gestor):
    assert "se conserva hasta" not in gestor.get(RUTA).content.decode()
    plazo(30)
    fecha = timezone.localdate() + timedelta(days=30)
    r = gestor.get(RUTA).content.decode()
    assert f"se conserva hasta el {fecha:%d/%m/%Y}" in r and "Retener" not in r


def test_aviso_de_proximos_vencimientos(solicitud, admin):
    plazo(30)
    antiguedad(10)
    assert "2026-001234-000001" in admin.get("/admin/conservacion/").content.decode()
    antiguedad(0)
    plazo(31)
    assert "2026-001234-000001" not in admin.get("/admin/conservacion/").content.decode()


def test_verificar_ficheros(solicitud, datos):
    salida, errores = StringIO(), StringIO()
    call_command("verificar_ficheros", stdout=salida)
    assert "comprobados: 3. Con problemas: 0" in salida.getvalue()
    uno, dos, _ = almacenados(datos)
    uno.unlink()
    dos.write_bytes(b"otro")
    with pytest.raises(CommandError):
        call_command("verificar_ficheros", stdout=salida, stderr=errores)
    assert errores.getvalue().count("falta o ha cambiado") == 2
    assert NOMBRE not in errores.getvalue()


def test_lo_retenido_ni_se_lista_ni_se_borra(solicitud):
    plazo(30)
    antiguedad(31)
    assert list(conservacion.vencidas()) == [solicitud]
    Solicitud.objects.update(retenida=True)
    assert list(conservacion.vencidas()) == []
    assert not conservacion.borrar(solicitud.pk)  # retenida después de listarla
    assert Solicitud.objects.exists()
