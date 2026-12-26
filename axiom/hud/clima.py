"""Ventana del clima: ahora (temperatura, sensación, humedad, viento, UV, sol), las próximas 24 h en tramos de 3 h y
los próximos días. Fuente: wttr.in, la misma de la tarjeta de clima; la ciudad sale de Configuración (hud.ciudad)."""
import threading
import time
from datetime import date, datetime

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QVBoxLayout

from axiom.hud import estilo
from axiom.hud.clima_datos import Pronostico, nombre_dia, traer_pronostico
from axiom.hud.ventana import Ventana, linea

ANCHO, ALTO = 380, 470
FRESCO_S = 15 * 60  # wttr.in actualiza cada ~15 min: antes no vale la pena volver a pedir
_EMOJI = "font-family: 'Segoe UI Emoji';"
QSS_CLIMA = f"""
QLabel#cliIcono {{ {_EMOJI} font-size: 34pt; }}
QLabel#cliTemp {{ color: {estilo.TEXTO}; font-size: 34pt; font-weight: 300; }}
QLabel#cliDesc {{ color: {estilo.TEXTO}; font-size: 11pt; font-weight: 600; }}
QLabel#cliHora {{ color: {estilo.TEXTO_3}; font-size: 8.5pt; }}
QLabel#cliHoraIcono {{ {_EMOJI} font-size: 14pt; }}
QLabel#cliHoraTemp {{ color: {estilo.TEXTO}; font-size: 9.5pt; font-weight: 600; }}
QLabel#cliLluvia {{ color: #7DD3FC; font-size: 8pt; }}
QLabel#cliDia {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
QLabel#cliDiaIcono {{ {_EMOJI} font-size: 13pt; }}
QLabel#cliMin {{ color: {estilo.TEXTO_3}; font-size: 9.5pt; }}
QLabel#cliMax {{ color: {estilo.TEXTO}; font-size: 9.5pt; font-weight: 600; }}
"""


def _centrada(texto: str, nombre: str) -> QLabel:
    etiqueta = QLabel(texto, objectName=nombre)
    etiqueta.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return etiqueta


class VentanaClima(Ventana):
    _llego = pyqtSignal(object)  # Pronostico o la excepción

    def __init__(self, ciudad):
        """ciudad() -> la ciudad de la config en este momento (si la cambias en Configuración, se usa la nueva)."""
        super().__init__(ANCHO, ALTO, QSS_CLIMA)
        self._ciudad = ciudad
        self._ultimo: tuple[float, str] | None = None  # (instante, ciudad) del último pronóstico
        self._pidiendo = False
        self._llego.connect(self._recibir)
        self.lbl_ciudad = self.cabecera("Clima", self.boton_icono("", "Actualizar", lambda: self._cargar(True)))
        arriba = QHBoxLayout()
        self.lbl_icono = QLabel(objectName="cliIcono")
        self.lbl_temp = QLabel("—", objectName="cliTemp")
        textos = QVBoxLayout()
        textos.setSpacing(2)
        self.lbl_desc = QLabel(objectName="cliDesc")
        self.lbl_desc.setWordWrap(True)
        self.lbl_detalle = QLabel(objectName="venDato")
        self.lbl_detalle.setWordWrap(True)
        textos.addStretch(1)
        textos.addWidget(self.lbl_desc)
        textos.addWidget(self.lbl_detalle)
        textos.addStretch(1)
        arriba.addWidget(self.lbl_icono)
        arriba.addWidget(self.lbl_temp)
        arriba.addSpacing(6)
        arriba.addLayout(textos, 1)
        self.capas.addLayout(arriba)
        self.lbl_sol = QLabel(objectName="venDato")
        self.capas.addWidget(self.lbl_sol)
        self.capas.addWidget(linea())
        self.capas.addWidget(QLabel("PRÓXIMAS HORAS", objectName="venSeccion"))
        self.horas = QGridLayout()
        self.horas.setHorizontalSpacing(2)
        self.horas.setVerticalSpacing(1)
        self.capas.addLayout(self.horas)
        self.capas.addWidget(linea())
        self.capas.addWidget(QLabel("PRÓXIMOS DÍAS", objectName="venSeccion"))
        self.dias = QGridLayout()
        self.dias.setVerticalSpacing(6)
        self.dias.setColumnStretch(0, 1)
        self.capas.addLayout(self.dias)
        self.capas.addStretch(1)
        self.lbl_estado = QLabel(objectName="pie")
        self.lbl_estado.setWordWrap(True)
        self.capas.addWidget(self.lbl_estado)

    def mostrar(self) -> None:
        self._cargar()
        self.show()
        self.raise_()

    def _cargar(self, forzar: bool = False) -> None:
        ciudad = self._ciudad()
        if self._pidiendo or (not forzar and self._ultimo and self._ultimo[1] == ciudad
                              and time.monotonic() - self._ultimo[0] < FRESCO_S):
            return
        self._pidiendo = True
        self.lbl_estado.setText(f"Mirando el cielo de {ciudad}…")

        def traer() -> None:
            try:
                resultado = traer_pronostico(ciudad)
            except Exception as e:  # sin internet o wttr.in caído: se dice abajo
                resultado = e
            self._llego.emit(resultado)

        threading.Thread(target=traer, daemon=True, name="clima").start()

    def _recibir(self, resultado) -> None:
        self._pidiendo = False
        if isinstance(resultado, Exception):
            self.lbl_estado.setText(f"No pude traer el clima: {resultado}")
            return
        self.pintar(resultado)
        if resultado.guardado:  # sin red: lo guardado, y la próxima vez que la abras vuelve a intentar
            self.lbl_estado.setText(f"Sin conexión: pronóstico de las {resultado.guardado:%H:%M} del {resultado.guardado:%d/%m}")
            return
        self._ultimo = (time.monotonic(), resultado.ciudad)
        self.lbl_estado.setText(f"Actualizado a las {datetime.now():%H:%M} · wttr.in")

    def pintar(self, p: Pronostico) -> None:
        self.lbl_ciudad.setText(p.ciudad)
        self.lbl_icono.setText(p.icono)
        self.lbl_temp.setText(f"{p.temp}°")
        self.lbl_desc.setText(p.descripcion)
        self.lbl_detalle.setText(f"Sensación {p.sensacion}° · Humedad {p.humedad} %\nViento {p.viento} km/h · UV {p.uv}")
        self.lbl_sol.setText(f"🌅 {p.amanecer}    🌇 {p.atardecer}")
        for grilla in (self.horas, self.dias):
            while grilla.count():
                grilla.takeAt(0).widget().deleteLater()
        for columna, h in enumerate(p.horas):
            self.horas.addWidget(_centrada(f"{h.cuando:%H}h", "cliHora"), 0, columna)
            self.horas.addWidget(_centrada(h.icono, "cliHoraIcono"), 1, columna)
            self.horas.addWidget(_centrada(f"{h.temp}°", "cliHoraTemp"), 2, columna)
            self.horas.addWidget(_centrada(f"{h.lluvia} %" if h.lluvia >= 20 else "", "cliLluvia"), 3, columna)
        hoy = date.today()
        for fila, d in enumerate(p.dias):
            nombre = QLabel(nombre_dia(d.fecha, hoy), objectName="cliDia")
            nombre.setToolTip(d.descripcion)
            self.dias.addWidget(nombre, fila, 0)
            self.dias.addWidget(_centrada(d.icono, "cliDiaIcono"), fila, 1)
            self.dias.addWidget(QLabel(f"💧 {d.lluvia} %" if d.lluvia >= 20 else "", objectName="cliLluvia"), fila, 2)
            self.dias.addWidget(QLabel(f"{d.minima}°", objectName="cliMin"), fila, 3)
            self.dias.addWidget(QLabel(f"{d.maxima}°", objectName="cliMax"), fila, 4)
