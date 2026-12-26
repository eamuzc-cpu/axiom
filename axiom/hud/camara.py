"""Ventana «Cámara»: el video en vivo de la cámara web, para ver lo mismo que mira AXIOM. Debajo, lo que AXIOM dijo
de la última foto. Abierta, la cámara está encendida (punto rojo); al cerrarla (clic en la X o Esc) se apaga."""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import QHBoxLayout, QLabel

from axiom.hud import estilo
from axiom.hud.ventana import Ventana

ANCHO_IMAGEN, ALTO_IMAGEN = 352, 264  # 4:3, lo de la mayoría de las cámaras web
QSS_CAMARA = f"""
QLabel#camImagen {{ background: rgba(0,0,0,90); border-radius: 10px; color: {estilo.TEXTO_3}; font-size: 9pt; }}
QLabel#camVivo {{ color: #F87171; font-size: 8.5pt; font-weight: 600; }}
QLabel#camNota {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
"""


class VentanaCamara(Ventana):
    _cuadro = pyqtSignal(bytes)  # llega desde el hilo de la cámara: Qt lo entrega en el de la ventana

    def __init__(self, camara):
        super().__init__(ANCHO_IMAGEN + 2 * 30, ALTO_IMAGEN + 200, QSS_CAMARA)
        self._camara = camara
        self._usando = False
        self.cabecera("Cámara")
        self.imagen = QLabel("Encendiendo la cámara…", objectName="camImagen")
        self.imagen.setFixedSize(ANCHO_IMAGEN, ALTO_IMAGEN)
        self.imagen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.capas.addWidget(self.imagen, 0, Qt.AlignmentFlag.AlignHCenter)
        fila = QHBoxLayout()
        self.lbl_vivo = QLabel("● en vivo", objectName="camVivo")
        fila.addWidget(self.lbl_vivo)
        fila.addStretch(1)
        fila.addWidget(QLabel("Esc o la X la apagan", objectName="venDato"))
        self.capas.addLayout(fila)
        self.lbl_nota = QLabel(objectName="camNota")
        self.lbl_nota.setWordWrap(True)
        self.lbl_nota.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.capas.addWidget(self.lbl_nota)
        self.capas.addStretch(1)
        self._cuadro.connect(self._pintar)
        camara.oyentes.append(self._cuadro.emit)

    def mostrar(self, nota: str = "") -> None:
        """Abre la ventana (y enciende la cámara). nota: lo que AXIOM dijo de la foto, o «Mirando…»."""
        self.show()
        self.raise_()
        if not self._usando:
            self._usando = True
            self.imagen.setText("Encendiendo la cámara…")
            self._camara.tomar()
        self.lbl_nota.setText(nota)
        self.lbl_nota.setVisible(bool(nota))

    def hideEvent(self, e) -> None:
        if self._usando:  # cerrada no mira nada: la cámara (y su luz) se apaga
            self._usando = False
            self._camara.soltar()
        super().hideEvent(e)

    def _pintar(self, jpeg: bytes) -> None:
        if not self._usando:
            return
        if not jpeg:  # la cámara falló
            self.imagen.setText(f"No pude abrir la cámara:\n{self._camara.error[:160]}")
            self.lbl_vivo.setText("● apagada")
            return
        cuadro = QPixmap()
        if cuadro.loadFromData(jpeg, "JPG"):
            self.lbl_vivo.setText("● en vivo")
            self.imagen.setPixmap(cuadro.scaled(self.imagen.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                Qt.TransformationMode.SmoothTransformation))
