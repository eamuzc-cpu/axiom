"""Widgets de escritorio de AXIOM (el reemplazo de Rainmeter): un reloj digital y la velocidad de internet en vivo.

Viven pegados al fondo de pantalla: sin marco, fondo transparente, siempre debajo de las ventanas y sin desaparecer con
Win+D (su dueño es el escritorio, Progman, como los gadgets de Windows). Arrancan con AXIOM, que arranca con la sesión.
  - arrastrar = mover · rueda o la esquina de abajo a la derecha = tamaño · clic derecho = menú (bloquear, ocultar…)
  - dónde quedó cada uno, su tamaño y si está visible: data/hud.json (clave «escritorio»)
  - probar sin AXIOM: .venv\\Scripts\\python.exe -m axiom.hud.escritorio"""
import collections
import sys
from datetime import datetime

from PyQt6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (QAction, QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen,
                         QRadialGradient)
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

CIAN, AMBAR = QColor(103, 232, 249), QColor(251, 191, 36)
BLANCO, TENUE, FONDO = QColor(236, 254, 255), QColor(203, 213, 225), QColor(14, 16, 21)
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
VIRTUALES = ("loopback", "vethernet", "tailscale", "vmware", "virtualbox", "hyper-v", "docker", "wsl", "zerotier",
             "vpn", "pseudo")  # lo que no es tu conexión a internet (Tailscale va por el mismo Wi-Fi: contaría doble)
MUESTRAS = 90  # segundos de historia en el gráfico


def fuente(familia: str, px: float, espacio: float = 0.0) -> QFont:
    f = QFont(familia)
    f.setPixelSize(max(1, round(px)))
    if espacio:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, espacio)
    return f


def dia_y_fecha(ahora: datetime) -> tuple[str, str]:
    return DIAS[ahora.weekday()], f"{ahora.day} {MESES[ahora.month - 1]}"


def velocidad(bytes_s: float, bits: bool = True) -> tuple[str, str]:
    """(número, unidad) a la chilena: 48,2 Mb/s · 850 kb/s · 3,1 MB/s."""
    if bits:
        valor, chica, grande = bytes_s * 8 / 1000, "kb/s", "Mb/s"
    else:
        valor, chica, grande = bytes_s / 1024, "KB/s", "MB/s"
    if valor < 1000:
        return f"{valor:.0f}", chica
    valor /= 1000 if bits else 1024
    return (f"{valor:.0f}" if valor >= 100 else f"{valor:.1f}".replace(".", ",")), grande


def es_conexion_real(nombre: str) -> bool:
    return not any(v in nombre.lower() for v in VIRTUALES)


def contadores() -> tuple[int, int, str]:
    """(bytes recibidos, bytes enviados, nombre de la conexión) sumando solo las interfaces reales encendidas."""
    import psutil

    estados = psutil.net_if_stats()
    reales = {n: c for n, c in psutil.net_io_counters(pernic=True).items()
              if es_conexion_real(n) and getattr(estados.get(n), "isup", False)}
    activa = max(reales, key=lambda n: reales[n].bytes_recv, default="sin conexión")
    return sum(c.bytes_recv for c in reales.values()), sum(c.bytes_sent for c in reales.values()), activa


def _texto_con_brillo(p: QPainter, ruta: QPainterPath, brillo: QColor, relleno, sombra: float = 5.0) -> None:
    """Sombra suave (se lee sobre fondos claros; más fina en el texto chico), halo del color y el relleno encima."""
    if sombra:
        p.save()
        p.translate(0, sombra / 2)
        p.strokePath(ruta, QPen(QColor(0, 0, 0, 70 if sombra >= 4 else 45), sombra, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.restore()
    for ancho, alfa in ((14, 14), (8, 26), (4, 52)):
        c = QColor(brillo)
        c.setAlpha(alfa)
        p.strokePath(ruta, QPen(c, ancho, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.fillPath(ruta, relleno)


class WidgetEscritorio(QWidget):
    """Lo común: transparente, al fondo, se arrastra, cambia de tamaño y recuerda dónde quedó."""
    BASE = (300, 150)
    ESCALAS = (0.5, 3.0)

    def __init__(self, clave: str, estado, defecto: tuple[int, int]):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnBottomHint | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.clave, self._estado = clave, estado
        guardado = (estado.leer().get("escritorio") or {}).get(clave) or {}
        self.escala = min(max(float(guardado.get("escala", 1.0)), self.ESCALAS[0]), self.ESCALAS[1])
        self.bloqueado = bool(guardado.get("bloqueado", False))
        self.visible_guardado = bool(guardado.get("visible", True))
        self.extra = guardado  # lo propio de cada widget (p. ej. la unidad de la red)
        self._ajustar_tamano()
        x, y = guardado.get("x"), guardado.get("y")
        self._lugar = (int(x), int(y)) if x is not None and y is not None else None  # donde lo dejaste
        self.move(*(self._lugar if self._lugar and QApplication.screenAt(QPoint(self._lugar[0] + 20, self._lugar[1] + 20))
                    else defecto))
        self._arrastre: QPoint | None = None
        self._redimension: tuple[QPoint, float] | None = None
        self._encima = False
        # Fijo donde lo dejaste: al iniciar sesión la pantalla aún no está lista (salía en el lugar por defecto) y un
        # juego que cambia la resolución hace que Windows lo corra. Cada 3 s vuelve a su lugar si algo lo movió.
        self._guardia = QTimer(self)
        self._guardia.timeout.connect(self.volver_a_su_lugar)
        self._guardia.start(3000)

    def volver_a_su_lugar(self) -> None:
        if self._lugar is None or self._arrastre is not None or self._redimension is not None:
            return
        if self.pos() != QPoint(*self._lugar) and QApplication.screenAt(QPoint(self._lugar[0] + 20, self._lugar[1] + 20)):
            self.move(*self._lugar)

    # ---------- tamaño, posición y persistencia ----------

    def _ajustar_tamano(self) -> None:
        self.setFixedSize(round(self.BASE[0] * self.escala), round(self.BASE[1] * self.escala))

    def escalar(self, factor: float) -> None:
        self.escala = min(max(self.escala * factor, self.ESCALAS[0]), self.ESCALAS[1])
        self._ajustar_tamano()
        self.update()
        self.guardar()

    def guardar(self, **mas) -> None:
        self._lugar = (self.x(), self.y())
        todos = self._estado.leer().get("escritorio") or {}
        todos[self.clave] = {**todos.get(self.clave, {}), "x": self.x(), "y": self.y(), "escala": round(self.escala, 3),
                             "bloqueado": self.bloqueado, "visible": self.isVisible() or self.visible_guardado, **mas}
        self._estado.guardar(escritorio=todos)

    def poner_visible(self, visible: bool) -> None:
        self.visible_guardado = visible
        self.setVisible(visible)
        self.guardar(visible=visible)

    # ---------- siempre en el fondo de pantalla ----------

    def showEvent(self, evento) -> None:
        super().showEvent(evento)
        QTimer.singleShot(0, self._pegar_al_escritorio)

    def _pegar_al_escritorio(self) -> None:
        if sys.platform != "win32":
            return
        import ctypes

        u32 = ctypes.windll.user32
        hwnd = int(self.winId())
        progman = u32.FindWindowW("Progman", None)
        if progman:  # dueño = el escritorio: Win+D ya no lo esconde (como los gadgets de Windows)
            u32.SetWindowLongPtrW(hwnd, -8, progman)  # GWLP_HWNDPARENT
        self._al_fondo()

    def _al_fondo(self) -> None:
        if sys.platform == "win32":
            import ctypes

            # HWND_BOTTOM, sin mover, sin cambiar tamaño y sin activarse
            ctypes.windll.user32.SetWindowPos(int(self.winId()), 1, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0010)

    def changeEvent(self, evento) -> None:
        super().changeEvent(evento)
        if evento.type() == evento.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self._al_fondo)  # un clic no lo sube sobre tus ventanas

    # ---------- ratón ----------

    def _en_esquina(self, pos: QPoint) -> bool:
        lado = 22 * self.escala
        return pos.x() >= self.width() - lado and pos.y() >= self.height() - lado

    def mousePressEvent(self, e) -> None:
        if e.button() != Qt.MouseButton.LeftButton or self.bloqueado:
            return
        punto = e.position().toPoint()
        if self._en_esquina(punto):
            self._redimension = (e.globalPosition().toPoint(), self.escala)
        else:
            self._arrastre = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e) -> None:
        punto = e.position().toPoint()
        if self._arrastre is not None:
            self.move(e.globalPosition().toPoint() - self._arrastre)
        elif self._redimension is not None:
            inicio, escala = self._redimension
            avance = (e.globalPosition().toPoint() - inicio).x() / self.BASE[0]
            self.escala = min(max(escala + avance, self.ESCALAS[0]), self.ESCALAS[1])
            self._ajustar_tamano()
            self.update()
        elif not self.bloqueado:
            forma = Qt.CursorShape.SizeFDiagCursor if self._en_esquina(punto) else Qt.CursorShape.SizeAllCursor
            self.setCursor(forma)

    def mouseReleaseEvent(self, _e) -> None:
        if self._arrastre is not None or self._redimension is not None:
            self._arrastre = self._redimension = None
            self.guardar()
            self._al_fondo()

    def wheelEvent(self, e) -> None:
        if not self.bloqueado:
            self.escalar(1.08 if e.angleDelta().y() > 0 else 1 / 1.08)

    def enterEvent(self, _e) -> None:
        self._encima = True
        self.update()

    def leaveEvent(self, _e) -> None:
        self._encima = False
        self.unsetCursor()
        self.update()

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        menu.addAction("Más grande", lambda: self.escalar(1.15))
        menu.addAction("Más chico", lambda: self.escalar(1 / 1.15))
        menu.addAction("Tamaño original", lambda: self.escalar(1 / self.escala))
        menu.addSeparator()
        bloquear = QAction("Bloquear posición y tamaño", menu, checkable=True)
        bloquear.setChecked(self.bloqueado)
        bloquear.triggered.connect(self._bloquear)
        menu.addAction(bloquear)
        self.agregar_al_menu(menu)
        menu.addSeparator()
        menu.addAction("Ocultar (vuelve desde la bandeja de AXIOM)", lambda: self.poner_visible(False))
        menu.exec(e.globalPos())

    def _bloquear(self, si: bool) -> None:
        self.bloqueado = si
        self.unsetCursor()
        self.guardar()
        self.update()

    def agregar_al_menu(self, menu: QMenu) -> None:
        """Opciones propias de cada widget."""

    # ---------- dibujo ----------

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.scale(self.escala, self.escala)
        self.pintar(p)
        if self._encima and not self.bloqueado:  # al pasar el mouse: el contorno y la esquina para el tamaño
            w, h = self.BASE
            p.setPen(QPen(QColor(103, 232, 249, 70), 1, Qt.PenStyle.DashLine))
            p.setBrush(QColor(0, 0, 0, 1))  # casi invisible, pero recibe el mouse en todo el rectángulo
            p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 12, 12)
            p.setPen(QPen(QColor(103, 232, 249, 170), 2, cap=Qt.PenCapStyle.RoundCap))
            for d in (6, 11, 16):
                p.drawLine(QPointF(w - 4, h - 4 - d), QPointF(w - 4 - d, h - 4))
        p.end()

    def pintar(self, p: QPainter) -> None:
        raise NotImplementedError


class RelojEscritorio(WidgetEscritorio):
    """La hora grande con brillo cian, una línea que avanza con los segundos y el día de la semana debajo."""
    BASE = (400, 190)

    def __init__(self, estado, defecto, reloj=datetime.now):
        super().__init__("reloj", estado, defecto)
        self._reloj = reloj
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tic)
        QTimer.singleShot(1000 - self._reloj().microsecond // 1000, self._empezar)  # alineado al cambio de segundo

    def _empezar(self) -> None:
        self._tic()
        self._timer.start(1000)

    def _tic(self) -> None:
        if self.isVisible():
            self.update()

    def pintar(self, p: QPainter) -> None:
        w, _h = self.BASE
        ahora = self._reloj()
        hora = f"{ahora:%H:%M}"
        letra = fuente("Bahnschrift Light SemiCondensed", 118, 1.5)
        ancho = QFontMetricsF(letra).horizontalAdvance(hora)
        x0, base = (w - ancho) / 2, 112
        ruta = QPainterPath()
        ruta.addText(x0, base, letra, hora)
        relleno = QLinearGradient(0, base - 86, 0, base)
        relleno.setColorAt(0, QColor(255, 255, 255))
        relleno.setColorAt(1, QColor(207, 250, 254))
        _texto_con_brillo(p, ruta, CIAN, relleno)

        # los segundos: una pista tenue, lo recorrido en cian y una chispa en la punta
        y, x1 = base + 18, x0 + ancho
        p.setPen(QPen(QColor(255, 255, 255, 46), 2, cap=Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x0, y), QPointF(x1, y))
        for k in range(5):  # marcas cada 15 s
            xk = x0 + (x1 - x0) * k / 4
            p.drawLine(QPointF(xk, y - 4), QPointF(xk, y + 4))
        punta = x0 + (x1 - x0) * (ahora.second / 60)
        degradado = QLinearGradient(x0, y, punta, y)
        degradado.setColorAt(0, QColor(103, 232, 249, 40))
        degradado.setColorAt(1, CIAN)
        p.setPen(QPen(degradado, 2.6, cap=Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x0, y), QPointF(punta, y))
        halo = QRadialGradient(QPointF(punta, y), 9)
        halo.setColorAt(0, QColor(207, 250, 254, 255))
        halo.setColorAt(0.35, QColor(103, 232, 249, 160))
        halo.setColorAt(1, QColor(103, 232, 249, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(halo)
        p.drawEllipse(QPointF(punta, y), 9, 9)

        # el día: «martes» en cian y la fecha más tenue
        dia, fecha = dia_y_fecha(ahora)
        f_dia, f_fecha = fuente("Bahnschrift SemiLight SemiCondensed", 30, 3), fuente("Bahnschrift Light SemiCondensed", 24, 2)
        a_dia, a_fecha, sep = QFontMetricsF(f_dia).horizontalAdvance(dia), QFontMetricsF(f_fecha).horizontalAdvance(fecha), 16
        xd = (w - a_dia - sep - a_fecha) / 2
        ruta_dia, ruta_fecha = QPainterPath(), QPainterPath()
        ruta_dia.addText(xd, y + 44, f_dia, dia)
        ruta_fecha.addText(xd + a_dia + sep, y + 44, f_fecha, fecha)
        _texto_con_brillo(p, ruta_dia, CIAN, QColor(165, 243, 252), sombra=2.5)
        _texto_con_brillo(p, ruta_fecha, QColor(103, 232, 249, 120), TENUE, sombra=2.5)


class RedEscritorio(WidgetEscritorio):
    """Bajada (cian) y subida (ámbar) en vivo sobre un panel de vidrio, con el gráfico de los últimos 90 s."""
    BASE = (380, 176)

    def __init__(self, estado, defecto, leer=contadores):
        super().__init__("red", estado, defecto)
        self._leer = leer
        self.bits = bool(self.extra.get("bits", True))
        self.bajada: collections.deque = collections.deque([0.0] * MUESTRAS, maxlen=MUESTRAS)
        self.subida: collections.deque = collections.deque([0.0] * MUESTRAS, maxlen=MUESTRAS)
        self.conexion = ""
        self._anterior: tuple[int, int, float] | None = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.muestrear)
        self._timer.start(1000)
        self.muestrear()

    def muestrear(self, ahora: float | None = None) -> None:
        import time

        ahora = time.monotonic() if ahora is None else ahora
        try:
            recibidos, enviados, self.conexion = self._leer()
        except Exception:  # sin psutil o sin red: queda en cero, no se cae el HUD
            return
        if self._anterior:
            r0, e0, t0 = self._anterior
            dt = max(ahora - t0, 0.2)
            self.bajada.append(max(0, recibidos - r0) / dt)
            self.subida.append(max(0, enviados - e0) / dt)
        self._anterior = (recibidos, enviados, ahora)
        if self.isVisible():
            self.update()

    def agregar_al_menu(self, menu: QMenu) -> None:
        texto = "Mostrar en MB/s (como las descargas)" if self.bits else "Mostrar en Mb/s (como tu plan de internet)"
        menu.addAction(texto, self._cambiar_unidad)

    def _cambiar_unidad(self) -> None:
        self.bits = not self.bits
        self.guardar(bits=self.bits)
        self.update()

    def pintar(self, p: QPainter) -> None:
        w, h = self.BASE
        caja = QRectF(1, 1, w - 2, h - 2)
        vidrio = QLinearGradient(0, 0, 0, h)
        vidrio.setColorAt(0, QColor(22, 26, 36, 190))
        vidrio.setColorAt(1, QColor(10, 12, 17, 175))
        p.setPen(QPen(QColor(103, 232, 249, 60), 1))
        p.setBrush(vidrio)
        p.drawRoundedRect(caja, 16, 16)
        brillo = QLinearGradient(20, 0, w - 20, 0)  # el filo de luz de arriba
        brillo.setColorAt(0, QColor(103, 232, 249, 0))
        brillo.setColorAt(0.5, QColor(103, 232, 249, 150))
        brillo.setColorAt(1, QColor(103, 232, 249, 0))
        p.setPen(QPen(brillo, 1.2))
        p.drawLine(QPointF(24, 1.5), QPointF(w - 24, 1.5))

        tope = max(max(self.bajada), max(self.subida), 1.0)
        chica = fuente("Bahnschrift SemiLight SemiCondensed", 14, 1)
        p.setFont(chica)
        p.setPen(TENUE)
        p.drawText(QRectF(18, 10, w / 2, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.conexion or "red")
        pico_n, pico_u = velocidad(tope, self.bits)
        p.drawText(QRectF(w / 2, 10, w / 2 - 18, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                   f"pico {pico_n} {pico_u}" if tope > 1 else "")

        for x, flecha, serie, color in ((18, "↓", self.bajada, CIAN), (w / 2 + 6, "↑", self.subida, AMBAR)):
            numero, unidad = velocidad(serie[-1], self.bits)
            f_num = fuente("Bahnschrift SemiBold SemiCondensed", 32)
            ruta = QPainterPath()
            ruta.addText(x + 22, 66, f_num, numero)
            flecha_ruta = QPainterPath()
            flecha_ruta.addText(x, 64, fuente("Bahnschrift SemiBold", 22), flecha)
            _texto_con_brillo(p, flecha_ruta, color, color, sombra=False)
            _texto_con_brillo(p, ruta, color, BLANCO, sombra=False)
            p.setFont(fuente("Bahnschrift SemiLight SemiCondensed", 15, 0.5))
            p.setPen(color)
            p.drawText(QPointF(x + 28 + QFontMetricsF(f_num).horizontalAdvance(numero), 66), unidad)

        area = QRectF(16, 80, w - 32, h - 94)
        p.setPen(QPen(QColor(255, 255, 255, 22), 1, Qt.PenStyle.DashLine))
        for k in range(1, 3):
            yk = area.top() + area.height() * k / 3
            p.drawLine(QPointF(area.left(), yk), QPointF(area.right(), yk))
        for serie, color in ((self.subida, AMBAR), (self.bajada, CIAN)):
            puntos = [QPointF(area.left() + area.width() * i / (MUESTRAS - 1),
                              area.bottom() - area.height() * min(v / (tope * 1.12), 1)) for i, v in enumerate(serie)]
            linea = QPainterPath(puntos[0])
            for a, b in zip(puntos, puntos[1:]):  # curva suave entre muestras
                medio = QPointF((a.x() + b.x()) / 2, (a.y() + b.y()) / 2)
                linea.quadTo(a, medio)
            linea.lineTo(puntos[-1])
            relleno = QPainterPath(linea)
            relleno.lineTo(area.right(), area.bottom())
            relleno.lineTo(area.left(), area.bottom())
            relleno.closeSubpath()
            degradado = QLinearGradient(0, area.top(), 0, area.bottom())
            arriba, abajo = QColor(color), QColor(color)
            arriba.setAlpha(85)
            abajo.setAlpha(0)
            degradado.setColorAt(0, arriba)
            degradado.setColorAt(1, abajo)
            p.fillPath(relleno, degradado)
            p.setPen(QPen(color, 1.8, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawPath(linea)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(color)
            p.drawEllipse(puntos[-1], 3, 3)


class WidgetsEscritorio:
    """Los widgets que muestra el HUD; la bandeja los prende y apaga."""

    def __init__(self, estado, qt: QApplication):
        area = qt.primaryScreen().availableGeometry()  # reloj arriba al centro; red arriba a la derecha, sobre el orbe
        self.reloj = RelojEscritorio(estado, (area.center().x() - RelojEscritorio.BASE[0] // 2, area.top() + 20))
        self.red = RedEscritorio(estado, (area.right() - RedEscritorio.BASE[0] - 32, area.top() + 24))
        self.todos = {"reloj": self.reloj, "red": self.red}
        for w in self.todos.values():
            if w.visible_guardado:
                w.show()

    def poner_visible(self, cual: str, visible: bool) -> None:
        self.todos[cual].poner_visible(visible)

    def ocultar(self) -> None:
        for w in self.todos.values():
            w.hide()


if __name__ == "__main__":  # probarlos sin abrir AXIOM
    from pathlib import Path

    from axiom.hud.estado import EstadoHud

    _qt = QApplication(sys.argv)
    _widgets = WidgetsEscritorio(EstadoHud(Path(__file__).resolve().parents[2] / "data" / "hud.json"), _qt)
    sys.exit(_qt.exec())
