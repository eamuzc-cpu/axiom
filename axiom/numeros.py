"""«Muestra números»: los botones de la ventana de adelante con un número encima; dices «clic 3» y AXIOM lo aprieta.

Idea de opensky (app/controls/numbers.js y map.js, MIT, © Saad Kamal y colaboradores): hasta 48 controles, los
números duran poco (aquí 45 s, para dar tiempo a hablar) y antes de apretar se comprueba que el control siga en el
mismo lugar y con el mismo nombre; si la ventana cambió, no se hace nada. Los nombres salen de UI Automation: sin
captura de pantalla ni modelo de visión.

El HUD dibuja los números con el evento «marcas» (axiom/hud/marcas.py)."""
import os
import time
from typing import Annotated

from axiom import uia
from axiom.herramientas import herramienta

DURA_S = 45
LIMITE = 48


def _ventana_del_usuario() -> int:
    """La ventana de adelante que no es de AXIOM (con el chat adelante, la de atrás)."""
    import win32gui
    import win32process

    from axiom import ventanas_win32

    for h in [win32gui.GetForegroundWindow(), *(h for h, _t in ventanas_win32.ventanas())]:
        if h and win32process.GetWindowThreadProcessId(h)[1] != os.getpid():
            return h
    return 0


class Numeros:
    def __init__(self, bus, reloj=time.monotonic):
        self._bus = bus
        self._reloj = reloj
        self.ventana = 0
        self.lista: list[dict] = []
        self.hasta = 0.0

    def nombre_de(self, numero) -> str:
        """El nombre del control con ese número (el revisor lo mira: «clic 4» sobre «Eliminar» pide confirmación)."""
        try:
            return self.lista[int(numero) - 1]["nombre"] if self._reloj() < self.hasta else ""
        except (ValueError, IndexError, TypeError):
            return ""

    def _ocultar(self) -> None:
        self._bus.emitir("marcas", marcas=[])

    @herramienta(riesgo="seguro")
    def mostrar_numeros(self) -> str:
        """Pone un número sobre cada botón, menú, pestaña y enlace de la ventana de adelante (hasta 48), para que el
        usuario diga «clic 3». Después usa clic_numero con el número que diga. Sirve cuando no sabes el nombre exacto."""
        h = _ventana_del_usuario()
        if not h:
            return "No hay ninguna ventana adelante."
        lista = uia.controles(h, LIMITE)
        if not lista:
            return "Esa ventana no dice qué botones tiene (no expone UI Automation). Usa clic_en con la descripción."
        self.ventana, self.lista, self.hasta = h, lista, self._reloj() + DURA_S
        self._bus.emitir("marcas", marcas=[{"n": i, "caja": c["caja"]} for i, c in enumerate(lista, 1)], dura_s=DURA_S)
        return (f"Puse {len(lista)} números en pantalla (duran {DURA_S} s):\n"
                + "\n".join(f"{i}. {c['nombre']} ({c['tipo']})" for i, c in enumerate(lista, 1)))

    @herramienta(riesgo="preguntar")
    def clic_numero(self, numero: Annotated[int, "El número que muestra mostrar_numeros"]) -> str:
        """Aprieta el control con ese número (los que puso mostrar_numeros). Si el control cambió de lugar, no hace nada."""
        from axiom import toma

        if toma.tomado():
            return toma.AVISO
        if self._reloj() >= self.hasta or not self.lista:
            return "Los números ya no están en pantalla: usa mostrar_numeros de nuevo."
        if not 1 <= numero <= len(self.lista):
            return f"No hay número {numero}: van del 1 al {len(self.lista)}."
        control = self.lista[numero - 1]
        self._ocultar()
        self.hasta = 0.0  # se usan una vez: otro clic pide números nuevos (la ventana pudo cambiar)
        apretado = uia.apretar_en(self.ventana, control["caja"], control["nombre"])
        if apretado is None:
            return f"'{control['nombre']}' ya no está donde estaba (la ventana cambió): no hice nada. Pide los números de nuevo."
        if apretado:
            return f"Apreté {numero}: '{control['nombre']}' (sin mover el ratón)."
        from axiom import teclado

        izq, arriba, der, abajo = control["caja"]
        import ctypes

        ctypes.windll.user32.SetCursorPos((izq + der) // 2, (arriba + abajo) // 2)
        time.sleep(0.05)
        abajo_, arriba_ = teclado.MOUSE["izquierdo"]
        teclado.enviar(teclado.raton(abajo_), teclado.raton(arriba_))
        toma.marcar(((izq + der) // 2, (arriba + abajo) // 2))
        return f"Hice clic en {numero}: '{control['nombre']}'."
