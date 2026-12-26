"""Orbe flotante: el estado de AXIOM de un vistazo.

  núcleo   = color del cerebro activo (verde local, azul Gemini, coral Claude)
  anillo   = qué está pasando:
     reposo         respira lento
     escuchando     ondas cian que crecen con tu voz (nivel real del micrófono)
     transcribiendo anillo punteado girando
     pensando       arco girando con el color del cerebro
     hablando       ondas que laten
     confirmando    anillo ámbar pulsando + punto de aviso
     pausado        gris, quieto

Dos estilos (Configuración > General > Orbe):
  partículas (por defecto): un enjambre de cientos de puntos de luz que forman la esfera y se
             mueven según el estado (motor en enjambre.py); aparece armándose y se desvanece al ocultarlo.
  clásico:   la esfera de vidrio dibujada, con los anillos de arriba.

La ventana mide más que la esfera para que halos, ondas y partículas no se corten (v1
recortaba el anillo con la máscara circular). Los píxeles transparentes no
capturan clics en Windows."""
import math
import random
import time

import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QBrush, QColor, QConicalGradient, QPainter, QPen, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QWidget

from axiom.hud import estilo
from axiom.hud.componentes import SoltarArchivos
from axiom.hud.enjambre import DURACION, GUINO_CADA, PARAMETROS, Enjambre, envolvente, fuerza_reaccion, guino_permitido

LADO = 160  # ventana (112 con el orbe clásico; las partículas que salen a orbitar necesitan más)
RADIO = 26  # esfera clásica
RADIO_PARTICULAS = 30
DIAMETROS = (2.6, 3.6, 4.8, 6.2)  # px del punto de luz según profundidad: lo de atrás, más chico
TINTE_FASE = {"escuchando": estilo.ESCUCHA, "transcribiendo": estilo.ESCUCHA, "confirmando": estilo.ALERTA,
              "error": estilo.ERROR, "pausa": estilo.PAUSA}
# El color sigue diciendo qué cerebro piensa: el modo solo lo entibia o lo enfría un poco.
TINTE_MODO = {"axi": (estilo.CALIDO, 0.12), "axiom": (estilo.FRIO, 0.10)}
COLOR_REACCION = {"saludo": estilo.CALIDO, "respirar": estilo.CALMA, "axi": estilo.CALIDO, "axiom": estilo.FRIO,
                  "humor_sube": estilo.ALEGRE, "gusto": estilo.CARINO, "alegre": estilo.ALEGRE,
                  "empatico": estilo.CALIDO}  # error ya tiene su rojo; éxito y saltito solo brillan


def pintar_orbe(p: QPainter, centro: QPointF, radio: float, nucleo: QColor, anillo: QColor | None = None,
                brillo: float = 0.0, escala_nucleo: float = 1.0) -> None:
    """Esfera de vidrio oscuro con núcleo luminoso. La usan el orbe y el ícono de la bandeja."""
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    halo = QRadialGradient(centro, radio * 1.75)
    c = QColor(anillo or nucleo)
    c.setAlpha(int(45 + 70 * brillo))
    halo.setColorAt(0.45, c)
    c.setAlpha(0)
    halo.setColorAt(1.0, c)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(halo))
    p.drawEllipse(centro, radio * 1.75, radio * 1.75)

    vidrio = QRadialGradient(QPointF(centro.x() - radio * 0.35, centro.y() - radio * 0.4), radio * 1.5)
    vidrio.setColorAt(0.0, QColor(38, 44, 56))
    vidrio.setColorAt(0.7, QColor(14, 16, 21))
    vidrio.setColorAt(1.0, QColor(8, 9, 12))
    p.setBrush(QBrush(vidrio))
    p.drawEllipse(centro, radio, radio)
    p.setPen(QPen(QColor(255, 255, 255, 30), 1.0))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(centro, radio - 0.5, radio - 0.5)

    r_nucleo = radio * 0.42 * escala_nucleo
    luz = QRadialGradient(centro, r_nucleo * 1.6)
    n = QColor(nucleo)
    luz.setColorAt(0.0, n.lighter(135))
    n.setAlpha(150)
    luz.setColorAt(0.35, n)
    n.setAlpha(0)
    luz.setColorAt(1.0, n)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QBrush(luz))
    p.drawEllipse(centro, r_nucleo * 1.6, r_nucleo * 1.6)
    p.setBrush(nucleo.lighter(150))
    p.drawEllipse(centro, r_nucleo * 0.32, r_nucleo * 0.32)

    reflejo = QColor(255, 255, 255, 26)
    p.setBrush(reflejo)
    p.drawEllipse(QRectF(centro.x() - radio * 0.55, centro.y() - radio * 0.78, radio * 0.7, radio * 0.38))


def _mezcla(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


class Orbe(SoltarArchivos, QWidget):
    clic = pyqtSignal()
    clic_derecho = pyqtSignal()
    movido = pyqtSignal(int, int)
    archivos = pyqtSignal(list)  # archivos soltados encima: van al chat para leerlos o resumirlos

    def __init__(self, nivel_microfono=lambda: 0.0, nivel_voz=lambda: 0.0, ajustes: dict | None = None):
        super().__init__()
        self.setFixedSize(LADO, LADO)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)  # las partículas se apartan del puntero
        self.setAcceptDrops(True)
        self._nivel_microfono = nivel_microfono
        self._nivel_voz = nivel_voz
        self.fase = "reposo"
        self.cerebro = "claude"
        self.pausado = False
        self._error_hasta = 0.0
        self._nivel = 0.0
        self._voz = 0.0
        self._t0 = time.monotonic()
        self._ultimo = self._t0
        self._presion = None
        self._agarre = None
        self._raton: QPointF | None = None
        self._tinte = QColor(estilo.ESCUCHA)
        self._sprites: dict = {}
        self._modo, self._humor = "neutro", 5  # personalidad (evento «personalidad» del núcleo)
        self._reacciona, self._intensidad = True, 6.0  # hud.reacciones / hud.intensidad_reacciones
        self._reaccion: tuple[str, float, float] | None = None  # (tipo, inicio, fuerza)
        self._guino_en = time.monotonic() + random.uniform(*GUINO_CADA)
        self.enjambre: Enjambre | None = None
        self.configurar(ajustes or {})
        self._ocultar = QTimer(self, singleShot=True, timeout=self.hide)
        self._reloj = QTimer(self)
        self._reloj.timeout.connect(self.update)
        self._reloj.start(16)

    def configurar(self, ajustes: dict) -> None:
        """hud.orbe: particulas | clasico; hud.particulas: cuántas (medido: 600 = 1,6 ms por cuadro)."""
        n = int(ajustes.get("particulas", 600))
        if ajustes.get("orbe", "particulas") == "clasico":
            self.enjambre = None
        elif self.enjambre is None or self.enjambre.n != n:
            self.enjambre = Enjambre(n)  # nace disperso y se arma volando
        self._reacciona = bool(ajustes.get("reacciones", True))
        self._intensidad = float(ajustes.get("intensidad_reacciones", 6))
        self.set_temperamento(self._modo, self._humor)
        self.update()

    @property
    def modo_visible(self) -> str:
        """Con las reacciones apagadas, el orbe vuelve a ser el de siempre."""
        return self._modo if self._reacciona and self._intensidad > 0 else "neutro"

    def set_temperamento(self, modo: str, humor: int) -> None:
        self._modo, self._humor = modo, int(humor)
        if self.enjambre:
            self.enjambre.set_temperamento(self.modo_visible, self._humor)

    def reaccionar(self, tipo: str, fuerza: float = 1.0) -> None:
        """Lo que acaba de pasar (saludo, break, gusto, broma…): un gesto breve encima del estado."""
        if tipo not in DURACION or self.modo_visible == "neutro":
            return
        f = fuerza_reaccion(fuerza, self._intensidad, self._modo)
        if f > 0:
            self._reaccion = (tipo, time.monotonic(), f)

    def _reaccion_actual(self, ahora: float) -> tuple[str, float, float] | None:
        """(tipo, edad, fuerza) mientras dura; después, None."""
        if self._reaccion is None:
            return None
        tipo, inicio, fuerza = self._reaccion
        if ahora - inicio >= DURACION[tipo]:
            self._reaccion = None
            return None
        return tipo, ahora - inicio, fuerza

    def _guinar_si_toca(self, ahora: float, fase: str) -> None:
        """Saltito espontáneo cada 40-90 s: solo en modo Axi, en reposo y con humor >= 6."""
        if not guino_permitido(self.modo_visible, self._humor, fase, self._reaccion is not None):
            self._guino_en = max(self._guino_en, ahora + 10)  # recién vuelto a reposo: espera un rato
        elif ahora >= self._guino_en:
            self.reaccionar("guino", 0.6)
            self._guino_en = ahora + random.uniform(*GUINO_CADA)

    def _color_base(self, cerebro: QColor) -> QColor:
        tinte = TINTE_MODO.get(self.modo_visible)
        return _mezcla(cerebro, tinte[0], tinte[1]) if tinte else QColor(cerebro)

    # ---------- aparecer / desvanecer (ocultar orbe) ----------

    def aparecer(self) -> None:
        self._ocultar.stop()
        self.show()
        self.raise_()
        if self.enjambre:
            self.enjambre.aparecer()

    def desvanecer_y_ocultar(self) -> None:
        if self.enjambre:
            self.enjambre.desvanecer()
            self._ocultar.start(700)  # se apaga hacia afuera y recién ahí se esconde la ventana
        else:
            self.hide()

    def showEvent(self, _e) -> None:
        self._ultimo = time.monotonic()
        self._reloj.start()

    def hideEvent(self, _e) -> None:
        self._reloj.stop()  # oculto no gasta CPU

    # ---------- estado ----------

    def set_fase(self, fase: str) -> None:
        self.fase = fase
        self._reloj.setInterval(33 if fase == "reposo" else 16)  # en reposo basta media frecuencia

    def set_cerebro(self, nombre: str) -> None:
        self.cerebro = nombre

    def set_pausado(self, pausado: bool) -> None:
        self.pausado = pausado

    def destello_error(self) -> None:
        self._error_hasta = time.monotonic() + 1.4
        if self.enjambre:
            self.enjambre.estallar()
        self.reaccionar("error")  # el temblor; el rojo y el estallido salen igual con las reacciones apagadas

    # ---------- dibujo ----------

    def paintEvent(self, _evento) -> None:
        t = time.monotonic() - self._t0
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        centro = QPointF(LADO / 2, LADO / 2)
        ahora = time.monotonic()
        cerebro = self._color_base(estilo.color_cerebro(self.cerebro))
        nucleo = estilo.PAUSA if self.pausado else cerebro
        fase = "error" if ahora < self._error_hasta else self.fase
        respiro = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 3.6)
        if fase == "escuchando":
            self._nivel += (min(1.0, self._nivel_microfono() * 9) - self._nivel) * 0.35  # suavizado
        self._reaccion_actual(ahora)  # suelta la que ya terminó antes de decidir un saltito
        self._guinar_si_toca(ahora, "pausa" if self.pausado else fase)
        reaccion = self._reaccion_actual(ahora)

        if self.enjambre:
            self._pintar_enjambre(p, t, "pausa" if self.pausado and fase == "reposo" else fase, cerebro, reaccion)
        elif fase == "escuchando":
            for k in range(2):  # ondas tipo sonar, desfasadas
                fr = ((t * 0.9) + k * 0.5) % 1.0
                self._anillo(p, centro, RADIO + 4 + fr * 26, estilo.ESCUCHA, int(150 * (1 - fr)), 1.4)
            self._anillo(p, centro, RADIO + 4 + self._nivel * 12, estilo.ESCUCHA, 230, 2.2)
            pintar_orbe(p, centro, RADIO, nucleo, estilo.ESCUCHA, 0.6 + 0.4 * self._nivel)
        elif fase == "transcribiendo":
            pintar_orbe(p, centro, RADIO, nucleo, estilo.ESCUCHA, 0.4)
            pluma = QPen(estilo.ESCUCHA, 2.0, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.RoundCap)
            pluma.setDashPattern([1.5, 3.5])
            p.save()
            p.translate(centro)
            p.rotate(t * 180)
            p.setPen(pluma)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(0, 0), RADIO + 5, RADIO + 5)
            p.restore()
        elif fase == "pensando":
            pintar_orbe(p, centro, RADIO, nucleo, None, 0.35 + 0.25 * respiro)
            arco = QConicalGradient(centro, -t * 300)
            c = QColor(nucleo)
            arco.setColorAt(0.0, c)
            c.setAlpha(0)
            arco.setColorAt(0.32, c)
            arco.setColorAt(1.0, c)
            p.setPen(QPen(QBrush(arco), 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(centro, RADIO + 5, RADIO + 5)
        elif fase == "hablando":
            voz = 0.5 + 0.25 * math.sin(t * 11) + 0.25 * math.sin(t * 17.3)  # latido parecido al habla
            for k in range(2):
                self._anillo(p, centro, RADIO + 4 + (k + 1) * 5 * voz, nucleo, int(170 - 70 * k), 1.6)
            pintar_orbe(p, centro, RADIO, nucleo, None, 0.5 + 0.3 * voz, 1.0 + 0.12 * voz)
        elif fase == "confirmando":
            pulso = 0.5 + 0.5 * math.sin(t * 2 * math.pi / 1.1)
            pintar_orbe(p, centro, RADIO, nucleo, estilo.ALERTA, 0.5 + 0.5 * pulso)
            self._anillo(p, centro, RADIO + 5, estilo.ALERTA, int(140 + 115 * pulso), 2.4)
            p.setPen(QPen(QColor(14, 16, 21), 2))
            p.setBrush(estilo.ALERTA)
            p.drawEllipse(QPointF(centro.x() + RADIO * 0.72, centro.y() - RADIO * 0.72), 5.5, 5.5)
        elif fase == "error":
            pintar_orbe(p, centro, RADIO, nucleo, estilo.ERROR, 0.9)
            self._anillo(p, centro, RADIO + 5, estilo.ERROR, 220, 2.4)
        elif self.pausado:
            pintar_orbe(p, centro, RADIO, nucleo, estilo.PAUSA, 0.0)
            pluma = QPen(estilo.PAUSA, 1.4, Qt.PenStyle.DashLine)
            p.setPen(pluma)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(centro, RADIO + 5, RADIO + 5)
        else:  # reposo
            pintar_orbe(p, centro, RADIO, nucleo, None, 0.15 + 0.3 * respiro, 0.92 + 0.08 * respiro)
            self._anillo(p, centro, RADIO + 4, nucleo, int(40 + 50 * respiro), 1.0)
        if reaccion and not self.enjambre:  # esfera clásica: la reacción es un anillo que se abre y se apaga
            tipo, edad, fuerza = reaccion
            e = min(1.0, fuerza * envolvente(tipo, edad))
            if tipo == "respirar":
                e *= 0.5 - 0.5 * math.cos(2 * math.pi * edad / 4.0)
            self._anillo(p, centro, RADIO + 7 + 8 * e, COLOR_REACCION.get(tipo, nucleo), int(210 * e), 2.0)

    def _pintar_enjambre(self, p: QPainter, t: float, fase: str, cerebro: QColor,
                         reaccion: tuple[str, float, float] | None = None) -> None:
        ahora = time.monotonic()
        dt = min(0.05, ahora - self._ultimo)
        self._ultimo = ahora
        self._voz += (min(1.0, self._nivel_voz() * 5) - self._voz) * 0.3
        raton = (self._raton.x(), self._raton.y()) if self._raton is not None and self._agarre is None else None
        fase_enjambre = fase if fase in PARAMETROS else "reposo"
        x, y, prof, alfa = self.enjambre.paso(dt, t, fase_enjambre, (LADO / 2, LADO / 2), RADIO_PARTICULAS,
                                              self._nivel, self._voz, raton, reaccion)
        if self.enjambre.apagado:
            return
        # Color en capas: el del cerebro (ya entibiado o enfriado por el modo), teñido hacia el del estado
        # (cian escuchando, ámbar confirmando, rojo error...) y, encima, el destello de la reacción.
        objetivo = TINTE_FASE.get(fase_enjambre)
        if objetivo is not None:
            self._tinte = _mezcla(self._tinte, objetivo, min(1.0, 4 * dt))
        color = _mezcla(cerebro, self._tinte, self.enjambre.prm["tinte"])
        luz = QColor(cerebro)
        e = 0.0
        if reaccion:
            tipo, edad, fuerza = reaccion
            e = min(1.0, fuerza * envolvente(tipo, edad))
            if tipo in COLOR_REACCION:
                # El color de la reacción va a la luz de adentro: mezclado en las partículas, un cálido sobre el azul
                # de Gemini se veía gris (complementarios en RGB se apagan) y se confundía con la pausa.
                color = _mezcla(color, COLOR_REACCION[tipo], 0.15 * e)
                luz = _mezcla(cerebro, COLOR_REACCION[tipo], e)

        centro = QPointF(LADO / 2, LADO / 2)
        brillo = 0.32 * self.enjambre.prm["brillo"] * self.enjambre.visibilidad * (1 + 0.9 * e)
        halo = QRadialGradient(centro, RADIO_PARTICULAS * 0.95)  # núcleo: luz suave detrás del enjambre
        c = QColor(luz)
        c.setAlphaF(min(1.0, brillo))
        halo.setColorAt(0.0, c)
        c.setAlpha(0)
        halo.setColorAt(1.0, c)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(centro, RADIO_PARTICULAS * 0.95, RADIO_PARTICULAS * 0.95)

        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)  # la luz se suma: juntas brillan más
        sprites = self._sprites_de(color)
        tamano = np.minimum(len(DIAMETROS) - 1, (prof * len(DIAMETROS)).astype(int))
        for xi, yi, ti, ai in zip(x.tolist(), y.tolist(), tamano.tolist(), alfa.tolist()):
            if ai < 0.02:
                continue
            p.setOpacity(ai)
            mitad = DIAMETROS[ti] / 2
            p.drawPixmap(QPointF(xi - mitad, yi - mitad), sprites[ti])
        p.setOpacity(1.0)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)

    def _sprites_de(self, color: QColor) -> list[QPixmap]:
        """Puntos de luz (centro blanco, borde del color) en 4 tamaños; se preparan una vez por color."""
        dpr = self.devicePixelRatioF()
        clave = (color.red() // 12, color.green() // 12, color.blue() // 12, dpr)  # pocos colores: la caché no crece
        if clave not in self._sprites:
            if len(self._sprites) > 64:
                self._sprites.clear()
            lista = []
            for d in DIAMETROS:
                lado = max(2, math.ceil(d * dpr))
                px = QPixmap(lado, lado)
                px.fill(QColor(0, 0, 0, 0))
                q = QPainter(px)
                q.setRenderHint(QPainter.RenderHint.Antialiasing)
                g = QRadialGradient(QPointF(lado / 2, lado / 2), lado / 2)
                g.setColorAt(0.0, QColor(255, 255, 255))
                c = QColor(color)
                c.setAlpha(242)
                g.setColorAt(0.28, c)
                c.setAlpha(0)
                g.setColorAt(1.0, c)
                q.setPen(Qt.PenStyle.NoPen)
                q.setBrush(QBrush(g))
                q.drawEllipse(QRectF(0, 0, lado, lado))
                q.end()
                px.setDevicePixelRatio(dpr)
                lista.append(px)
            self._sprites[clave] = lista
        return self._sprites[clave]

    @staticmethod
    def _anillo(p: QPainter, centro: QPointF, radio: float, color: QColor, alfa: int, grosor: float) -> None:
        c = QColor(color)
        c.setAlpha(max(0, min(255, alfa)))
        p.setPen(QPen(c, grosor))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(centro, radio, radio)

    # ---------- ratón: clic abre/cierra, arrastre mueve ----------

    def _en_esfera(self, pos) -> bool:
        return math.hypot(pos.x() - LADO / 2, pos.y() - LADO / 2) <= RADIO + 8

    def mousePressEvent(self, e) -> None:
        if not self._en_esfera(e.position()):
            e.ignore()
            return
        if e.button() == Qt.MouseButton.RightButton:
            self.clic_derecho.emit()
            return
        self._presion = e.globalPosition().toPoint()
        self._agarre = self._presion - self.pos()

    def mouseMoveEvent(self, e) -> None:
        self._raton = e.position()
        if self._agarre is not None:
            self.move(e.globalPosition().toPoint() - self._agarre)

    def leaveEvent(self, _e) -> None:
        self._raton = None

    def mouseReleaseEvent(self, e) -> None:
        if self._presion is None:
            return
        if (e.globalPosition().toPoint() - self._presion).manhattanLength() < 5:
            self.clic.emit()
        else:
            self.movido.emit(self.x(), self.y())
        self._presion = self._agarre = None
