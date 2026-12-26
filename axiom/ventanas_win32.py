"""Ventanas de Windows (Win32): listar, buscar por título, traer al frente y mandar teclas. Antes estaba copiado en
plugins/sistema.py y plugins/escritorio.py; un arreglo en uno no llegaba al otro."""
import time

NAVEGADORES = ("google chrome", "microsoft edge", "mozilla firefox", "brave", "opera")
_KEYUP = 0x0002


def titulo(h) -> str:
    import win32gui

    return win32gui.GetWindowText(h).replace("​", "")  # Edge mete un espacio invisible en "Microsoft​ Edge"


def es_navegador(texto: str) -> bool:
    return texto.lower().endswith(NAVEGADORES)


def ventanas() -> list[tuple[int, str]]:
    """(handle, título) de las ventanas visibles con título, de la de más arriba a la de más abajo."""
    import win32gui

    salida = []
    win32gui.EnumWindows(lambda h, _: salida.append((h, titulo(h))) if win32gui.IsWindowVisible(h) and titulo(h) else None, None)
    return salida


def buscar(texto: str) -> tuple[int, str] | None:
    q = texto.lower().strip()
    return next(((h, t) for h, t in ventanas() if q in t.lower() and not t.startswith("AXIOM")), None)


def navegadores() -> list[tuple[int, str]]:
    return [(h, t) for h, t in ventanas() if es_navegador(t)]


def teclas(*vks: int) -> None:
    import win32api

    for vk in vks:
        win32api.keybd_event(vk, 0, 0, 0)
    for vk in reversed(vks):
        win32api.keybd_event(vk, 0, _KEYUP, 0)


def al_frente(h) -> bool:
    """True solo si la ventana quedó de verdad al frente: si no, las teclas irían a otra (ej. Ctrl+W a tu terminal)."""
    import win32api
    import win32con
    import win32gui

    if win32gui.IsIconic(h):
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
    win32api.mouse_event(win32con.MOUSEEVENTF_MOVE, 0, 0)  # entrada propia: Windows deja traer otra ventana al frente
    try:
        win32gui.SetForegroundWindow(h)
    except Exception:
        pass
    time.sleep(0.15)
    return win32gui.GetForegroundWindow() == h
