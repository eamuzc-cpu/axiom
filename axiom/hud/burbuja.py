"""Burbuja de subtítulos: aparece junto al orbe con lo que entendió y lo que respondió, y se va sola.
Si hay que confirmar algo, trae los botones Sí/No y no se va hasta que respondas."""
from PyQt6.QtCore import QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from axiom.hud import estilo
from axiom.hud.componentes import SOMBRA, Flotante, etiqueta
from axiom.hud.geometria import ubicar_burbuja


class Burbuja(Flotante):
    clic = pyqtSignal()
    respuesta = pyqtSignal(bool)

    def __init__(self):
        super().__init__(radio=16, activable=False)
        self.setFixedWidth(340 + 2 * SOMBRA)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(SOMBRA + 14, SOMBRA + 10, SOMBRA + 14, SOMBRA + 12)
        caja.setSpacing(4)
        self.titulo = etiqueta("", "etiqueta")
        self.texto = etiqueta("")
        caja.addWidget(self.titulo)
        caja.addWidget(self.texto)
        self.botones = QWidget()
        fila = QHBoxLayout(self.botones)
        fila.setContentsMargins(0, 6, 0, 0)
        fila.addStretch(1)
        for nombre, valor, texto in (("no", False, "No"), ("si", True, "Sí, hazlo")):
            b = QPushButton(texto)
            b.setObjectName(nombre)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, v=valor: self.respuesta.emit(v))
            fila.addWidget(b)
        caja.addWidget(self.botones)
        self._ocultar = QTimer(self, singleShot=True, timeout=self.hide)

    def mostrar(self, titulo: str, texto: str, color: QColor, junto_a: QRect, confirmar: bool = False) -> None:
        self.titulo.setText(titulo)
        self.titulo.setStyleSheet(f"color: {color.name()};")
        self.texto.setText(texto if len(texto) <= 240 else texto[:237] + "…")
        self.botones.setVisible(confirmar)
        self.acento = estilo.ALERTA if confirmar else None
        self.adjustSize()
        self._ubicar(junto_a)
        self.show()
        self.update()
        self._ocultar.stop()
        if not confirmar:  # lo que hay que confirmar se queda hasta que respondas
            self._ocultar.start(min(12000, max(4500, 60 * len(texto))))

    def _ubicar(self, orbe: QRect) -> None:
        pantalla = self.screen().availableGeometry() if self.screen() else orbe
        self.move(*ubicar_burbuja(orbe, pantalla, self.width(), self.height()))

    def enterEvent(self, _e) -> None:
        self._ocultar.stop()  # mientras la lees, no se va

    def leaveEvent(self, _e) -> None:
        if not self.botones.isVisible():
            self._ocultar.start(2500)

    def mousePressEvent(self, _e) -> None:
        if not self.botones.isVisible():
            self.clic.emit()
