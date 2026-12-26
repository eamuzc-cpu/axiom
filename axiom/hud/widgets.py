"""Tarjeta de widgets junto al orbe: hora y clima, estado del PC, internet, dólar/UF, música y una
noticia que rota. Se actualiza con los datos de datos.py; solo repinta lo que cambia."""
import ctypes
import time
from datetime import datetime

from PyQt6.QtCore import QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from axiom.hud import estilo
from axiom.hud.panel import SOMBRA, Flotante

ANCHO = 292
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
_VK = {"anterior": 0xB1, "pausa": 0xB3, "siguiente": 0xB0}
QSS = f"""
QLabel#hora {{ font-size: 25pt; font-weight: 600; }}
QLabel#fecha, QLabel#clima2 {{ color: {estilo.TEXTO_2}; font-size: 8.5pt; }}
QLabel#temp {{ font-size: 17pt; font-weight: 600; }}
QLabel#rotulo {{ color: {estilo.TEXTO_3}; font-size: 8pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#dato {{ font-size: 9pt; }}
QLabel#noticia {{ color: {estilo.TEXTO_2}; font-size: 8.5pt; }}
QProgressBar {{ background: rgba(255,255,255,14); border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ border-radius: 3px; background: #34D399; }}
QProgressBar[nivel="medio"]::chunk {{ background: #FBBF24; }}
QProgressBar[nivel="alto"]::chunk {{ background: #F87171; }}
QPushButton#medios {{ color: {estilo.TEXTO_2}; font-family: 'Segoe MDL2 Assets'; font-size: 10pt; border-radius: 12px; min-width: 24px; min-height: 24px; }}
QPushButton#medios:hover {{ background: rgba(255,255,255,20); color: {estilo.TEXTO}; }}
QFrame#linea {{ background: rgba(255,255,255,16); max-height: 1px; min-height: 1px; }}
"""


def _icono_clima(desc: str) -> str:
    d = desc.lower()
    for clave, emoji in (("torment", "⛈️"), ("lluvi", "🌧️"), ("llovizn", "🌦️"), ("nieve", "❄️"), ("niebla", "🌫️"),
                         ("nubl", "☁️"), ("nuboso", "⛅"), ("despej", "☀️"), ("sol", "☀️")):
        if clave in d:
            return emoji
    return "🌡️"


def _barra() -> QProgressBar:
    b = QProgressBar()
    b.setRange(0, 100)
    b.setTextVisible(False)
    return b


def _poner(barra: QProgressBar, valor: float) -> None:
    nivel = "alto" if valor >= 85 else "medio" if valor >= 60 else "bajo"
    if barra.property("nivel") != nivel:
        barra.setProperty("nivel", nivel)
        barra.style().unpolish(barra)
        barra.style().polish(barra)
    barra.setValue(int(valor))


def _envolver(layout) -> QWidget:
    w = QWidget()
    layout.setContentsMargins(0, 0, 0, 0)
    w.setLayout(layout)
    return w


class Widgets(Flotante):
    visible_cambio = pyqtSignal(bool)  # las fuentes rápidas (PC, internet, música) se leen solo a la vista

    def __init__(self):
        super().__init__(radio=18, activable=False)
        self.fondo.setAlpha(205)
        self.setStyleSheet(estilo.QSS + QSS)
        self.setFixedWidth(ANCHO + 2 * SOMBRA)
        self._noticias: list[str] = []
        self._noticia = 0
        raiz = QVBoxLayout(self)
        raiz.setContentsMargins(SOMBRA + 16, SOMBRA + 12, SOMBRA + 16, SOMBRA + 12)
        raiz.setSpacing(8)

        # hora + clima
        fila = QHBoxLayout()
        izq = QVBoxLayout()
        izq.setSpacing(0)
        self.hora = QLabel(objectName="hora")
        self.fecha = QLabel(objectName="fecha")
        izq.addWidget(self.hora)
        izq.addWidget(self.fecha)
        der = QVBoxLayout()
        der.setSpacing(0)
        self.temp = QLabel("—", objectName="temp")
        self.temp.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.clima2 = QLabel("", objectName="clima2")
        self.clima2.setAlignment(Qt.AlignmentFlag.AlignRight)
        der.addWidget(self.temp)
        der.addWidget(self.clima2)
        fila.addLayout(izq, 1)
        fila.addLayout(der)
        fila_arriba = _envolver(fila)
        raiz.addWidget(fila_arriba)

        # PC
        self.barras = {}
        caja_pc = QVBoxLayout()
        caja_pc.setSpacing(8)
        for clave, nombre in (("cpu", "CPU"), ("ram", "RAM"), ("vram", "VRAM")):
            f = QHBoxLayout()
            n = QLabel(nombre, objectName="rotulo")
            n.setFixedWidth(40)
            b = _barra()
            v = QLabel("", objectName="dato")
            v.setFixedWidth(64)
            v.setAlignment(Qt.AlignmentFlag.AlignRight)
            f.addWidget(n)
            f.addWidget(b, 1)
            f.addWidget(v)
            caja_pc.addLayout(f)
            self.barras[clave] = (b, v)
        self.caja_pc = _envolver(caja_pc)
        raiz.addWidget(self.caja_pc)

        # internet + indicadores
        self.internet = QLabel("Internet: …", objectName="dato")
        self.indicadores = QLabel("", objectName="dato")
        raiz.addWidget(self.internet)
        raiz.addWidget(self.indicadores)

        # música
        fila = QHBoxLayout()
        self.musica = QLabel("Nada sonando", objectName="noticia")
        self.musica.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)  # texto largo: se corta, no ensancha
        fila.addWidget(self.musica, 1)
        for glifo, tecla in (("", "anterior"), ("", "pausa"), ("", "siguiente")):
            b = QPushButton(glifo, objectName="medios")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c, t=tecla: self._tecla(t))
            fila.addWidget(b)
        self.caja_musica = _envolver(fila)
        raiz.addWidget(self.caja_musica)

        # noticia
        self.noticia = QLabel("", objectName="noticia")
        self.noticia.setWordWrap(True)
        self.noticia.setMinimumHeight(34)
        raiz.addWidget(self.noticia)

        # Solo aparece lo que preguntas: tema -> lo que se muestra. Se esconde solo a los pocos segundos.
        self._temas = {"hora": [self.hora, self.fecha], "clima": [self.temp, self.clima2], "pc": [self.caja_pc],
                       "internet": [self.internet], "indicadores": [self.indicadores],
                       "musica": [self.caja_musica], "noticias": [self.noticia]}
        self._arriba = fila_arriba
        self._ocultar = QTimer(self, singleShot=True, timeout=self.hide)

        self._reloj = QTimer(self, interval=1000, timeout=self._tic)  # corre solo a la vista
        self._tic()
        self.adjustSize()

    def showEvent(self, e) -> None:
        self._tic()
        self._reloj.start()
        self.visible_cambio.emit(True)
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._reloj.stop()
        self.visible_cambio.emit(False)
        super().hideEvent(e)

    # ---------- datos ----------

    def recibir(self, nombre: str, valor) -> None:
        if nombre == "pc":
            for clave in ("cpu", "ram", "vram"):
                barra, texto = self.barras[clave]
                dato = valor.get(clave)
                if dato is None:
                    texto.setText("sin GPU")
                    barra.setValue(0)
                    continue
                _poner(barra, dato)
                if clave == "vram" and "vram_gb" in valor:
                    texto.setText(f"{valor['vram_gb'][0]:.1f}/{valor['vram_gb'][1]:.0f} GB")
                else:
                    texto.setText(f"{dato:.0f} %")
        elif nombre == "clima":
            self.temp.setText(f"{_icono_clima(valor['desc'])} {valor['temp']}°")
            self.clima2.setText(f"{valor['min']}–{valor['max']}° · lluvia {valor['lluvia']} %")
            self.temp.setToolTip(f"{valor['desc']}. Mañana {valor['manana']}")
        elif nombre == "internet":
            if valor["ok"]:
                self.internet.setText(f"Internet ✓ {valor['ms']:.0f} ms" + (f" · {valor['wifi']}" if valor["wifi"] else ""))
            else:
                self.internet.setText("Internet ✗ sin conexión")
        elif nombre == "indicadores":
            partes = [f"Dólar ${valor['dolar']:,.0f}".replace(",", ".")] if "dolar" in valor else []
            if "uf" in valor:
                partes.append(f"UF ${valor['uf']:,.0f}".replace(",", "."))
            self.indicadores.setText(" · ".join(partes))
        elif nombre == "musica":
            texto = valor or "Nada sonando"
            self.musica.setText("♪ " + self.musica.fontMetrics().elidedText(texto, Qt.TextElideMode.ElideRight, 190)
                                if valor else texto)
        elif nombre == "noticias":
            self._noticias = valor
            self._noticia = 0
            self._rotar()

    def _tic(self) -> None:
        a = datetime.now()
        self.hora.setText(f"{a:%H:%M}")
        self.fecha.setText(f"{_DIAS[a.weekday()]} {a.day} {_MESES[a.month - 1]}")
        if self._noticias and a.second % 10 == 0:
            self._rotar()

    def _rotar(self) -> None:
        if self._noticias:
            self.noticia.setText(self._noticias[self._noticia % len(self._noticias)])
            self._noticia += 1

    @staticmethod
    def _tecla(nombre: str) -> None:
        vk = _VK[nombre]
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)

    # ---------- aparecer solo cuando preguntas ----------

    def mostrar_temas(self, temas: set[str], orbe: QRect, segundos: float = 12, al_lado: bool = False) -> None:
        """Muestra solo las secciones de esos temas, junto al orbe (o al lado del chat), y las esconde a los segundos."""
        temas = {t for t in temas if t in self._temas}
        if not temas:
            return
        for tema, partes in self._temas.items():
            for w in partes:
                w.setVisible(tema in temas)
        self._arriba.setVisible(bool(temas & {"hora", "clima"}))
        self.adjustSize()
        self.ubicar_al_lado(orbe) if al_lado else self.ubicar(orbe)
        self.show()
        self._ocultar.start(int(segundos * 1000))

    # ---------- posición ----------

    def ubicar_al_lado(self, chat: QRect) -> None:
        """Pegada al chat, del lado donde haya espacio, arriba alineada con él."""
        pantalla = self.screen().availableGeometry() if self.screen() else chat
        izquierda = chat.left() - self.width() + 2 * SOMBRA >= pantalla.left()
        x = chat.left() - self.width() + SOMBRA if izquierda else chat.right() - SOMBRA
        self.move(max(pantalla.left(), min(x, pantalla.right() - self.width())),
                  max(pantalla.top(), min(chat.top(), pantalla.bottom() - self.height())))

    def ubicar(self, orbe: QRect) -> None:
        """Arriba del orbe, alineado al lado donde esté (así no tapa lo que abre el chat)."""
        pantalla = self.screen().availableGeometry() if self.screen() else orbe
        izquierda = orbe.center().x() < pantalla.center().x()
        x = orbe.left() - 10 if izquierda else orbe.right() - self.width() + 10
        y = orbe.top() + 24 - self.height()
        self.move(max(pantalla.left(), min(x, pantalla.right() - self.width())),
                  max(pantalla.top(), min(y, pantalla.bottom() - self.height())))
