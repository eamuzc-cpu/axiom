"""Base de las ventanas que AXIOM muestra según lo que le pides (calendario, correo, clima, PC, discos, procesos,
modelo local, pomodoro). Todas iguales al chat: el marco Flotante (esquinas redondeadas, fondo oscuro translúcido,
sombra). Se arrastran desde arriba, Esc las cierra (después de hacerles clic) y avisan dónde quedaron (movido); el
HUD guarda también dónde estaban al cerrarlas, y vuelven a abrirse ahí."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from axiom.hud import estilo
from axiom.hud.componentes import SOMBRA, Flotante

ACENTO = "#67E8F9"
QSS_VENTANAS = f"""
QLabel#venTitulo {{ color: {estilo.TEXTO}; font-size: 13pt; font-weight: 600; padding-left: 2px; }}
QLabel#venSeccion {{ color: {estilo.TEXTO_3}; font-size: 8.5pt; font-weight: 600; }}
QLabel#venDato {{ color: {estilo.TEXTO_2}; font-size: 9pt; }}
QLabel#venTexto {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
QFrame#venLinea {{ background: rgba(255,255,255,18); border: none; }}
QScrollArea {{ background: transparent; border: none; }}
QPushButton#opcion {{ color: {estilo.TEXTO_2}; background: rgba(255,255,255,8); border-radius: 9px; padding: 5px 12px;
    font-size: 9pt; }}
QPushButton#opcion:hover {{ color: {estilo.TEXTO}; background: rgba(255,255,255,18); }}
QPushButton#opcion[actual="true"] {{ background: {ACENTO}; color: #0B0D11; font-weight: 600; }}
QPushButton#accion {{ color: {estilo.TEXTO}; background: rgba(255,255,255,14); border-radius: 9px; padding: 6px 14px; }}
QPushButton#accion:hover {{ background: rgba(255,255,255,24); }}
QPushButton#accion:disabled {{ color: {estilo.TEXTO_3}; }}
QPushButton#primario {{ background: {ACENTO}; color: #0B0D11; font-weight: 600; border-radius: 9px; padding: 7px 20px; }}
QPushButton#primario:hover {{ background: #A5F3FC; }}
QPushButton#primario:disabled {{ background: rgba(103,232,249,70); color: #0B0D11; }}
QLineEdit#campo {{ background: rgba(255,255,255,12); border: 1px solid rgba(255,255,255,24); border-radius: 8px;
    padding: 5px 8px; font-size: 10pt; }}
QLineEdit#campo:focus, QPlainTextEdit#texto:focus {{ border-color: rgba(103,232,249,140); }}
QPlainTextEdit#texto {{ background: rgba(255,255,255,12); border: 1px solid rgba(255,255,255,24); border-radius: 8px;
    padding: 4px; font-size: 10pt; selection-background-color: rgba(103,232,249,90); }}
"""


def linea() -> QFrame:
    separador = QFrame(objectName="venLinea")
    separador.setFixedHeight(1)
    return separador


def marcar(boton: QPushButton, actual: bool) -> None:
    """Botón de opción encendido o apagado (estilo [actual="true"])."""
    boton.setProperty("actual", "true" if actual else "false")
    boton.style().unpolish(boton)  # sin esto Qt no vuelve a leer el estilo con la propiedad nueva
    boton.style().polish(boton)


def desplazable() -> tuple[QScrollArea, QVBoxLayout]:
    """Una zona con scroll vertical y su capa para ir agregando filas."""
    cuerpo = QWidget()
    capas = QVBoxLayout(cuerpo)
    capas.setContentsMargins(0, 0, 4, 0)
    capas.setSpacing(3)
    zona = QScrollArea()
    zona.setWidgetResizable(True)
    zona.setWidget(cuerpo)
    zona.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    zona.setFrameShape(QFrame.Shape.NoFrame)
    return zona, capas


def vaciar(capas) -> None:
    while capas.count():
        item = capas.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            vaciar(item.layout())


class Ventana(Flotante):
    movido = pyqtSignal(int, int)
    escape = pyqtSignal()  # Esc en una: el HUD cierra todas (al arrancar, la bienvenida abre varias)
    ALTO_AGARRE = 52  # px desde arriba que sirven para arrastrarla
    margen = SOMBRA  # borde transparente (la sombra): la regla de no pisarse mira solo lo visible

    def __init__(self, ancho: int, alto: int, qss: str = ""):
        super().__init__(radio=18)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)  # que aparezca no te quita el teclado
        self.setStyleSheet(estilo.QSS + QSS_VENTANAS + qss)
        self.resize(ancho, alto)
        self._agarre = None
        self.capas = QVBoxLayout(self)
        self.capas.setContentsMargins(SOMBRA + 16, SOMBRA + 12, SOMBRA + 16, SOMBRA + 12)
        self.capas.setSpacing(8)

    def boton_icono(self, glifo: str, ayuda: str, accion) -> QPushButton:
        boton = QPushButton(glifo, objectName="icono")
        boton.setFixedSize(28, 28)
        boton.setToolTip(ayuda)
        boton.setCursor(Qt.CursorShape.PointingHandCursor)
        boton.clicked.connect(accion)
        return boton

    def cabecera(self, titulo: str, *extras) -> QLabel:
        """Título a la izquierda; botones extra y la X a la derecha. Devuelve la etiqueta del título."""
        fila = QHBoxLayout()
        fila.setSpacing(4)
        etiqueta = QLabel(titulo, objectName="venTitulo")
        fila.addWidget(etiqueta)
        fila.addStretch(1)
        for extra in extras:
            fila.addWidget(extra)
        fila.addWidget(self.boton_icono("", "Cerrar (Esc)", self.hide))
        self.capas.addLayout(fila)
        return etiqueta

    # ---------- arrastrar y Esc ----------

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < SOMBRA + self.ALTO_AGARRE:
            self._agarre = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e) -> None:
        if self._agarre is not None:
            self.move(e.globalPosition().toPoint() - self._agarre)

    def mouseReleaseEvent(self, _e) -> None:
        if self._agarre is not None:
            self._agarre = None
            self.movido.emit(self.x(), self.y())

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
            self.escape.emit()
        else:
            super().keyPressEvent(e)


class VentanaImagen(Ventana):
    """Una imagen en su propia ventana, como las demás (el gráfico del mercado en la bienvenida: antes salía en el visor
    a pantalla completa, encima de todo). El alto sigue la proporción de la imagen."""
    ANCHO = 560

    def __init__(self, titulo: str):
        super().__init__(self.ANCHO, 400)
        self.cabecera(titulo)
        self.imagen = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.capas.addWidget(self.imagen, 1)

    def cargar(self, ruta: str) -> None:
        foto = QPixmap(ruta)
        if foto.isNull():
            return
        foto = foto.scaledToWidth(self.ANCHO - 2 * (SOMBRA + 16), Qt.TransformationMode.SmoothTransformation)
        self.imagen.setPixmap(foto)
        self.resize(self.ANCHO, foto.height() + 2 * (SOMBRA + 12) + 28 + self.capas.spacing())  # 28 = la cabecera

    def mostrar(self, ruta: str = "") -> None:
        if ruta:
            self.cargar(ruta)
        self.show()
