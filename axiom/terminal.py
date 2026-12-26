"""Escribir y leer en la consola de otro programa (Claude Code en su ventana de terminal), sin tocar el teclado ni el
foco: se adjunta a su consola (AttachConsole) y mete las teclas en su búfer de entrada (WriteConsoleInputW). Funciona
con la ventana minimizada, detrás de otras o con la sesión bloqueada; SendInput no.

Un proceso solo puede estar en una consola a la vez, así que esto corre en un proceso aparte:
  python -m axiom.terminal escribir|teclas|leer <pid>   (lo que se escribe entra por stdin, en UTF-8)
Lo usa axiom/claude_code.py con escribir() / teclas() / leer()."""
import ctypes
import ctypes.wintypes as w
import json
import subprocess
import sys
import time
from pathlib import Path

_KEY_EVENT = 0x0001
_GENERIC_RW = 0x80000000 | 0x40000000
_COMPARTIDO = 0x1 | 0x2
_OPEN_EXISTING = 3
_DETACHED = 0x00000008
# Teclas con nombre para /tecla (Telegram) y la herramienta: (código virtual, carácter que manda la consola).
TECLAS = {"enter": (0x0D, "\r"), "esc": (0x1B, "\x1b"), "tab": (0x09, "\t"), "retroceso": (0x08, "\b"),
          "arriba": (0x26, ""), "abajo": (0x28, ""), "izquierda": (0x25, ""), "derecha": (0x27, ""),
          "espacio": (0x20, " "), **{str(n): (0x30 + n, str(n)) for n in range(10)}, "y": (0x59, "y"), "n": (0x4E, "n")}
_ALIAS = {"escape": "esc", "intro": "enter", "return": "enter", "up": "arriba", "down": "abajo", "backspace": "retroceso",
          "borrar": "retroceso", "space": "espacio", "si": "y", "sí": "y", "no": "n"}
PAUSA_ENTER = 0.6  # s: si el Enter llega pegado al texto, la consola lo toma como parte de un pegado y no lo envía


class _Tecla(ctypes.Structure):
    _fields_ = [("bKeyDown", w.BOOL), ("wRepeatCount", w.WORD), ("wVirtualKeyCode", w.WORD),
                ("wVirtualScanCode", w.WORD), ("uChar", w.WCHAR), ("dwControlKeyState", w.DWORD)]


class _Evento(ctypes.Union):
    _fields_ = [("KeyEvent", _Tecla), ("_relleno", ctypes.c_byte * 16)]


class _Registro(ctypes.Structure):
    _fields_ = [("EventType", w.WORD), ("Event", _Evento)]


class _Coord(ctypes.Structure):
    _fields_ = [("X", w.SHORT), ("Y", w.SHORT)]


class _Rect(ctypes.Structure):
    _fields_ = [("Left", w.SHORT), ("Top", w.SHORT), ("Right", w.SHORT), ("Bottom", w.SHORT)]


class _InfoBufer(ctypes.Structure):
    _fields_ = [("dwSize", _Coord), ("dwCursorPosition", _Coord), ("wAttributes", w.WORD),
                ("srWindow", _Rect), ("dwMaximumWindowSize", _Coord)]


def nombre_tecla(nombre: str) -> str | None:
    nombre = nombre.strip().lower()
    nombre = _ALIAS.get(nombre, nombre)
    return nombre if nombre in TECLAS else None


def registros(texto: str = "", tecla: str | None = None) -> list[tuple[int, str]]:
    """(código virtual, carácter) de cada pulsación. Los saltos de línea pasan a espacio: un Enter a mitad del texto
    mandaría el pedido cortado."""
    if tecla is not None:
        return [TECLAS[tecla]]
    texto = " ".join(texto.replace("\r", "\n").split("\n"))
    unidades = texto.encode("utf-16-le")
    return [(0, unidades[i:i + 2].decode("utf-16-le", "surrogatepass")) for i in range(0, len(unidades), 2)]


def _k32():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = w.HANDLE
    return k32


def _adjuntar(k32, pid: int) -> None:
    k32.FreeConsole()  # con CREATE_NO_WINDOW este proceso ya trae una consola propia (oculta)
    if not k32.AttachConsole(pid):
        raise OSError(f"no pude entrar a la consola del proceso {pid} (error {ctypes.get_last_error()})")


def _abrir(k32, nombre: str):
    h = k32.CreateFileW(nombre, _GENERIC_RW, _COMPARTIDO, None, _OPEN_EXISTING, 0, None)
    if not h or h == w.HANDLE(-1).value:
        raise OSError(f"no pude abrir {nombre} (error {ctypes.get_last_error()})")
    return h


def _mandar(k32, entrada, pulsaciones: list[tuple[int, str]]) -> None:
    lote = (_Registro * (len(pulsaciones) * 2))()
    for i, (vk, caracter) in enumerate(pulsaciones):
        for j, abajo in enumerate((True, False)):
            r = lote[i * 2 + j]
            r.EventType = _KEY_EVENT
            r.Event.KeyEvent.bKeyDown = abajo
            r.Event.KeyEvent.wRepeatCount = 1
            r.Event.KeyEvent.wVirtualKeyCode = vk
            r.Event.KeyEvent.uChar = caracter or "\0"
    escritos = w.DWORD()
    if not k32.WriteConsoleInputW(entrada, lote, len(lote), ctypes.byref(escritos)):
        raise OSError(f"la consola no aceptó las teclas (error {ctypes.get_last_error()})")


def _leer_pantalla(k32, lineas: int) -> str:
    salida = _abrir(k32, "CONOUT$")
    info = _InfoBufer()
    if not k32.GetConsoleScreenBufferInfo(salida, ctypes.byref(info)):
        raise OSError(f"no pude leer la pantalla (error {ctypes.get_last_error()})")
    ancho = info.dwSize.X
    filas = []  # lo visible en la ventana; lo de abajo que está en blanco se descarta y quedan las últimas `lineas`
    for y in range(info.srWindow.Top, info.srWindow.Bottom + 1):
        bufer = ctypes.create_unicode_buffer(ancho)
        leidos = w.DWORD()
        k32.ReadConsoleOutputCharacterW(salida, bufer, ancho, _Coord(0, y), ctypes.byref(leidos))
        filas.append(bufer.value[:leidos.value].rstrip())
    while filas and not filas[-1]:
        filas.pop()
    return "\n".join(filas[-lineas:])


def _principal(accion: str, pid: int, datos: dict) -> str:
    k32 = _k32()
    _adjuntar(k32, pid)
    try:
        if accion == "leer":
            return _leer_pantalla(k32, int(datos.get("lineas", 40)))
        if accion == "ventana":  # para capturar el monitor donde está
            return str(ctypes.WinDLL("kernel32").GetConsoleWindow() or 0)
        entrada = _abrir(k32, "CONIN$")
        if accion == "escribir":
            _mandar(k32, entrada, registros(datos.get("texto", "")))
            if datos.get("enter", True):
                time.sleep(PAUSA_ENTER)
                _mandar(k32, entrada, registros(tecla="enter"))
        else:  # teclas: ["esc"], ["2"], ["abajo", "enter"]...
            for tecla in datos.get("teclas", []):
                _mandar(k32, entrada, registros(tecla=tecla))
                time.sleep(0.08)
        return "ok"
    finally:
        k32.FreeConsole()


def _ayudante(accion: str, pid: int, datos: dict, espera: float = 15) -> str:
    """Corre _principal en un proceso aparte (sin ventana): AttachConsole no puede usarse en el de AXIOM."""
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe" and (python.parent / "python.exe").exists():
        python = python.parent / "python.exe"  # pythonw puede quedar sin stdout; con DETACHED tampoco abre ventana
    try:
        hecho = subprocess.run([str(python), "-m", "axiom.terminal", accion, str(pid)], input=json.dumps(datos).encode(),
                               capture_output=True, timeout=espera, creationflags=_DETACHED,
                               cwd=Path(__file__).resolve().parents[1])
    except subprocess.TimeoutExpired:
        raise OSError(f"la consola del proceso {pid} no respondió en {espera:.0f} s") from None
    salida = hecho.stdout.decode("utf-8", "replace").strip()
    if hecho.returncode != 0:
        raise OSError(salida or hecho.stderr.decode("utf-8", "replace").strip() or f"falló ({hecho.returncode})")
    return salida


def escribir(pid: int, texto: str, enter: bool = True) -> None:
    _ayudante("escribir", pid, {"texto": texto, "enter": enter})


def teclas(pid: int, nombres: list[str]) -> None:
    _ayudante("teclas", pid, {"teclas": nombres})


def leer(pid: int, lineas: int = 40) -> str:
    return _ayudante("leer", pid, {"lineas": lineas})


def ventana(pid: int) -> int | None:
    """La ventana de su consola (0/None con Windows Terminal, que no la expone)."""
    try:
        return int(_ayudante("ventana", pid, {}, espera=5)) or None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


if __name__ == "__main__":
    accion, pid = sys.argv[1], int(sys.argv[2])
    datos = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    try:
        resultado = _principal(accion, pid, datos)
    except OSError as e:
        sys.stdout.buffer.write(str(e).encode("utf-8"))
        sys.exit(1)
    sys.stdout.buffer.write(resultado.encode("utf-8"))
