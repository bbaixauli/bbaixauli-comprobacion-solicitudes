"""Lee una imagen no confiable. Solo se usa dentro del subproceso de extracción."""

import warnings

from PIL import Image, ImageOps

MAX_PIXELES_ORIGEN = 100_000_000
MAX_PIXELES_OCR = 25_000_000
MAX_LADO_VISOR = 1600
# Solo se amplían las imágenes muy pequeñas: con letra ya legible, ampliar empeora el OCR.
LADO_PEQUENO = 700
AMPLIACION = 3


class ErrorImagen(Exception):
    pass


def abrir(ruta, formato):
    # Se fija el formato: Pillow no debe probar otros decodificadores.
    Image.MAX_IMAGE_PIXELS = MAX_PIXELES_ORIGEN
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    if formato == "heif":
        from pillow_heif import register_heif_opener

        register_heif_opener(thumbnails=False)
    try:
        return Image.open(ruta, formats=[formato.upper()])
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
        raise ErrorImagen("La imagen es demasiado grande") from e
    except Exception as e:  # los decodificadores lanzan errores muy variados
        raise ErrorImagen("La imagen está dañada o no se puede leer") from e


def numero_paginas(ruta, formato):
    with abrir(ruta, formato) as im:
        # En una animación solo interesa el primer fotograma.
        return getattr(im, "n_frames", 1) if formato == "tiff" else 1


def cargar(ruta, formato, numero):
    """Imagen RGB, derecha según EXIF y sin metadatos."""
    with abrir(ruta, formato) as im:
        try:
            if formato == "tiff" and numero > 1:
                im.seek(numero - 1)
            im.load()
            im = ImageOps.exif_transpose(im)
            if im.mode.startswith(("I", "F")):  # 16 bits o más: se ajusta al rango visible
                minimo, maximo = im.getextrema()
                escala = 255 / ((maximo - minimo) or 1)
                im = im.point(lambda v: v * escala - minimo * escala).convert("L")
            transparente = im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info
            im = im.convert("RGBA" if transparente else "RGB")
            # Imagen nueva: no arrastra EXIF, XMP ni perfiles.
            limpia = Image.new("RGB", im.size, "white")
            limpia.paste(im, mask=im if transparente else None)
            return limpia
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as e:
            raise ErrorImagen("La imagen es demasiado grande") from e
        except MemoryError:
            raise ErrorImagen("La imagen es demasiado grande") from None
        except Exception as e:
            raise ErrorImagen("La imagen está dañada o no se puede leer") from e


def para_ocr(ruta, formato, numero, destino):
    im = cargar(ruta, formato, numero).convert("L")
    escala = min(
        AMPLIACION if max(im.size) < LADO_PEQUENO else 1,
        (MAX_PIXELES_OCR / (im.width * im.height)) ** 0.5,
    )
    if escala != 1:
        im = im.resize((max(1, round(im.width * escala)), max(1, round(im.height * escala))))
    im.save(destino)


def para_visor(ruta, formato, numero, destino):
    im = cargar(ruta, formato, numero)
    im.thumbnail((MAX_LADO_VISOR, MAX_LADO_VISOR))
    im.save(destino)


def para_llm(ruta, formato, numero, destino, lado):
    im = cargar(ruta, formato, numero)
    im.thumbnail((lado, lado))
    im.save(destino, "JPEG", quality=85)


def girar(origen, grados, destino):
    with Image.open(origen, formats=["PNG"]) as im:
        im.rotate(grados, expand=True).save(destino)
