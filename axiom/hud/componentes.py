"""Piezas comunes de las ventanas flotantes: el marco translúcido con sombra, las etiquetas y las medidas del panel."""
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QLabel, QSizePolicy, QWidget

from axiom.hud import estilo

SOMBRA = 14
ANCHO, ALTO = 392, 580  # tamaño por defecto; si lo cambias arrastrando, se recuerda (data/hud.json)
ANCHO_MIN, ALTO_MIN = 320, 400
BORDE, ESQUINA = 8, 18  # px desde el borde del panel que agarran para cambiar el tamaño (las esquinas, más fácil)
CURSOR_BORDE = {"L": Qt.CursorShape.SizeHorCursor, "R": Qt.CursorShape.SizeHorCursor,
                "T": Qt.CursorShape.SizeVerCursor, "B": Qt.CursorShape.SizeVerCursor,
                "LT": Qt.CursorShape.SizeFDiagCursor, "RB": Qt.CursorShape.SizeFDiagCursor,
                "RT": Qt.CursorShape.SizeBDiagCursor, "LB": Qt.CursorShape.SizeBDiagCursor}
_SIN_AJUSTE = {"chip", "chipError", "pie", "etiqueta", "marca", "fase", "aviso"}  # una línea, nunca se parten


class Flotante(QWidget):
    """Ventana sin marco, translúcida, con fondo redondeado y sombra pintados a mano
    (QGraphicsDropShadowEffect en un panel grande es lento)."""

    def __init__(self, radio: float = 20, activable: bool = True):
        super().__init__()
        banderas = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
        if not activable:
            banderas |= Qt.WindowType.WindowDoesNotAcceptFocus
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowFlags(banderas)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(estilo.QSS)
        self._radio = radio
        self.acento: QColor | None = None  # borde de color (ámbar al confirmar)
        self.fondo = QColor(estilo.FONDO)

    def paintEvent(self, _evento) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        caja = QRectF(self.rect()).adjusted(SOMBRA, SOMBRA, -SOMBRA, -SOMBRA)
        for k in range(SOMBRA, 0, -2):  # sombra suave por capas
            ruta = QPainterPath()
            ruta.addRoundedRect(caja.adjusted(-k, -k + 4, k, k + 4), self._radio + k, self._radio + k)
            p.fillPath(ruta, QColor(0, 0, 0, int(5 * (1 - k / SOMBRA)) + 1))
        ruta = QPainterPath()
        ruta.addRoundedRect(caja, self._radio, self._radio)
        p.fillPath(ruta, QBrush(self.fondo))
        p.setPen(QPen(self.acento or estilo.BORDE, 1.2 if self.acento else 1.0))
        p.drawPath(ruta)
        p.end()  # el Panel pinta encima su marca de agarre con otro QPainter


def rutas_soltadas(evento) -> list[str]:
    """Archivos arrastrados desde el Explorador o el escritorio (sobre el orbe o el chat)."""
    return [u.toLocalFile() for u in evento.mimeData().urls() if u.isLocalFile()]


class SoltarArchivos:
    """Mezcla para ventanas que reciben archivos: emiten `archivos(list)` con sus rutas."""

    def dragEnterEvent(self, e) -> None:
        if rutas_soltadas(e):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        rutas = rutas_soltadas(e)
        if rutas:
            e.acceptProposedAction()
            self.archivos.emit(rutas)


def etiqueta(texto: str, nombre: str | None = None, formato=Qt.TextFormat.PlainText) -> QLabel:
    l = QLabel()
    l.setTextFormat(formato)
    l.setText(texto)
    l.setWordWrap(nombre not in _SIN_AJUSTE)
    if nombre:
        l.setObjectName(nombre)
    return l


class Recortada(QLabel):
    """Etiqueta de una línea que se corta con «…» según el ancho que tenga, y lo recalcula si el chat cambia de tamaño."""

    def __init__(self, nombre: str):
        super().__init__()
        self.setObjectName(nombre)
        self.texto_completo = ""
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # nunca ensancha el panel

    def poner(self, texto: str) -> None:
        self.texto_completo = texto
        self._cortar()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._cortar()

    def _cortar(self) -> None:
        self.setText(self.fontMetrics().elidedText(self.texto_completo, Qt.TextElideMode.ElideRight, max(0, self.width())))


def icono_glifo(glifo: str, color: QColor, lado: int = 18) -> QIcon:
    """Un glifo de Segoe MDL2 pintado en un ícono de color (para el menú de permisos)."""
    lienzo = QPixmap(lado, lado)
    lienzo.fill(QColor(0, 0, 0, 0))
    p = QPainter(lienzo)
    p.setFont(estilo.iconos(lado * 0.55))
    p.setPen(color)
    p.drawText(lienzo.rect(), Qt.AlignmentFlag.AlignCenter, glifo)
    p.end()
    return QIcon(lienzo)


def markdown_seguro(texto: str) -> str:
    """Markdown sí (negritas, listas, código); HTML del modelo no se interpreta."""
    return texto.replace("&", "&amp;").replace("<", "&lt;")
