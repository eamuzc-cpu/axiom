"""El pomodoro en pantalla: solo un círculo de reloj, sin panel. El anillo se vacía con el tiempo; al medio, los minutos
y la fase. Sin botones a la vista:
  clic = iniciar / pausar / reanudar · clic derecho = presets, detener y cerrar · arrastrar = moverlo · Esc = cerrarlo.
El temporizador vive en el núcleo (axiom/pomodoro.py): cerrar el círculo no lo detiene."""
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen, QRadialGradient
from PyQt6.QtWidgets import QMenu, QWidget

from axiom.hud import estilo
from axiom.hud.ventana import ACENTO

DESCANSO = "#34D399"
PRESETS = ((25, 5), (50, 10), (15, 3))
LADO = 196  # px de la ventana; el círculo deja un borde para la sombra


def reloj(segundos: float) -> str:
    minutos, segundos = divmod(int(round(segundos)), 60)
    return f"{minutos:02d}:{segundos:02d}"


class VentanaPomodoro(QWidget):
    movido = pyqtSignal(int, int)
    margen = 10  # lo transparente alrededor del círculo (para la regla de no pisarse)

    def __init__(self, pomodoro):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(LADO, LADO)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Clic: iniciar o pausar · Clic derecho: más opciones · Arrástralo para moverlo")
        self.pomodoro = pomodoro
        self._presion = self._agarre = None
        self._reloj = QTimer(self, interval=250, timeout=self.update)

    def mostrar(self) -> None:
        self.show()
        self.raise_()
        self._reloj.start()

    def hideEvent(self, e) -> None:
        self._reloj.stop()  # el pomodoro sigue en el núcleo; solo deja de dibujarse
        super().hideEvent(e)

    # ---------- dibujo ----------

    def paintEvent(self, _e) -> None:
        e = self.pomodoro.estado()
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        centro = QPointF(LADO / 2, LADO / 2)
        radio = LADO / 2 - self.margen
        sombra = QRadialGradient(QPointF(centro.x(), centro.y() + 3), radio + self.margen)
        sombra.setColorAt(radio / (radio + self.margen) - 0.02, QColor(0, 0, 0, 90))
        sombra.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(sombra)
        p.drawEllipse(centro, radio + self.margen, radio + self.margen)
        p.setBrush(QColor(estilo.FONDO))  # el mismo fondo oscuro del chat, en círculo
        p.drawEllipse(centro, radio, radio)

        anillo = QRectF(centro.x() - radio + 12, centro.y() - radio + 12, 2 * radio - 24, 2 * radio - 24)
        p.setPen(QPen(QColor(255, 255, 255, 22), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(anillo)
        quieto = e["fase"] == "quieto"
        fraccion = 1.0 if quieto else (e["restante"] / e["total"] if e["total"] else 0.0)
        color = QColor(DESCANSO if e["fase"] == "descanso" else ACENTO)
        if e["pausado"]:
            color.setAlpha(120)
        if fraccion > 0:
            p.setPen(QPen(color, 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawArc(anillo, 90 * 16, int(-360 * 16 * max(0.0, min(1.0, fraccion))))  # desde arriba, como un reloj

        tiempo = reloj(self.pomodoro.foco_s if quieto else e["restante"])
        p.setPen(QColor(estilo.TEXTO))
        p.setFont(estilo.fuente(26, QFont.Weight.Light))
        p.drawText(QRectF(0, centro.y() - 30, LADO, 44), Qt.AlignmentFlag.AlignCenter, tiempo)
        if quieto:
            fase = "clic para empezar"
        elif e["pausado"]:
            fase = "en pausa"
        else:
            fase = f"{'foco' if e['fase'] == 'foco' else 'descanso'} · {e['ciclo']}/{e['ciclos']}"
        p.setPen(QColor(estilo.TEXTO_2))
        p.setFont(estilo.fuente(8.5))
        p.drawText(QRectF(0, centro.y() + 14, LADO, 20), Qt.AlignmentFlag.AlignCenter, fase)
        p.end()

    # ---------- clic, arrastre, menú y Esc ----------

    def _en_circulo(self, punto) -> bool:
        return (punto.x() - LADO / 2) ** 2 + (punto.y() - LADO / 2) ** 2 <= (LADO / 2 - self.margen) ** 2

    def mousePressEvent(self, e) -> None:
        if not self._en_circulo(e.position()):
            e.ignore()
            return
        if e.button() == Qt.MouseButton.RightButton:
            self._menu(e.globalPosition().toPoint())
            return
        self._presion = e.globalPosition().toPoint()
        self._agarre = self._presion - self.pos()

    def mouseMoveEvent(self, e) -> None:
        if self._agarre is not None:
            self.move(e.globalPosition().toPoint() - self._agarre)

    def mouseReleaseEvent(self, e) -> None:
        if self._presion is None:
            return
        if (e.globalPosition().toPoint() - self._presion).manhattanLength() < 5:  # clic, no arrastre
            self._alternar()
        else:
            self.movido.emit(self.x(), self.y())
        self._presion = self._agarre = None

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)

    def _alternar(self) -> None:
        e = self.pomodoro.estado()
        if e["fase"] == "quieto":
            self.pomodoro.iniciar(self.pomodoro.foco_s / 60, self.pomodoro.descanso_s / 60, self.pomodoro.ciclos)
        elif e["pausado"]:
            self.pomodoro.reanudar()
        else:
            self.pomodoro.pausar()
        self.update()

    def _menu(self, donde) -> None:
        menu = QMenu(self)
        menu.setStyleSheet(estilo.QSS)
        actual = (round(self.pomodoro.foco_s / 60), round(self.pomodoro.descanso_s / 60))
        for foco, descanso in PRESETS:
            accion = menu.addAction(f"Iniciar {foco} / {descanso} min",
                                    lambda _m=False, f=foco, d=descanso: (self.pomodoro.iniciar(f, d), self.update()))
            accion.setCheckable(True)
            accion.setChecked((foco, descanso) == actual)
        menu.addSeparator()
        if self.pomodoro.estado()["fase"] != "quieto":
            menu.addAction("Detener", lambda _m=False: (self.pomodoro.detener(), self.update()))
        menu.addAction("Cerrar (sigue corriendo)", lambda _m=False: self.hide())
        menu.exec(donde)
