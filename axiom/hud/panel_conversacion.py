"""La conversación del chat: globos de usuario y de AXIOM, las herramientas usadas como chips
y la tarjeta de confirmación en ámbar."""
from PyQt6.QtCore import QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from axiom.en_vivo import visible
from axiom.hud import estilo
from axiom.hud.componentes import etiqueta, markdown_seguro

SUGERENCIAS = ("¿Qué hora es?", "Genera una imagen de un faro al atardecer", "¿Cuánta VRAM libre tengo?", "Modo local")


class Propuesta(QLabel):
    """Texto que se puede tocar: lo leído con el atajo de leer (gris) o un archivo llegado por Telegram."""
    clic = pyqtSignal()

    def __init__(self, texto: str, nombre_objeto: str = "propuesta"):
        super().__init__(texto, objectName=nombre_objeto)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.clic.emit()
        super().mousePressEvent(e)


class ConversacionMixin:
    def _estado_vacio(self) -> QWidget:
        w = QWidget()
        caja = QVBoxLayout(w)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(8)
        lbl = etiqueta("Aplaude dos veces y habla, o escribe abajo.\nPrueba con:", "vacio")
        caja.addWidget(lbl)
        for texto in SUGERENCIAS:
            b = QPushButton(texto)
            b.setObjectName("sugerencia")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, t=texto: self.enviar.emit(t))
            caja.addWidget(b)
        return w

    def _tarjeta_confirmar(self):
        from PyQt6.QtWidgets import QFrame

        t = QFrame(objectName="confirmar")
        caja = QVBoxLayout(t)
        caja.setContentsMargins(14, 12, 14, 12)
        caja.setSpacing(6)
        caja.addWidget(etiqueta("Confirmar acción", "confirmarTitulo"))
        self.lbl_detalle = etiqueta("", "confirmarDetalle")
        self.lbl_detalle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        caja.addWidget(self.lbl_detalle)
        fila = QHBoxLayout()
        fila.addWidget(etiqueta("o di «sí» o «no»", "pie"))
        fila.addStretch(1)
        for nombre, valor, texto in (("no", False, "No"), ("si", True, "Sí, hazlo")):
            b = QPushButton(texto)
            b.setObjectName(nombre)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, v=valor: self.responder.emit(v))
            fila.addWidget(b)
        caja.addLayout(fila)
        t.hide()
        return t

    def _agregar(self, w: QWidget) -> None:
        self._vacio.hide()
        self.mensajes.insertWidget(self.mensajes.count() - 1, w)  # antes del indicador "pensando"
        QTimer.singleShot(30, lambda: self.desplazar.verticalScrollBar().setValue(self.desplazar.verticalScrollBar().maximum()))

    def agregar_usuario(self, texto: str, origen: str = "local") -> None:
        fila = QWidget()
        caja = QHBoxLayout(fila)
        caja.setContentsMargins(40, 0, 0, 0)
        caja.addStretch(1)
        globo = etiqueta(texto if origen == "local" else f"[{origen}] {texto}", "usuario")
        globo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        caja.addWidget(globo)
        self._agregar(fila)
        self._ancho_globo(globo, 40)

    def _ancho_globo(self, globo: QLabel, sangria: int) -> None:
        """Un QLabel con ajuste de línea junto a un stretch se encoge al mínimo: se le da su ancho natural, con tope
        270 y sin pasarse del chat (un globo más ancho empujaba todos los de la derecha fuera de la vista)."""
        visible = self.desplazar.viewport().width() - sangria - 10
        tope = min(270, visible) if visible > 120 else 270  # antes de mostrarse por primera vez el chat no tiene ancho
        globo.ensurePolished()  # ya dentro del chat: se mide con su letra, no con la de fábrica (cortaba una letra)
        globo.setFixedWidth(min(tope, globo.fontMetrics().horizontalAdvance(globo.text()) + 32))  # 24 de relleno + aire

    def _a_la_derecha(self, globo: QLabel, sangria: int = 40) -> None:
        fila = QWidget()
        caja = QHBoxLayout(fila)
        caja.setContentsMargins(sangria, 0, 0, 0)
        caja.addStretch(1)
        globo.setWordWrap(True)
        caja.addWidget(globo)
        self._agregar(fila)
        self._ancho_globo(globo, sangria)

    def agregar_adjunto(self, nombre: str, detalle: str) -> None:
        """Un archivo o una captura que va con tu próximo pedido."""
        texto = f"Imagen · {nombre}" if detalle == "imagen" else f"Archivo · {nombre} · {detalle}"
        self._a_la_derecha(etiqueta(f"{texto} · va con tu próximo pedido", "adjunto"))

    def agregar_propuesta(self, texto: str) -> None:
        """Lo que AXIOM leyó en voz alta con el atajo de leer. No fue al cerebro: al tocarlo queda entero en el cuadro
        de escribir, seleccionado, y decides si lo mandas (Enter) o no."""
        corto = texto if len(texto) <= 400 else texto[:397] + "…"
        globo = Propuesta(corto)
        globo.setToolTip("Leído en voz alta. Tócalo para usarlo como pedido.")
        globo.clic.connect(lambda: self.usar_propuesta(texto))
        self._a_la_derecha(globo)

    def agregar_recibido(self, nombre: str, ruta: str, detalle: str) -> None:
        """Un archivo que llegó desde el celular (Telegram). Al tocarlo, se abre su carpeta con el archivo marcado."""
        import subprocess

        aviso = Propuesta(f"Desde Telegram · {nombre} · {detalle} · ver en la carpeta", "adjunto")
        aviso.setWordWrap(True)
        aviso.setToolTip(ruta)
        aviso.clic.connect(lambda: subprocess.Popen(["explorer", "/select,", ruta]))
        self._agregar(aviso)

    def agregar_medios(self, archivos: list[str], titulo: str = ""):
        """Lo que salió de ComfyUI (imágenes, videos, audios): miniaturas que se tocan para verlas en grande y play.
        Antes el chat solo mostraba el texto del aviso, con la ruta."""
        from pathlib import Path

        from axiom.hud.medios import TarjetaMedios, tipo_de

        existentes = [a for a in archivos if tipo_de(a) and Path(a).is_file()]
        if not existentes:
            return None
        ancho = max(220, min(340, self.width() - 100))  # del panel: con el chat cerrado, la vista aún no tiene ancho
        tarjeta = TarjetaMedios(existentes, titulo, ancho)
        tarjeta.setFixedWidth(ancho)
        tarjeta.ver.connect(self.ver_en_grande.emit)
        self._agregar(tarjeta)
        return tarjeta

    def detener_medios(self) -> None:
        """Para los videos y audios que suenan en las tarjetas del chat («cierra el audio»)."""
        from axiom.hud.medios import Reproductor

        for reproductor in self.lista.findChildren(Reproductor):
            reproductor.detener()

    def usar_propuesta(self, texto: str) -> None:
        self.campo.setText(" ".join(texto.split()))  # el cuadro es de una línea
        self.campo.selectAll()
        self.campo.setFocus()

    def agregar_herramienta(self, nombre: str, nivel: str, resultado: str) -> None:
        denegada = str(resultado).startswith("denegado")
        chip = etiqueta(f"{'✕' if denegada else '⚙'} {nombre}", "chipError" if denegada else "chip")
        chip.setToolTip(f"[{nivel}] {resultado}")
        chip.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        self._chips.append(chip)

    def _bloque_axiom(self, cerebro: str):
        bloque = QWidget()
        caja = QVBoxLayout(bloque)
        caja.setContentsMargins(0, 0, 24, 0)
        caja.setSpacing(5)
        c = estilo.color_cerebro(cerebro)
        cabeza = etiqueta(f"AXIOM · {estilo.NOMBRE_CEREBRO.get(cerebro, cerebro)}", "etiqueta")
        cabeza.setStyleSheet(f"color: {c.name()};")
        caja.addWidget(cabeza)
        cuerpo = etiqueta("", formato=Qt.TextFormat.MarkdownText)
        cuerpo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        caja.addWidget(cuerpo)
        return bloque, caja, cuerpo

    def agregar_axiom(self, texto: str, cerebro: str) -> None:
        """La respuesta final. Si ya venía escribiéndose en vivo, reemplaza ese texto (sin [tono: …] ni borradores)."""
        if self._vivo is not None:
            bloque, caja, cuerpo, _t = self._vivo
            self._vivo = None
            self._reloj_vivo.stop()
        else:
            bloque, caja, cuerpo = self._bloque_axiom(cerebro)
            self._agregar(bloque)
        if self._chips:
            fila = QHBoxLayout()
            fila.setSpacing(4)
            for chip in self._chips[:6]:
                fila.addWidget(chip)
            if len(self._chips) > 6:
                fila.addWidget(etiqueta(f"+{len(self._chips) - 6}", "chip"))
            fila.addStretch(1)
            caja.insertLayout(1, fila)  # entre «AXIOM · cerebro» y el texto
            self._chips = []
        cuerpo.setText(markdown_seguro(texto))
        self._al_final()

    def escribir_en_vivo(self, trozo: str | None, cerebro: str) -> None:
        """Lo que el cerebro va escribiendo (streaming): un globo que crece. None = lo escrito no vale (se retractó o
        falló) y se borra."""
        if trozo is None:
            if self._vivo is not None:
                self._vivo[0].deleteLater()
                self._vivo = None
            return
        if self._vivo is None:
            bloque, caja, cuerpo = self._bloque_axiom(cerebro)
            self._vivo = (bloque, caja, cuerpo, [""])
            self._agregar(bloque)
        self._vivo[3][0] += trozo
        if not self._reloj_vivo.isActive():  # se repinta como mucho cada 60 ms, no en cada trozo
            self._reloj_vivo.start(60)

    def _pintar_vivo(self) -> None:
        if self._vivo is not None:
            self._vivo[2].setText(markdown_seguro(visible(self._vivo[3][0])))
            self._al_final()

    def _al_final(self) -> None:
        barra = self.desplazar.verticalScrollBar()
        QTimer.singleShot(30, lambda: barra.setValue(barra.maximum()))

    def agregar_error(self, texto: str) -> None:
        self._agregar(etiqueta(texto, "error"))

    def mostrar_confirmacion(self, detalle: str) -> None:
        self.lbl_detalle.setText(detalle if len(detalle) <= 320 else detalle[:317] + "…")
        self.tarjeta.show()
        self.acento = estilo.ALERTA
        self.update()

    def ocultar_confirmacion(self) -> None:
        self.tarjeta.hide()
        self.acento = None
        self.update()
