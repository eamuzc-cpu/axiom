"""Los números de «muestra números» (axiom/numeros.py), dibujados encima de cada control. Una capa transparente por
monitor, que no recibe clics ni te quita el teclado, y que se va sola a los pocos segundos.

UI Automation da píxeles físicos y Qt dibuja en píxeles lógicos: en cada monitor se resta su esquina física y se
divide por su escala (con 150 % de escala, 300 px físicos son 200 lógicos)."""
from PyQt6.QtCore import QRect, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QPainter
from PyQt6.QtWidgets import QWidget

from axiom.hud import estilo


def monitores_fisicos() -> dict[str, tuple[int, int, int, int]]:
    """{nombre del monitor («\\\\.\\DISPLAY1»): (izq, arriba, der, abajo) en píxeles físicos}."""
    import win32api

    salida = {}
    for hmon, _hdc, _r in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(hmon)
        salida[info["Device"]] = tuple(info["Monitor"])
    return salida


def fisico_de(pantalla, fisicos: dict) -> tuple[int, int, int, int] | None:
    """El rectángulo físico de un monitor de Qt. Qt 6 los nombra «HDMI» y Win32 «\\\\.\\DISPLAY1»: se empatan por
    tamaño (lógico × escala) y, si hay dos iguales, por la posición más cercana."""
    if pantalla.name() in fisicos:
        return fisicos[pantalla.name()]
    g, escala = pantalla.geometry(), pantalla.devicePixelRatio() or 1.0
    iguales = [r for r in fisicos.values()
               if abs((r[2] - r[0]) / escala - g.width()) <= 2 and abs((r[3] - r[1]) / escala - g.height()) <= 2]
    if not iguales:
        return None
    return min(iguales, key=lambda r: abs(r[0] - g.x() * escala) + abs(r[1] - g.y() * escala))


def a_logico(caja, fisico, escala: float) -> tuple[int, int, int, int]:
    """Caja física -> (x, y, ancho, alto) lógicos dentro de ese monitor."""
    izq, arriba = fisico[0], fisico[1]
    x0, y0, x1, y1 = caja
    return (round((x0 - izq) / escala), round((y0 - arriba) / escala), round((x1 - x0) / escala),
            round((y1 - y0) / escala))


class CapaMarcas(QWidget):
    def __init__(self, pantalla, fisico):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setGeometry(pantalla.geometry())
        self.fisico, self.escala = fisico, pantalla.devicePixelRatio() or 1.0
        self.marcas: list[tuple[int, tuple]] = []

    def poner(self, marcas: list[dict]) -> bool:
        izq, arriba, der, abajo = self.fisico
        self.marcas = [(m["n"], a_logico(m["caja"], self.fisico, self.escala)) for m in marcas
                       if izq <= (m["caja"][0] + m["caja"][2]) / 2 < der and arriba <= (m["caja"][1] + m["caja"][3]) / 2 < abajo]
        self.update()
        return bool(self.marcas)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        for n, (x, y, ancho, alto) in self.marcas:
            p.setPen(QColor(103, 232, 249, 200))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(x, y, ancho, alto, 4, 4)
            texto = str(n)
            caja = QRect(x - 6, y - 10, 14 + 8 * len(texto), 20)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(11, 13, 17, 235))
            p.drawRoundedRect(caja, 6, 6)
            p.setPen(QColor(estilo.TEXTO))
            p.drawText(caja, Qt.AlignmentFlag.AlignCenter, texto)


class Marcas:
    """Una capa por monitor; mostrar([]) las esconde."""

    def __init__(self, qt):
        self.qt = qt
        self.capas: list[CapaMarcas] = []
        self.reloj = QTimer(singleShot=True, timeout=self.ocultar)

    def mostrar(self, marcas: list[dict], dura_s: float = 45) -> None:
        self.ocultar()
        if not marcas:
            return
        fisicos = monitores_fisicos()
        for pantalla in self.qt.screens():
            fisico = fisico_de(pantalla, fisicos)
            if fisico is None:
                continue
            capa = CapaMarcas(pantalla, fisico)
            if capa.poner(marcas):
                capa.show()
                self.capas.append(capa)
            else:
                capa.deleteLater()
        self.reloj.start(int(dura_s * 1000))

    def ocultar(self) -> None:
        for capa in self.capas:
            capa.hide()
            capa.deleteLater()
        self.capas = []
