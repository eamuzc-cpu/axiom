"""Cómo se mueve y cambia de tamaño el chat: arrastrar un borde, la marca de agarre y la animación de abrir y cerrar.
Los cálculos están en geometria.py; aquí solo se aplican al widget."""
from PyQt6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt
from PyQt6.QtGui import QColor, QPainter

from axiom.hud import estilo
from axiom.hud.componentes import CURSOR_BORDE, SOMBRA
from axiom.hud.geometria import bordes_en, caja_visible, destino_panel, inicio_animacion, redimensionar


class MovimientoMixin:
    def set_tamano(self, ancho: int, alto: int) -> None:
        self._tamano = QSize(max(ancho, self.minimumWidth()), max(alto, self.minimumHeight()))
        self.resize(self._tamano)

    def bordes(self, pos) -> str:
        """Qué bordes toca el puntero: "L", "RB"... o "" si está adentro."""
        return bordes_en(caja_visible(self.rect()), pos.x(), pos.y())

    def mousePressEvent(self, e) -> None:
        bordes = self.bordes(e.position())
        if bordes and e.button() == Qt.MouseButton.LeftButton:
            self._redim = (bordes, e.globalPosition().toPoint(), self.geometry())
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._redim is None:
            cursor = CURSOR_BORDE.get(self.bordes(e.position()))
            self.setCursor(cursor) if cursor else self.unsetCursor()
            return
        bordes, inicio, g0 = self._redim
        d = e.globalPosition().toPoint() - inicio
        self.setGeometry(redimensionar(g0, bordes, d.x(), d.y(), self.minimumSize()))

    def mouseReleaseEvent(self, e) -> None:
        if self._redim is None:
            super().mouseReleaseEvent(e)
            return
        self._redim = None
        self._tamano = self.size()
        self.redimensionado.emit(self.width(), self.height())

    def leaveEvent(self, _e) -> None:
        if self._redim is None:
            self.unsetCursor()

    def paintEvent(self, evento) -> None:
        super().paintEvent(evento)
        # Marca de agarre: tres puntos en diagonal en la esquina lejos del orbe.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(estilo.TEXTO_3))
        caja = QRectF(self.rect()).adjusted(SOMBRA, SOMBRA, -SOMBRA, -SOMBRA)
        x0 = caja.left() + 7 if "L" in self._esquina else caja.right() - 7
        y0 = caja.top() + 7 if "T" in self._esquina else caja.bottom() - 7
        sx = 1 if "L" in self._esquina else -1
        sy = 1 if "T" in self._esquina else -1
        for i, j in ((0, 0), (1, 0), (0, 1), (2, 0), (1, 1), (0, 2)):
            p.drawEllipse(QPointF(x0 + sx * i * 4, y0 + sy * j * 4), 1.1, 1.1)

    # ---------- abrir / cerrar desde el orbe ----------

    def abrir_desde(self, orbe: QRect) -> None:
        destino = self._destino(orbe)
        inicio, self._esquina = inicio_animacion(destino, orbe)
        self.setWindowOpacity(0.0)
        self.setGeometry(inicio)
        self.show()
        self.raise_()
        self.activateWindow()
        self.campo.setFocus()
        self._animar(inicio, destino, 0.0, 1.0, estilo.ABRIR_MS, QEasingCurve.Type.OutCubic)

    def cerrar_animado(self) -> None:
        if not self.isVisible():
            return
        g = self.geometry()
        fin = QRect(0, 0, int(g.width() * 0.97), int(g.height() * 0.97))
        fin.moveCenter(g.center())
        self._animar(g, fin, 1.0, 0.0, estilo.CERRAR_MS, QEasingCurve.Type.InCubic, al_final=self.hide)

    def _animar(self, desde: QRect, hasta: QRect, op0: float, op1: float, ms: int, curva, al_final=None) -> None:
        geo = QPropertyAnimation(self, b"geometry", self, duration=ms, startValue=desde, endValue=hasta, easingCurve=curva)
        opa = QPropertyAnimation(self, b"windowOpacity", self, duration=ms, startValue=op0, endValue=op1, easingCurve=curva)
        if al_final:
            opa.finished.connect(al_final)
        geo.start()
        opa.start()
        self._anim = (geo, opa)

    def _destino(self, orbe: QRect) -> QRect:
        pantalla = self.screen().availableGeometry() if self.screen() else orbe
        return destino_panel(orbe, pantalla, self._tamano.width(), self._tamano.height())
