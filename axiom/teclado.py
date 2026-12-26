"""Teclado y ratón sintéticos (SendInput) para escribir donde está el cursor, apretar atajos y hacer clics.
Lo usan el dictado al cursor, plugins/pantalla.py y las pestañas del navegador."""
import ctypes
import ctypes.wintypes as wt
import re

_INPUT_MOUSE, _INPUT_TECLADO = 0, 1
_KEYUP, _UNICODE = 0x0002, 0x0004
MOUSE = {"izquierdo": (0x0002, 0x0004), "derecho": (0x0008, 0x0010), "medio": (0x0020, 0x0040)}
RUEDA = 0x0800


class _MI(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _KI(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("mi", _MI), ("ki", _KI)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def enviar(*entradas: INPUT) -> None:
    arreglo = (INPUT * len(entradas))(*entradas)
    enviadas = ctypes.windll.user32.SendInput(len(entradas), arreglo, ctypes.sizeof(INPUT))
    if enviadas != len(entradas):
        raise RuntimeError("Windows bloqueó la entrada sintética (¿hay una ventana de administrador al frente?)")


def tecla(vk: int = 0, arriba: bool = False, unicode: int = 0) -> INPUT:
    banderas = (_KEYUP if arriba else 0) | (_UNICODE if unicode else 0)
    return INPUT(_INPUT_TECLADO, _U(ki=_KI(vk, unicode, banderas, 0, 0)))


def raton(banderas: int, datos: int = 0) -> INPUT:
    return INPUT(_INPUT_MOUSE, _U(mi=_MI(0, 0, ctypes.c_uint32(datos).value, banderas, 0, 0)))


_VK = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "mayus": 0x10, "mayús": 0x10, "alt": 0x12, "win": 0x5B,
       "enter": 0x0D, "intro": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "retroceso": 0x08,
       "delete": 0x2E, "supr": 0x2E, "suprimir": 0x2E, "space": 0x20, "espacio": 0x20, "up": 0x26, "arriba": 0x26,
       "down": 0x28, "abajo": 0x28, "left": 0x25, "izquierda": 0x25, "right": 0x27, "derecha": 0x27,
       "home": 0x24, "inicio": 0x24, "end": 0x23, "fin": 0x23, "pageup": 0x21, "repag": 0x21, "pagedown": 0x22, "avpag": 0x22}


def codigos_teclas(combinacion: str) -> list[int]:
    """'ctrl+shift+s' -> [VK_CONTROL, VK_SHIFT, 'S']. Lanza ValueError si una tecla no existe."""
    codigos = []
    for parte in re.split(r"\s*\+\s*", combinacion.strip().lower()):
        if parte in _VK:
            codigos.append(_VK[parte])
        elif re.fullmatch(r"f([1-9]|1[0-2])", parte):
            codigos.append(0x6F + int(parte[1:]))
        elif len(parte) == 1 and parte.isalnum() and parte.isascii():
            codigos.append(ord(parte.upper()))
        else:
            raise ValueError(f"No conozco la tecla '{parte}'. Usa nombres como ctrl, alt, shift, win, enter, tab, esc, f5, a-z, 0-9.")
    return codigos


def presionar(combinacion: str) -> None:
    codigos = codigos_teclas(combinacion)
    enviar(*[tecla(c) for c in codigos], *[tecla(c, arriba=True) for c in reversed(codigos)])


def escribir(texto: str) -> None:
    """Escribe en la ventana activa como si se tecleara (acentos, ñ y emojis incluidos)."""
    entradas = []
    for caracter in texto:
        if caracter == "\n":
            entradas += [tecla(0x0D), tecla(0x0D, arriba=True)]
            continue
        datos = caracter.encode("utf-16-le")  # un emoji son dos unidades (par sustituto)
        for i in range(0, len(datos), 2):
            codigo = int.from_bytes(datos[i:i + 2], "little")
            entradas += [tecla(unicode=codigo), tecla(unicode=codigo, arriba=True)]
    for i in range(0, len(entradas), 200):
        enviar(*entradas[i:i + 200])
