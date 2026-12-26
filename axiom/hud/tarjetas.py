"""Tarjetas de información junto al orbe (hora, clima, PC, internet...). No están siempre a la vista:
aparecen solo cuando el pedido toca un tema, y salen junto con la respuesta."""
from axiom import config, rendimiento
from axiom.hud.datos import TEMA_DE_HERRAMIENTA, Fuentes, temas_de
from axiom.hud.widgets import Widgets


class Tarjetas:
    def __init__(self, hud):
        self.hud = hud
        cfg = hud.app.cfg.get("hud", {})
        self.widgets = Widgets()
        self.activas = bool(cfg.get("widgets", True))
        self._temas_pedido: set[str] = set()  # temas del pedido en curso
        hud.puente.datos.connect(self.widgets.recibir)
        rendimiento.pausar_en_ahorro = bool(cfg.get("pausar_en_ahorro", True))
        self.fuentes = Fuentes(hud.puente.datos.emit, cfg.get("ciudad", "Santiago"),
                               cache=hud.app.raiz / "data" / "datos_cache.json", apagadas=cfg.get("fuentes_apagadas") or ())
        self.widgets.visible_cambio.connect(self.fuentes.poner_visibles)
        self.fuentes.iniciar()
        hud.orbe.movido.connect(lambda *_: self.widgets.hide())

    def nuevo_pedido(self, texto: str) -> None:
        self._temas_pedido = temas_de(texto)
        if self.activas:
            self.fuentes.refrescar(self._temas_pedido)  # mientras el cerebro piensa, los datos se ponen al día

    def herramienta_usada(self, nombre: str) -> None:
        tema = TEMA_DE_HERRAMIENTA.get(nombre.split("__")[-1])
        if tema:
            self._temas_pedido.add(tema)
            if self.activas:
                self.fuentes.refrescar({tema})

    def al_responder(self) -> None:
        temas, self._temas_pedido = self._temas_pedido, set()
        temas -= self.hud.temas_con_ventana()  # el clima o el PC salen en su ventana: sin tarjeta repetida
        if temas and self.activas:
            # Con el chat abierto la tarjeta va al lado del chat; si no, arriba del orbe.
            panel, orbe = self.hud.panel, self.hud.orbe
            junto_a = panel.geometry() if panel.isVisible() else orbe.geometry()
            self.widgets.mostrar_temas(temas, junto_a, al_lado=panel.isVisible())

    def alternar(self) -> None:
        self.activas = not self.activas
        config.guardar_ajustes(self.hud.app.raiz, {"hud.widgets": self.activas})
        self.mostrar()

    def aplicar(self) -> None:
        cfg = config.cargar(self.hud.app.raiz).get("hud", {})
        self.activas = bool(cfg.get("widgets", True))
        self.fuentes.apagadas = set(cfg.get("fuentes_apagadas") or ())
        rendimiento.pausar_en_ahorro = bool(cfg.get("pausar_en_ahorro", True))
        self.mostrar()  # la ciudad del clima cambia al reiniciar AXIOM

    def mostrar(self) -> None:
        """Ya no están siempre a la vista: aparecen solo al preguntar algo relacionado (ver al_responder)."""
        if not self.activas or self.hud.orbe_oculto:
            self.widgets.hide()
