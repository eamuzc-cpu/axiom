"""Ventana del calendario: el mes de lunes a domingo con tus eventos de Google Calendar y, abajo, el día elegido y los
próximos días. Mismo marco que el chat (Flotante: esquinas redondeadas, fondo oscuro translúcido, sombra).

Arriba: ‹ Mes Año ›. Clic en el mes = los 12 meses; clic en el año = una grilla de años. Se abre con la voz
(«Axi, ponme el calendario»), desde la bandeja o cuando un cerebro llama a mostrar_calendario. Los datos se leen en
un hilo aparte (calendario_datos.traer_eventos), así la ventana nunca se congela esperando a Google."""
import html
import threading
import time
from datetime import date, datetime

from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QStackedWidget,
                             QVBoxLayout, QWidget)

from axiom.google_cuenta import SinConectar
from axiom.hud import estilo
from axiom.hud.calendario_datos import (DIAS_CORTOS, MESES, Evento, mover_mes, por_dia, proximos, rango_a_traer,
                                        semanas_del_mes, titulo_dia, traer_eventos)
from axiom.hud.ventana import Ventana, marcar

ANCHO, ALTO = 372, 610  # con el margen de la sombra
FRESCO_S = 120  # un mes leído hace menos que esto no se vuelve a pedir
ACENTO = QColor("#67E8F9")
QSS_CALENDARIO = f"""
QPushButton#calTitulo {{ color: {estilo.TEXTO}; font-size: 13pt; font-weight: 600; padding: 2px 6px; border-radius: 8px; }}
QPushButton#calTitulo:hover {{ background: rgba(255,255,255,14); }}
QPushButton#calFlecha {{ color: {estilo.TEXTO_2}; font-size: 15pt; min-width: 28px; max-width: 28px; min-height: 28px;
    max-height: 28px; border-radius: 14px; padding: 0 0 3px 0; }}
QPushButton#calFlecha:hover {{ color: {estilo.TEXTO}; background: rgba(255,255,255,14); }}
QPushButton#calHoy {{ color: {estilo.TEXTO_2}; font-size: 9pt; background: rgba(255,255,255,10); border-radius: 9px;
    padding: 3px 10px; }}
QPushButton#calHoy:hover {{ color: {estilo.TEXTO}; background: rgba(255,255,255,20); }}
QLabel#calSemana {{ color: {estilo.TEXTO_3}; font-size: 8.5pt; font-weight: 600; }}
QPushButton#calOpcion {{ color: {estilo.TEXTO}; background: rgba(255,255,255,8); border-radius: 10px; padding: 11px 0;
    font-size: 10.5pt; }}
QPushButton#calOpcion:hover {{ background: rgba(255,255,255,18); }}
QPushButton#calOpcion[actual="true"] {{ background: #67E8F9; color: #0B0D11; font-weight: 600; }}
QLabel#calDia {{ color: {estilo.TEXTO_2}; font-size: 9pt; font-weight: 600; padding-top: 6px; }}
QLabel#calDiaElegido {{ color: {estilo.TEXTO}; font-size: 9.5pt; font-weight: 600; padding-top: 2px; }}
QLabel#calEvento {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
QFrame#calLinea {{ background: rgba(255,255,255,18); border: none; }}
QScrollArea {{ background: transparent; border: none; }}
"""


class Dia(QWidget):
    """Una casilla: el número (círculo de acento si es hoy, anillo si está elegido) y un punto por evento (hasta 3)."""

    elegido = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(42)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.fecha = date.today()
        self.fuera = self.hoy = self.seleccionado = self._encima = False
        self.colores: list[str] = []

    def poner(self, fecha: date, fuera: bool, hoy: bool, seleccionado: bool, colores: list[str]) -> None:
        self.fecha, self.fuera, self.hoy, self.seleccionado, self.colores = fecha, fuera, hoy, seleccionado, colores
        self.setToolTip(f"{len(colores)} evento{'s' if len(colores) != 1 else ''}" if colores else "")
        self.update()

    def enterEvent(self, _e) -> None:
        self._encima = True
        self.update()

    def leaveEvent(self, _e) -> None:
        self._encima = False
        self.update()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.elegido.emit(self.fecha)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cx, radio = self.width() / 2, 14
        circulo = QRectF(cx - radio, 2, 2 * radio, 2 * radio)
        p.setPen(Qt.PenStyle.NoPen)
        if self.hoy:
            p.setBrush(ACENTO)
            p.drawEllipse(circulo)
        elif self._encima:
            p.setBrush(QColor(255, 255, 255, 18))
            p.drawEllipse(circulo)
        if self.seleccionado and not self.hoy:
            p.setPen(QPen(ACENTO, 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(circulo.adjusted(0.7, 0.7, -0.7, -0.7))
        if self.hoy:
            color = QColor("#0B0D11")
        else:
            color = QColor(estilo.TEXTO_3 if self.fuera else estilo.TEXTO_2 if self.fecha.weekday() >= 5 else estilo.TEXTO)
        peso = QFont.Weight.DemiBold if self.hoy or self.seleccionado else QFont.Weight.Normal
        p.setFont(estilo.fuente(9.5, peso))
        p.setPen(color)
        p.drawText(circulo, Qt.AlignmentFlag.AlignCenter, str(self.fecha.day))
        colores = self.colores[:3]
        p.setPen(Qt.PenStyle.NoPen)
        for k, c in enumerate(colores):
            punto = QColor(c)
            if self.fuera:
                punto.setAlpha(110)
            p.setBrush(punto)
            p.drawEllipse(QPointF(cx - (len(colores) - 1) * 3.5 + k * 7, 37), 2.3, 2.3)
        p.end()


class VentanaCalendario(Ventana):
    _llegaron = pyqtSignal(object, object)  # (año, mes), lista de eventos o la excepción

    def __init__(self):
        super().__init__(ANCHO, ALTO, QSS_CALENDARIO)
        hoy = date.today()
        self.anio, self.mes, self.seleccion = hoy.year, hoy.month, hoy
        self._anios_desde = hoy.year - 5
        self._eventos: dict[date, list[Evento]] = {}
        self._cache: dict[tuple[int, int], tuple[float, dict]] = {}
        self._pidiendo: set[tuple[int, int]] = set()
        self._llegaron.connect(self._recibir)
        self._armar()
        self._pintar_mes()

    # ---------- armado ----------

    def _armar(self) -> None:
        raiz = self.capas
        cabecera = QHBoxLayout()
        cabecera.setSpacing(2)
        anterior, siguiente = QPushButton("‹", objectName="calFlecha"), QPushButton("›", objectName="calFlecha")
        self.btn_mes, self.btn_anio = QPushButton(objectName="calTitulo"), QPushButton(objectName="calTitulo")
        hoy = QPushButton("Hoy", objectName="calHoy")
        cerrar = QPushButton("", objectName="icono")
        cerrar.setFixedSize(28, 28)
        cerrar.setToolTip("Cerrar (Esc)")
        for boton in (anterior, self.btn_mes, self.btn_anio, siguiente, hoy, cerrar):
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
        anterior.clicked.connect(lambda: self.mover(-1))
        siguiente.clicked.connect(lambda: self.mover(1))
        self.btn_mes.clicked.connect(self._ver_meses)
        self.btn_anio.clicked.connect(self._ver_anios)
        hoy.clicked.connect(lambda: self.ir_a(date.today()))
        cerrar.clicked.connect(self.hide)
        for w in (anterior, self.btn_mes, self.btn_anio, siguiente):
            cabecera.addWidget(w)
        cabecera.addStretch(1)
        cabecera.addWidget(hoy)
        cabecera.addSpacing(4)
        cabecera.addWidget(cerrar)
        raiz.addLayout(cabecera)

        self.pila = QStackedWidget()
        self.pila.addWidget(self._pagina_mes())
        self.pila.addWidget(self._pagina_meses())
        self.pila.addWidget(self._pagina_anios())
        raiz.addWidget(self.pila)

        linea = QFrame(objectName="calLinea")
        linea.setFixedHeight(1)
        raiz.addWidget(linea)
        self.lista = QWidget()
        self.lista_capas = QVBoxLayout(self.lista)
        self.lista_capas.setContentsMargins(0, 0, 4, 0)
        self.lista_capas.setSpacing(3)
        desplazar = QScrollArea()
        desplazar.setWidgetResizable(True)
        desplazar.setWidget(self.lista)
        desplazar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        desplazar.setFrameShape(QFrame.Shape.NoFrame)
        raiz.addWidget(desplazar, 1)
        self.lbl_estado = QLabel(objectName="pie")
        self.lbl_estado.setWordWrap(True)
        raiz.addWidget(self.lbl_estado)

    def _pagina_mes(self) -> QWidget:
        w = QWidget()
        grilla = QGridLayout(w)
        grilla.setContentsMargins(0, 0, 0, 0)
        grilla.setHorizontalSpacing(0)
        grilla.setVerticalSpacing(0)
        for columna, letra in enumerate(DIAS_CORTOS):
            etiqueta = QLabel(letra, objectName="calSemana")
            etiqueta.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grilla.addWidget(etiqueta, 0, columna)
        self.dias: list[Dia] = []
        for k in range(42):
            celda = Dia()
            celda.elegido.connect(self._elegir_dia)
            grilla.addWidget(celda, k // 7 + 1, k % 7)
            self.dias.append(celda)
        return w

    def _pagina_meses(self) -> QWidget:
        w = QWidget()
        grilla = QGridLayout(w)
        grilla.setSpacing(8)
        self.botones_mes = []
        for i, nombre in enumerate(MESES):
            boton = QPushButton(nombre[:3], objectName="calOpcion")
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.clicked.connect(lambda _c, m=i + 1: self._elegir_mes(m))
            grilla.addWidget(boton, i // 3, i % 3)
            self.botones_mes.append(boton)
        return w

    def _pagina_anios(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        fila = QHBoxLayout()
        anterior, siguiente = QPushButton("‹", objectName="calFlecha"), QPushButton("›", objectName="calFlecha")
        anterior.clicked.connect(lambda: self._mover_anios(-12))
        siguiente.clicked.connect(lambda: self._mover_anios(12))
        self.lbl_anios = QLabel(objectName="calSemana")
        fila.addWidget(anterior)
        fila.addStretch(1)
        fila.addWidget(self.lbl_anios)
        fila.addStretch(1)
        fila.addWidget(siguiente)
        grilla = QGridLayout()
        grilla.setSpacing(8)
        self.botones_anio = []
        for i in range(12):
            boton = QPushButton(objectName="calOpcion")
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.clicked.connect(lambda _c, k=i: self._elegir_anio(self._anios_desde + k))
            grilla.addWidget(boton, i // 3, i % 3)
            self.botones_anio.append(boton)
        v.addLayout(fila)
        v.addLayout(grilla)
        v.addStretch(1)
        return w

    # ---------- mostrar y navegar ----------

    def mostrar(self, dia: date | None = None) -> None:
        self.ir_a(dia or date.today())
        self.show()
        self.raise_()

    def ir_a(self, dia: date) -> None:
        self.anio, self.mes, self.seleccion = dia.year, dia.month, dia
        self._cambio_de_mes()

    def mover(self, paso: int) -> None:
        self.anio, self.mes = mover_mes(self.anio, self.mes, paso)
        self._elegir_inicio_del_mes()

    def refrescar(self) -> None:
        """Después de crear, mover o borrar un evento con AXIOM: se vuelve a leer."""
        self._cache.clear()
        self._cargar(forzar=True)

    def _elegir_inicio_del_mes(self) -> None:
        hoy = date.today()
        self.seleccion = hoy if (hoy.year, hoy.month) == (self.anio, self.mes) else date(self.anio, self.mes, 1)
        self._cambio_de_mes()

    def _cambio_de_mes(self) -> None:
        self.pila.setCurrentIndex(0)
        self._eventos = self._cache.get((self.anio, self.mes), (0.0, {}))[1]
        self._pintar_mes()
        self._cargar()

    def _elegir_dia(self, dia: date) -> None:
        if (dia.year, dia.month) != (self.anio, self.mes):  # una casilla del mes anterior o siguiente: ir allá
            self.ir_a(dia)
            return
        self.seleccion = dia
        self._pintar_mes()

    def _ver_meses(self) -> None:
        if self.pila.currentIndex() == 1:  # segundo clic: vuelve al mes
            self.pila.setCurrentIndex(0)
            return
        for i, boton in enumerate(self.botones_mes):
            marcar(boton, i + 1 == self.mes)
        self.pila.setCurrentIndex(1)

    def _elegir_mes(self, mes: int) -> None:
        self.mes = mes
        self._elegir_inicio_del_mes()

    def _ver_anios(self) -> None:
        if self.pila.currentIndex() == 2:
            self.pila.setCurrentIndex(0)
            return
        self._anios_desde = self.anio - 5
        self._pintar_anios()
        self.pila.setCurrentIndex(2)

    def _mover_anios(self, paso: int) -> None:
        self._anios_desde += paso
        self._pintar_anios()

    def _elegir_anio(self, anio: int) -> None:
        self.anio = anio
        self._elegir_inicio_del_mes()

    # ---------- pintar ----------

    def _pintar_mes(self) -> None:
        self.btn_mes.setText(MESES[self.mes - 1])
        self.btn_anio.setText(str(self.anio))
        hoy = date.today()
        casillas = [dia for semana in semanas_del_mes(self.anio, self.mes) for dia in semana]
        for celda, dia in zip(self.dias, casillas):
            celda.poner(dia, dia.month != self.mes, dia == hoy, dia == self.seleccion,
                        [e.color for e in self._eventos.get(dia, [])])
        self._pintar_lista()

    def _pintar_anios(self) -> None:
        self.lbl_anios.setText(f"{self._anios_desde} – {self._anios_desde + 11}")
        for k, boton in enumerate(self.botones_anio):
            boton.setText(str(self._anios_desde + k))
            marcar(boton, self._anios_desde + k == self.anio)

    def _pintar_lista(self) -> None:
        while self.lista_capas.count():
            hijo = self.lista_capas.takeAt(0).widget()
            if hijo is not None:
                hijo.deleteLater()
        hoy = date.today()
        for dia, eventos in proximos(self._eventos, self.seleccion, 7):
            self.lista_capas.addWidget(QLabel(titulo_dia(dia, hoy), objectName="calDiaElegido" if dia == self.seleccion else "calDia"))
            if not eventos:
                self.lista_capas.addWidget(QLabel("Sin eventos.", objectName="vacio"))
            for evento in eventos:
                fila = QLabel(objectName="calEvento")
                fila.setTextFormat(Qt.TextFormat.RichText)
                fila.setWordWrap(True)
                lugar = f' <span style="color:{estilo.TEXTO_3}">· {html.escape(evento.lugar)}</span>' if evento.lugar else ""
                fila.setText(f'<span style="color:{evento.color}">●</span>&nbsp; <span style="color:{estilo.TEXTO_2}">'
                             f'{evento.hora()}</span>&nbsp; {html.escape(evento.titulo)}{lugar}')
                self.lista_capas.addWidget(fila)
        self.lista_capas.addStretch(1)

    # ---------- datos (otro hilo) ----------

    def _cargar(self, forzar: bool = False) -> None:
        clave = (self.anio, self.mes)
        guardado = self._cache.get(clave)
        if (guardado and not forzar and time.monotonic() - guardado[0] < FRESCO_S) or clave in self._pidiendo:
            return
        self._pidiendo.add(clave)
        self.lbl_estado.setText("Leyendo tu calendario…")

        def traer() -> None:
            try:
                resultado = traer_eventos(*rango_a_traer(*clave))
            except Exception as e:  # sin conexión con Google o sin internet: se dice abajo, la grilla igual sirve
                resultado = e
            self._llegaron.emit(clave, resultado)  # la señal cruza al hilo de Qt

        threading.Thread(target=traer, daemon=True, name="calendario").start()

    def _recibir(self, clave: tuple[int, int], resultado) -> None:
        self._pidiendo.discard(clave)
        if isinstance(resultado, Exception):
            self.lbl_estado.setText(str(resultado) if isinstance(resultado, SinConectar)
                                    else f"No pude leer tu calendario: {resultado}")
            return
        self._cache[clave] = (time.monotonic(), por_dia(resultado))
        if clave == (self.anio, self.mes):
            self._eventos = self._cache[clave][1]
            self._pintar_mes()
        self.lbl_estado.setText(f"Actualizado a las {datetime.now():%H:%M}")

    # ---------- teclado (Esc y el arrastre vienen de Ventana) ----------

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_PageUp):
            self.mover(-1)
        elif e.key() in (Qt.Key.Key_Right, Qt.Key.Key_PageDown):
            self.mover(1)
        else:
            super().keyPressEvent(e)
