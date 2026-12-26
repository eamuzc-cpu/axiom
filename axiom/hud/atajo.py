"""Atajos globales (Alt+Espacio, F9, Ctrl+Espacio…) con RegisterHotKey en un hilo propio con su bucle
de mensajes Win32.

No se usa nativeEvent de Qt: en PyQt6 sobrescribirlo hace caer el proceso
(violación de acceso al mostrar la ventana, probado 2026-10-15 con un widget vacío)."""
import ctypes
import ctypes.wintypes as wt
import threading

_WM_HOTKEY, _WM_QUIT = 0x0312, 0x0012
_MOD_ALT, _MOD_CONTROL, _MOD_SHIFT, _MOD_WIN, _MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
_VK_SPACE = 0x20
_MODIFICADORES = {"ctrl": _MOD_CONTROL, "control": _MOD_CONTROL, "alt": _MOD_ALT, "shift": _MOD_SHIFT,
                  "mayus": _MOD_SHIFT, "win": _MOD_WIN}
_TECLAS = {"space": _VK_SPACE, "espacio": _VK_SPACE, **{f"f{n}": 0x6F + n for n in range(1, 13)},
           **{chr(c): c for c in range(ord("a"), ord("z") + 1)}, **{str(d): 0x30 + d for d in range(10)}}


def leer_combinacion(texto: str) -> tuple[int, int]:
    """«ctrl+space» -> (MOD_CONTROL, VK_SPACE). Teclas: space, f1-f12, letras y dígitos; modificadores: ctrl, alt,
    shift, win. La letra va en mayúscula para Win32 (su código virtual es el ASCII en mayúscula)."""
    *mods, tecla = [p.strip().lower() for p in texto.split("+") if p.strip()] or [""]
    if tecla not in _TECLAS or any(m not in _MODIFICADORES for m in mods):
        raise ValueError(f"No entiendo el atajo «{texto}». Ejemplos: ctrl+space, ctrl+shift+space, f8.")
    modificador = 0
    for m in mods:
        modificador |= _MODIFICADORES[m]
    vk = _TECLAS[tecla]
    return modificador, ord(tecla.upper()) if len(tecla) == 1 and tecla.isalpha() else vk


class AtajoGlobal:
    def __init__(self, al_presionar, modificador: int = _MOD_ALT, tecla: int = _VK_SPACE, ident: int = 1):
        self._al_presionar = al_presionar  # se llama desde el hilo del atajo: debe ser seguro entre hilos
        self._mod, self._vk, self._id = modificador, tecla, ident  # por defecto Alt+Espacio; F9 = (0, 0x78)
        self._hilo_id = 0
        self._hilo: threading.Thread | None = None
        self._ok = False
        self._listo = threading.Event()

    @property
    def activo(self) -> bool:
        return self._ok and self._hilo is not None and self._hilo.is_alive()

    def iniciar(self) -> bool:
        """Registra el atajo. Se puede volver a llamar después de detener (Ctrl+Espacio va y viene con el orbe)."""
        if self.activo:
            return True
        self._ok = False
        self._listo.clear()  # sin esto, la segunda vez devolvía el resultado viejo antes de registrar
        self._hilo = threading.Thread(target=self._correr, daemon=True, name=f"atajo-{self._id}")
        self._hilo.start()
        self._listo.wait(2)
        return self._ok

    def detener(self) -> None:
        """Suelta el atajo: otras apps vuelven a recibir esa combinación."""
        if self._hilo_id:
            ctypes.windll.user32.PostThreadMessageW(self._hilo_id, _WM_QUIT, 0, 0)
        if self._hilo is not None and self._hilo is not threading.current_thread():
            self._hilo.join(1)  # que UnregisterHotKey termine antes de un iniciar() seguido
        self._hilo_id = 0
        self._ok = False

    def _correr(self) -> None:
        user32 = ctypes.windll.user32
        self._hilo_id = ctypes.windll.kernel32.GetCurrentThreadId()
        self._ok = bool(user32.RegisterHotKey(None, self._id, self._mod | _MOD_NOREPEAT, self._vk))
        self._listo.set()
        if not self._ok:
            return
        msg = wt.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY:
                    self._al_presionar()
        finally:
            user32.UnregisterHotKey(None, self._id)
