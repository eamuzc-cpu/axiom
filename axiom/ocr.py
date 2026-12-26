"""Leer el texto de una imagen, de la pantalla o de un PDF escaneado con el OCR de Windows (Windows.Media.Ocr): local,
gratis, sin internet y en español (es-ES / es-MX instalados en este PC). Si Windows no tiene OCR, el modelo de visión."""
import asyncio
from pathlib import Path

from axiom import vision

_LADO_MAX = 9000  # el OCR de Windows acepta hasta 10 000 px por lado


async def _windows(imagen) -> str:
    from winrt.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import Buffer

    motor = OcrEngine.try_create_from_user_profile_languages()
    if motor is None:
        raise RuntimeError("Windows no tiene OCR para tu idioma")
    imagen = imagen.convert("RGBA")
    imagen.thumbnail((_LADO_MAX, _LADO_MAX))
    if min(imagen.size) < 40:  # texto chico: se agranda (el OCR de Windows pide letras de ~10 px o más)
        imagen = imagen.resize((imagen.width * 3, imagen.height * 3))
    datos = imagen.tobytes("raw", "BGRA")
    memoria = Buffer(len(datos))
    memoria.length = len(datos)
    memoryview(memoria)[:] = datos
    mapa = SoftwareBitmap.create_copy_from_buffer(memoria, BitmapPixelFormat.BGRA8, imagen.width, imagen.height,
                                                 BitmapAlphaMode.PREMULTIPLIED)
    resultado = await motor.recognize_async(mapa)
    return "\n".join(linea.text for linea in resultado.lines)


def leer_imagen(imagen) -> str:
    """El texto de una imagen PIL. Primero Windows (local); si no hay OCR, el modelo de visión (sale del PC)."""
    try:
        return asyncio.run(_windows(imagen)).strip()
    except Exception:
        return vision.preguntar(imagen, "Transcribe exactamente todo el texto que se ve, en orden de lectura. "
                                        "Responde solo con el texto.").strip()


def leer_pdf_escaneado(ruta: Path, maximo_paginas: int = 30) -> str:
    """Un PDF sin capa de texto (escaneado): OCR de las imágenes de cada página."""
    from pypdf import PdfReader

    paginas = []
    for numero, pagina in enumerate(PdfReader(str(ruta)).pages[:maximo_paginas], 1):
        textos = [leer_imagen(img.image) for img in pagina.images if img.image is not None]
        if any(textos):
            paginas.append(f"--- Página {numero} ---\n" + "\n".join(t for t in textos if t))
    return "\n\n".join(paginas)
