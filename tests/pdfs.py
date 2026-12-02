"""PDF ficticios de prueba."""

import io
from pathlib import Path

import reportlab
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader, PdfWriter
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

ANCHO, ALTO = A4
# Incluida en reportlab; la de Pillow no tiene acentos.
FUENTE = str(Path(reportlab.__file__).parent / "fonts" / "Vera.ttf")
PARRAFO = [
    "SOLICITUD DE AYUDA PARA ESTUDIOS",
    "Nombre y apellidos: María Ñúñez Ibáñez",
    "Domicilio en la calle Mayor, número 25, de la ciudad de València",
    "Solicita la concesión de la ayuda convocada para el curso presente.",
    "Declara que los datos aportados son ciertos.",
]


def imagen(lineas=PARRAFO, ancho=1654, alto=2339, giro=0, tam=44):
    im = Image.new("L", (ancho, alto), 255)
    d = ImageDraw.Draw(im)
    for i, t in enumerate(lineas):
        d.text((120, 200 + i * 2 * tam), t, fill=0, font=ImageFont.truetype(FUENTE, tam))
    return im.rotate(giro, expand=True, fillcolor=255)


def pdf(*paginas):
    """Cada página es una función que dibuja en el lienzo."""
    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=A4)
    for dibujar in paginas:
        dibujar(c)
        c.showPage()
    c.save()
    return b.getvalue()


def textual(c, lineas=PARRAFO, repetir=4):
    for i, t in enumerate(list(lineas) * repetir):
        c.drawString(60, ALTO - 80 - i * 20, t)


def escaneada(c, giro=0, lineas=PARRAFO):
    c.drawImage(ImageReader(imagen(lineas, giro=giro)), 0, 0, ANCHO, ALTO)


def con_sello(c):
    escaneada(c)
    c.setFont("Helvetica", 7)
    c.drawString(40, 20, "Firmado electrónicamente por: PRUEBA FICTICIA - CSV: ABCD-1234-EFGH-5678")
    c.drawString(40, 10, "Verificación en https://sede.ejemplo.test/verificar 02/12/2026 10:00:00")


def con_capa_ocr(c):
    escaneada(c)
    t = c.beginText(60, ALTO - 80)
    t.setTextRenderMode(3)
    for linea in ["CAPA PREVIA " + p for p in PARRAFO * 4]:
        t.textLine(linea)
    c.drawText(t)


def con_dni_pegado(c):
    textual(c, repetir=2)
    im = imagen(["DOCUMENTO NACIONAL", "Caducidad 01/02/2030"], 1000, 600, tam=60)
    c.drawImage(ImageReader(im), 60, 100, 450, 270)


def formulario(c):
    c.drawString(60, 700, "Datos de la persona solicitante, escriba en mayúsculas")
    c.acroForm.textfield(name="nombre", x=60, y=650, width=300, height=24, value="VALOR RELLENADO")


def formulario_sin_apariencia():
    """Como los que guardan algunos programas: el valor está, pero no dibujado."""
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(formulario))))
    for anotacion in w.pages[0]["/Annots"]:
        anotacion.get_object().pop("/AP", None)
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def vacia(c):
    pass


def protegido(clave="secreta"):
    w = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(textual))))
    w.encrypt(clave, algorithm="RC4-128")
    b = io.BytesIO()
    w.write(b)
    return b.getvalue()


def pagina_gigante():
    b = io.BytesIO()
    c = canvas.Canvas(b, pagesize=(14000, 14000))
    c.drawImage(ImageReader(imagen()), 0, 0, 14000, 14000)
    c.showPage()
    c.save()
    return b.getvalue()
