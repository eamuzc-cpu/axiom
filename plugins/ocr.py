"""Leer texto de la pantalla, de una imagen o de un PDF escaneado (OCR de Windows: local y en español)."""
from pathlib import Path
from typing import Annotated

from axiom import ocr
from axiom.herramientas import herramienta
from axiom.secretos import ruta_sensible

_IMAGENES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff"}


@herramienta(riesgo=lambda a, _c: "bloquear" if ruta_sensible(a.get("ruta_o_region", "")) else "vigilar")
def ocr_pantalla_o_pdf(ruta_o_region: Annotated[str, "Ruta de una imagen o de un PDF escaneado; vacío = la pantalla "
                                                     "(el monitor donde está el cursor)"] = "",
                       copiar: Annotated[bool, "true = dejar el texto en el portapapeles"] = False) -> str:
    """Extrae el texto de la pantalla, de una imagen o de un PDF escaneado (que leer_pdf no puede leer) con el OCR de
    Windows, sin internet. Sirve para copiar texto de un video, una foto, un pantallazo o un documento escaneado."""
    from PIL import Image, ImageGrab

    if not ruta_o_region.strip():
        import win32api
        import win32con

        monitor = win32api.MonitorFromPoint(win32api.GetCursorPos(), win32con.MONITOR_DEFAULTTONEAREST)
        texto = ocr.leer_imagen(ImageGrab.grab(bbox=tuple(win32api.GetMonitorInfo(monitor)["Monitor"]), all_screens=True))
        origen = "la pantalla"
    else:
        ruta = Path(ruta_o_region).expanduser()
        if not ruta.exists():
            return f"No existe {ruta}."
        if ruta.suffix.lower() == ".pdf":
            texto, origen = ocr.leer_pdf_escaneado(ruta), ruta.name
        elif ruta.suffix.lower() in _IMAGENES:
            with Image.open(ruta) as imagen:
                texto, origen = ocr.leer_imagen(imagen), ruta.name
        else:
            return "Solo leo imágenes (png, jpg…), PDF o la pantalla."
    if not texto:
        return f"No encontré texto en {origen}."
    if copiar:
        import win32clipboard

        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardText(texto, win32clipboard.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()
    return (f"Texto de {origen}" + (" (ya está en el portapapeles)" if copiar else "") + f":\n{texto}")
