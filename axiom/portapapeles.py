"""Historial del portapapeles (los últimos 25 textos que copiaste, solo en memoria: no se guarda en disco) y el texto
seleccionado, para pedir «traduce lo que tengo seleccionado» o «resume lo que acabo de copiar» sin pegarlo en el chat.

No entra lo que copian los gestores de contraseñas (1Password, Bitwarden, KeePass, LastPass…) ni lo que la app marca
como privado para el historial de Windows (formatos ExcludeClipboardContentFromMonitorProcessing / CanIncludeInClipboardHistory)."""
import os
import re
import threading
import time
from typing import Annotated

from axiom import seleccion
from axiom.herramientas import herramienta
from axiom.secretos import ocultar

MAXIMO = 25
LARGO_MAXIMO = 5000
_GESTORES = ("1password", "bitwarden", "keepass", "keepassxc", "lastpass", "dashlane", "enpass", "nordpass", "roboform")
_PRIVADOS = ("ExcludeClipboardContentFromMonitorProcessing", "CanIncludeInClipboardHistory", "Clipboard Viewer Ignore")
SELECCION = re.compile(r"\blo\s+(?:que\s+tengo\s+)?(?:seleccionado|marcado)\b|\b(?:la|mi)\s+selecci[oó]n\b|"
                       r"\b(?:este|el)\s+texto\s+seleccionado\b", re.I)
COPIADO = re.compile(r"\blo\s+(?:que\s+)?(?:acabo\s+de\s+copiar|copi[eé]|tengo\s+copiado)\b|\bel\s+portapapeles\b", re.I)


def _de_un_gestor() -> bool:
    """¿Lo copió un gestor de contraseñas o algo marcado como privado?"""
    import psutil
    import win32clipboard
    import win32process

    try:
        for nombre in _PRIVADOS:
            if win32clipboard.IsClipboardFormatAvailable(win32clipboard.RegisterClipboardFormat(nombre)):
                return True
        dueno = win32clipboard.GetClipboardOwner()
        if dueno:
            proceso = psutil.Process(win32process.GetWindowThreadProcessId(dueno)[1]).name().lower()
            return proceso.startswith(_GESTORES)
    except Exception:  # sin dueño legible: se trata como normal
        return False
    return False


class Portapapeles:
    def __init__(self, cada: float = 1.0):
        self.historial: list[tuple[float, str]] = []
        self._cada = cada
        self._parar = threading.Event()
        self._lock = threading.Lock()

    def iniciar(self) -> None:
        threading.Thread(target=self._vigilar, daemon=True, name="portapapeles").start()

    def detener(self) -> None:
        self._parar.set()

    def _vigilar(self) -> None:
        """Mira el número de secuencia del portapapeles (una llamada a Windows por segundo, nada más)."""
        import ctypes

        user32 = ctypes.windll.user32
        visto = user32.GetClipboardSequenceNumber()
        while not self._parar.wait(self._cada):
            ahora = user32.GetClipboardSequenceNumber()
            if ahora == visto or seleccion.ocupado.is_set():
                continue
            visto = ahora
            if ahora == seleccion.secuencia_propia:  # el portapapeles que devolvió el atajo de leer: ya estaba
                continue
            try:
                if seleccion.abrir_portapapeles():
                    import win32clipboard

                    try:
                        privado = _de_un_gestor()
                        texto = "" if privado else seleccion.leer_texto_abierto()
                    finally:
                        win32clipboard.CloseClipboard()
                    self.agregar(texto)
            except Exception:  # otra app lo tiene tomado: se verá en la próxima vuelta
                pass

    def agregar(self, texto: str) -> None:
        texto = (texto or "").strip()
        if not texto or os.environ.get("AXIOM_SIN_HISTORIAL_PORTAPAPELES"):
            return
        with self._lock:
            self.historial = [h for h in self.historial if h[1] != texto][-(MAXIMO - 1):] + [(time.time(), texto[:LARGO_MAXIMO])]

    def ultimo(self) -> str:
        with self._lock:
            return self.historial[-1][1] if self.historial else ""

    @herramienta(riesgo="vigilar")
    def historial_portapapeles(self, cantidad: Annotated[int, "Cuántas copias recientes (máx. 25)"] = 10) -> str:
        """Lo último que el usuario copió (Ctrl+C), del más nuevo al más viejo. Solo en memoria desde que abrió AXIOM;
        las claves se ocultan y lo de los gestores de contraseñas no entra."""
        with self._lock:
            elegidos = list(reversed(self.historial))[:max(1, min(cantidad, MAXIMO))]
        if not elegidos:
            return "No hay copias en el historial (cuenta desde que abriste AXIOM)."
        return "\n".join(f"{i}. [{time.strftime('%H:%M', time.localtime(t))}] {ocultar(texto)[:400]}"
                         for i, (t, texto) in enumerate(elegidos, 1))

    @herramienta(riesgo="vigilar")
    def texto_seleccionado(self) -> str:
        """El texto que el usuario tiene seleccionado ahora en la ventana de adelante (si no hay, lo último que copió)."""
        texto = seleccion.texto_seleccionado() or self.ultimo()
        return ocultar(texto) if texto else "No hay texto seleccionado ni copiado."
