"""Gráfico de torta con leyenda, pintado a mano (Configuración > Cerebros: uso por cerebro y por modelo)."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

from axiom.hud import estilo

DIAMETRO = 112
FILA = 20


def tonos(base: QColor, n: int) -> list[QColor]:
    """n colores de la familia del cerebro: mismo tono, girando un poco y bajando la luz."""
    h, s, l, _a = base.getHslF()
    return [QColor.fromHslF((h + 0.06 * i) % 1.0, max(0.35, s - 0.08 * i), max(0.32, l - 0.07 * i)) for i in range(n)]


class Pastel(QWidget):
    def __init__(self, base: QColor):
        super().__init__()
        self._base = base
        self._datos: list[tuple[str, int]] = []
        self._vacio = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def poner(self, datos: dict[str, int], vacio: str, colores: dict[str, QColor] | None = None) -> None:
        self._datos = sorted(datos.items(), key=lambda kv: -kv[1])
        self._colores = colores or {}
        self._vacio = vacio
        self.setFixedHeight(max(DIAMETRO + 8, FILA * len(self._datos) + 8) if self._datos else 34)
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._datos:
            p.setPen(QColor(estilo.TEXTO_3))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, self._vacio)
            return
        total = sum(v for _k, v in self._datos)
        colores = tonos(self._base, len(self._datos))
        caja = QRectF(4, 4, DIAMETRO, DIAMETRO)
        angulo = 90 * 16  # desde arriba, en sentido horario
        # Separación entre porciones, del color de la tarjeta; con una sola porción no hay nada que separar.
        p.setPen(QPen(QColor(20, 23, 30), 2) if sum(1 for _k, v in self._datos if v) > 1 else Qt.PenStyle.NoPen)
        for (clave, valor), color in zip(self._datos, colores):
            barrido = -round(valor / total * 360 * 16)
            p.setBrush(self._colores.get(clave, color))
            p.drawPie(caja, angulo, barrido)
            angulo += barrido
        # Leyenda: color, nombre, pedidos y porcentaje (cifras alineadas)
        fuente = QFont("Segoe UI")
        fuente.setPointSizeF(9)
        p.setFont(fuente)
        x = DIAMETRO + 24
        for i, ((clave, valor), color) in enumerate(zip(self._datos, colores)):
            y = 6 + i * FILA
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self._colores.get(clave, color))
            p.drawRoundedRect(QRectF(x, y + 4, 10, 10), 3, 3)
            p.setPen(QColor(estilo.TEXTO))
            ancho = self.width() - x - 120
            p.drawText(QRectF(x + 18, y, ancho, FILA), Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(clave, Qt.TextElideMode.ElideRight, int(ancho)))
            p.setPen(QColor(estilo.TEXTO_2))
            p.drawText(QRectF(self.width() - 110, y, 106, FILA), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{valor} · {valor / total:.0%}")
