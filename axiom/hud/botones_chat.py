"""Botones rápidos del chat (captura, silenciar, modos...). Cada uno llama UNA herramienta por el Centinela,
igual que pedírselo por voz, pero sin pasar por el cerebro."""
import asyncio

from PyQt6.QtCore import QPoint, Qt, QTimer
from PyQt6.QtWidgets import QMenu

from axiom import config
from axiom.hud.acciones import ACCIONES, POR_DEFECTO, es_error
from axiom.modos import leer_modos


class BotonesChat:
    def __init__(self, hud):
        self.hud = hud
        self._escondidas: list = []  # ventanas que se esconden un instante para sacar una captura limpia

    def accion_rapida(self, ident: str) -> None:
        acc = ACCIONES.get(ident)
        if acc is None:
            return
        if acc.herramienta is None:
            self.menu_modos(ident)
        elif acc.sin_ventanas:
            self.esconder()
            QTimer.singleShot(300, lambda: self.ejecutar(ident, acc.herramienta, acc.args))
        else:
            self.ejecutar(ident, acc.herramienta, acc.args)

    def esconder(self) -> None:
        """La captura no debe salir con el chat, el orbe y las tarjetas encima."""
        h = self.hud
        self._escondidas = [w for w in (h.panel, h.tarjetas.widgets, h.burbuja, h.orbe) if w.isVisible()]
        for w in self._escondidas:
            w.hide()

    def reaparecer(self) -> None:
        escondidas, self._escondidas = self._escondidas, []
        for w in escondidas:
            w.show()
        if self.hud.panel in escondidas:
            self.hud.panel.campo.setFocus()

    def ejecutar(self, ident: str, herramienta: str, args: dict) -> None:
        """Igual que pedírselo por voz: pasa por el Centinela (permisos, confirmaciones), sin llamar al cerebro."""
        app = self.hud.app
        if not app.bucle:
            self.accion_lista(ident, "No pude: todavía estoy arrancando.")
            return
        self.hud.panel.accion_ocupada(ident, True)
        futuro = asyncio.run_coroutine_threadsafe(app.registro.ejecutar(herramienta, args, "local", via="boton"), app.bucle)

        def listo(f) -> None:
            try:
                texto = f.result()
            except Exception as e:  # la herramienta ya atrapa lo suyo: esto es por si falla el propio registro
                texto = f"Error: {e}"
            self.hud.puente.accion_lista.emit(ident, texto)

        futuro.add_done_callback(listo)

    def accion_lista(self, ident: str, texto: str) -> None:
        panel = self.hud.panel
        panel.accion_ocupada(ident, False)
        panel.mostrar_aviso(texto, es_error(texto))
        self.reaparecer()

    def menu_modos(self, ident: str) -> None:
        panel = self.hud.panel
        modos = leer_modos(self.hud.app.raiz / "config" / "modos.json")
        menu = QMenu(panel)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if not modos:
            menu.addAction("Aún no tienes modos").setEnabled(False)
            menu.addAction("Dime: «guarda el modo trabajo con Chrome y Steam»").setEnabled(False)
        for nombre, elementos in modos.items():
            menu.addAction(f"{nombre.capitalize()}  ·  {len(elementos)} cosas",
                           lambda n=nombre: self.ejecutar(ident, "modo", {"nombre": n}))
        boton = panel.botones_accion[ident]
        menu.popup(boton.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))

    def aplicar_acciones(self) -> None:
        """Ventana Configuración -> cambia qué botones se ven, sin reiniciar."""
        acciones = config.cargar(self.hud.app.raiz).get("hud", {}).get("acciones", POR_DEFECTO)
        self.hud.panel.set_acciones(acciones)
