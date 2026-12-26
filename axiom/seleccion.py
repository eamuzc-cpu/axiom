"""El texto que tienes seleccionado en cualquier programa (para el atajo de leer en voz alta).

Se copia con un Ctrl+C simulado y después el portapapeles vuelve a quedar como estaba."""
import ctypes
import threading
import time

import win32clipboard
import win32con

_MODIFICADORES = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # shift, ctrl, alt, win
_VK_CONTROL, _VK_C, _KEYUP = 0x11, 0x43, 0x0002


def _abrir() -> bool:
    for _ in range(20):  # otra app puede tenerlo abierto un instante
        try:
            win32clipboard.OpenClipboard()
            return True
        except Exception:
            time.sleep(0.025)
    return False


def guardar_portapapeles() -> list[tuple[int, object]] | None:
    """Todo lo que se puede volver a poner tal cual (texto, HTML, imágenes); None si no se pudo abrir.
    shortcut: archivos copiados en el Explorador (CF_HDROP) no vuelven; armar DROPFILES si alguien lo extraña."""
    guardado = []
    if not _abrir():
        return None
    try:
        formato = win32clipboard.EnumClipboardFormats(0)
        while formato:
            try:
                dato = win32clipboard.GetClipboardData(formato)
                if isinstance(dato, (bytes, str)):
                    guardado.append((formato, dato))
            except Exception:  # formatos de Windows que no se leen como datos (mapas de bits, metarchivos)
                pass
            formato = win32clipboard.EnumClipboardFormats(formato)
    finally:
        win32clipboard.CloseClipboard()
    return guardado


def poner_portapapeles(guardado: list[tuple[int, object]]) -> None:
    if not _abrir():
        return
    try:
        win32clipboard.EmptyClipboard()
        for formato, dato in guardado:
            try:
                win32clipboard.SetClipboardData(formato, dato)
            except Exception:
                pass
    finally:
        win32clipboard.CloseClipboard()


def leer_texto_abierto() -> str:
    """El texto del portapapeles, con el portapapeles ya abierto."""
    if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
        return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
    return ""


abrir_portapapeles = _abrir


def texto_del_portapapeles() -> str:
    if not _abrir():
        return ""
    try:
        return leer_texto_abierto()
    finally:
        win32clipboard.CloseClipboard()


def _sueltas(espera: float = 1.5) -> None:
    """Espera que sueltes las teclas del atajo: si no, el Ctrl+C simulado sale como Ctrl+Alt+C."""
    fin = time.monotonic() + espera
    while time.monotonic() < fin and any(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000 for vk in _MODIFICADORES):
        time.sleep(0.02)


ocupado = threading.Event()  # mientras se copia y se devuelve: el historial del portapapeles no lo cuenta
secuencia_propia = -1  # número de secuencia del portapapeles ya devuelto


def texto_seleccionado(espera_copia: float = 0.6) -> str:
    """Lo seleccionado en la ventana de adelante, o "" si no había nada (o esa app no deja copiar)."""
    global secuencia_propia
    _sueltas()
    user32 = ctypes.windll.user32
    ocupado.set()
    try:
        antes = guardar_portapapeles()
        secuencia = user32.GetClipboardSequenceNumber()
        for vk, banderas in ((_VK_CONTROL, 0), (_VK_C, 0), (_VK_C, _KEYUP), (_VK_CONTROL, _KEYUP)):
            user32.keybd_event(vk, 0, banderas, 0)
        fin = time.monotonic() + espera_copia
        while user32.GetClipboardSequenceNumber() == secuencia and time.monotonic() < fin:
            time.sleep(0.02)
        if user32.GetClipboardSequenceNumber() == secuencia:
            return ""  # nada seleccionado: el portapapeles ni se tocó
        time.sleep(0.05)  # algunas apps (Chrome) ponen el texto en dos pasos
        texto = texto_del_portapapeles()
        if antes is not None:  # si no se pudo guardar, mejor dejar la copia que vaciarlo
            poner_portapapeles(antes)
        secuencia_propia = user32.GetClipboardSequenceNumber()
        return texto.strip()
    finally:
        ocupado.clear()
