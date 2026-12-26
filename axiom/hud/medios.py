"""Lo que sale de ComfyUI, en el chat: imágenes (tócala y se ve en grande), videos (play ahí mismo o en grande) y
audios (play). El visor ocupa la pantalla del orbe: ← → pasan entre los archivos, espacio es play o pausa, y Esc,
✕ o un clic en el fondo lo cierran.

Los cuadros del video se pintan a mano (QVideoSink -> Pantalla): QVideoWidget sale negro en las ventanas
translúcidas del HUD. El primer cuadro (la miniatura) lo saca ffmpeg en otro hilo, para no trabar el chat."""
import subprocess
import threading
from pathlib import Path

from PyQt6.QtCore import QRectF, QSize, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QImageReader, QPainter, QPainterPath
from PyQt6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QPushButton, QSlider, QVBoxLayout, QWidget

from axiom.hud import estilo
from axiom.hud.componentes import Recortada, etiqueta

IMAGEN = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".jfif"}
VIDEO = {".mp4", ".webm", ".mov", ".mkv", ".gif"}
AUDIO = {".mp3", ".wav", ".flac", ".ogg", ".opus", ".m4a"}
AGRANDAR, ANTERIOR, SIGUIENTE, CARPETA = "", "", "", ""  # glifos de Segoe MDL2
QSS_MEDIOS = f"""
QFrame#medios {{ background: rgba(255,255,255,8); border: 1px solid rgba(255,255,255,16); border-radius: 12px; }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(255,255,255,30); border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {estilo.ESCUCHA.name()}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 12px; margin: -4px 0; border-radius: 6px; background: {estilo.TEXTO}; }}
QPushButton#media {{ color: {estilo.TEXTO}; background: rgba(255,255,255,14); border-radius: 14px;
                     font-family: 'Segoe MDL2 Assets'; font-size: 9pt; }}
QPushButton#media:hover {{ background: rgba(255,255,255,28); }}
QLabel#visorNombre {{ color: {estilo.TEXTO}; font-size: 11pt; font-weight: 600; }}
"""


def tipo_de(ruta: str) -> str:
    sufijo = Path(ruta).suffix.lower()
    return "imagen" if sufijo in IMAGEN else "video" if sufijo in VIDEO else "audio" if sufijo in AUDIO else ""


def leer_imagen(ruta: str, tope: QSize | None = None) -> QImage:
    """La imagen, ya achicada al leerla si pasa de `tope` (una PNG de 2048 px no se carga entera para una miniatura)."""
    lector = QImageReader(ruta)
    lector.setAutoTransform(True)
    tamano = lector.size()
    if tope is not None and tamano.isValid() and (tamano.width() > tope.width() or tamano.height() > tope.height()):
        lector.setScaledSize(tamano.scaled(tope, Qt.AspectRatioMode.KeepAspectRatio))
    return lector.read()


def primer_cuadro(ruta: str, ancho: int = 480) -> QImage:
    """Un cuadro del comienzo del video (a 0,3 s: el 0 suele ser negro), con el ffmpeg que ya trae AXIOM."""
    try:
        import imageio_ffmpeg

        for inicio in ("0.3", "0"):
            r = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-ss", inicio, "-i", ruta, "-frames:v", "1",
                                "-vf", f"scale={ancho}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                               capture_output=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            if r.stdout:
                return QImage.fromData(r.stdout)
    except Exception:
        pass
    return QImage()


def _boton(glifo: str, ayuda: str, lado: int = 28) -> QPushButton:
    b = QPushButton(glifo, objectName="media")
    b.setFixedSize(lado, lado)
    b.setToolTip(ayuda)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # con foco, el espacio lo «apretaba» en vez de pausar el video
    return b


def _hora(ms: int) -> str:
    s = max(0, ms) // 1000
    return f"{s // 60}:{s % 60:02d}"


class Pantalla(QWidget):
    """Una imagen o el cuadro actual de un video, entera y centrada en el espacio que tenga."""
    clic = pyqtSignal()

    def __init__(self, imagen: QImage | None = None, glifo: str = ""):
        super().__init__()
        self.imagen = imagen or QImage()
        self.glifo = glifo  # un ▶ encima (el video en el chat, antes de darle play)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def poner(self, imagen: QImage) -> None:
        if not imagen.isNull():
            self.imagen = imagen
            self.update()

    def caja(self) -> QRectF:
        if self.imagen.isNull():
            return QRectF(self.rect())
        tamano = self.imagen.size().scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        return QRectF((self.width() - tamano.width()) / 2, (self.height() - tamano.height()) / 2,
                      tamano.width(), tamano.height())

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        caja = self.caja()
        ruta = QPainterPath()
        ruta.addRoundedRect(caja, 8, 8)
        p.setClipPath(ruta)
        if self.imagen.isNull():
            p.fillPath(ruta, QColor(255, 255, 255, 12))
        else:
            p.drawImage(caja, self.imagen)
        if self.glifo:
            centro = caja.center()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 150))
            p.drawEllipse(centro, 22, 22)
            p.setPen(QColor(estilo.TEXTO))
            p.setFont(estilo.iconos(14))
            p.drawText(QRectF(centro.x() - 22, centro.y() - 22, 44, 44), Qt.AlignmentFlag.AlignCenter, self.glifo)
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self.caja().contains(e.position()):
            self.clic.emit()
        else:
            e.ignore()  # el borde negro alrededor: el visor lo toma como clic en el fondo


class Reproductor(QWidget):
    """Play/pausa, barra y tiempo. Con video, los cuadros van a `pantalla`. El reproductor se crea al primer play."""
    agrandar = pyqtSignal()
    _cuadro_inicial = pyqtSignal(QImage)

    def __init__(self, ruta: str, video: bool, ancho: int = 0, alto: int = 0, con_agrandar: bool = False,
                 con_nombre: bool = False):
        super().__init__()
        self.ruta, self.video = ruta, video
        self.player = None
        caja = QVBoxLayout(self)
        caja.setContentsMargins(0, 0, 0, 0)
        caja.setSpacing(4)
        self.pantalla = None
        if video:
            self.pantalla = Pantalla(glifo=estilo.ICONO["play"])
            if ancho and alto:
                self.pantalla.setFixedSize(ancho, alto)
            else:
                self.pantalla.setMinimumSize(240, 135)
            self.pantalla.clic.connect(self.alternar)
            caja.addWidget(self.pantalla, 1)
            self._cuadro_inicial.connect(lambda imagen: self.player is None and self.pantalla.poner(imagen))
            threading.Thread(target=self._buscar_cuadro, daemon=True, name="miniatura-video").start()
        if con_nombre:
            self.nombre = Recortada("pie")
            self.nombre.poner(Path(ruta).name)
            caja.addWidget(self.nombre)
        fila = QHBoxLayout()
        fila.setSpacing(6)
        self.btn = _boton(estilo.ICONO["play"], "Reproducir")
        self.btn.clicked.connect(self.alternar)
        self.barra = QSlider(Qt.Orientation.Horizontal)
        self.barra.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # las flechas pasan de archivo en el visor
        self.barra.setRange(0, 0)
        self.barra.sliderMoved.connect(lambda ms: self.player and self.player.setPosition(ms))
        self.tiempo = etiqueta("0:00", "pie")
        fila.addWidget(self.btn)
        fila.addWidget(self.barra, 1)
        fila.addWidget(self.tiempo)
        if con_agrandar:
            mas = _boton(AGRANDAR, "Ver en grande")
            mas.clicked.connect(self.agrandar.emit)
            fila.addWidget(mas)
        caja.addLayout(fila)

    def _buscar_cuadro(self) -> None:
        imagen = primer_cuadro(self.ruta)
        try:
            self._cuadro_inicial.emit(imagen)
        except RuntimeError:  # la tarjeta se cerró antes
            pass

    def _crear(self) -> None:
        from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink

        self.player = QMediaPlayer(self)
        self._salida = QAudioOutput(self)
        self.player.setAudioOutput(self._salida)
        if self.video:
            self._sumidero = QVideoSink(self)
            self._sumidero.videoFrameChanged.connect(lambda cuadro: self.pantalla.poner(cuadro.toImage()))
            self.player.setVideoSink(self._sumidero)
        self.player.durationChanged.connect(lambda d: self.barra.setRange(0, d))
        self.player.positionChanged.connect(self._avanzo)
        self.player.playbackStateChanged.connect(self._estado)
        self.player.mediaStatusChanged.connect(self._medio)
        self.player.errorOccurred.connect(lambda _e, texto: self.tiempo.setText("no se puede reproducir"))
        self.player.setSource(QUrl.fromLocalFile(self.ruta))

    def alternar(self) -> None:
        if self.player is None:
            self._crear()
        from PyQt6.QtMultimedia import QMediaPlayer

        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        else:
            self.player.play()

    def reproducir(self) -> None:
        if self.player is None:
            self._crear()
        self.player.play()

    def pausar(self) -> None:
        if self.player is not None:
            self.player.pause()

    def detener(self) -> None:
        if self.player is not None:
            self.player.stop()

    def _avanzo(self, ms: int) -> None:
        if not self.barra.isSliderDown():
            self.barra.setValue(ms)
        self.tiempo.setText(f"{_hora(ms)} / {_hora(self.player.duration())}")

    def _estado(self, estado) -> None:
        from PyQt6.QtMultimedia import QMediaPlayer

        tocando = estado == QMediaPlayer.PlaybackState.PlayingState
        self.btn.setText(estilo.ICONO["pausa"] if tocando else estilo.ICONO["play"])
        if self.pantalla is not None:
            self.pantalla.glifo = "" if tocando else estilo.ICONO["play"]
            self.pantalla.update()

    def _medio(self, estado) -> None:
        from PyQt6.QtMultimedia import QMediaPlayer

        if estado == QMediaPlayer.MediaStatus.EndOfMedia:  # terminó: vuelve al comienzo, listo para otro play
            self.player.setPosition(0)


class TarjetaMedios(QFrame):
    """Lo que salió de ComfyUI en el chat: las imágenes en miniatura (de a dos por fila si son varias), los videos a
    todo el ancho con su play y los audios con su play. ver(rutas, i): la HUD abre el visor en grande."""
    ver = pyqtSignal(list, int)

    def __init__(self, rutas: list[str], titulo: str = "", ancho: int = 300):
        super().__init__(objectName="medios")
        self.setStyleSheet(QSS_MEDIOS)
        caja = QVBoxLayout(self)
        caja.setContentsMargins(10, 9, 10, 10)
        caja.setSpacing(8)
        if titulo:
            cabeza = etiqueta(titulo, "pie")
            cabeza.setWordWrap(True)  # «pie» va en una línea en el resto del HUD: aquí el título se cortaba
            caja.addWidget(cabeza)
        imagenes = [r for r in rutas if tipo_de(r) == "imagen"]
        videos = [r for r in rutas if tipo_de(r) == "video"]
        self.visuales = imagenes + videos  # el orden del visor
        self.reproductores: list[Reproductor] = []
        util = ancho - 20
        if imagenes:
            grilla = QGridLayout()
            grilla.setSpacing(6)
            columnas = 1 if len(imagenes) == 1 else 2
            lado = (util - 6 * (columnas - 1)) // columnas
            for i, ruta in enumerate(imagenes):
                imagen = leer_imagen(ruta, QSize(lado * 2, lado * 2))
                vista = Pantalla(imagen)
                vista.setFixedSize(lado, self._alto(imagen.size(), lado, columnas))
                vista.setToolTip(f"{Path(ruta).name} · tócala para verla en grande")
                vista.clic.connect(lambda i=i: self.ver.emit(self.visuales, i))
                grilla.addWidget(vista, i // columnas, i % columnas)
            caja.addLayout(grilla)
        for i, ruta in enumerate(videos, len(imagenes)):
            vista = Reproductor(ruta, True, util, util * 9 // 16, con_agrandar=True)
            vista.setToolTip(Path(ruta).name)
            vista.agrandar.connect(lambda i=i, v=vista: (v.pausar(), self.ver.emit(self.visuales, i)))
            self.reproductores.append(vista)
            caja.addWidget(vista)
        for ruta in rutas:
            if tipo_de(ruta) == "audio":
                audio = Reproductor(ruta, False, con_nombre=True)
                self.reproductores.append(audio)
                caja.addWidget(audio)
        carpeta = QPushButton(f"{CARPETA}", objectName="media")
        carpeta.setFixedSize(26, 26)
        carpeta.setToolTip("Ver en la carpeta")
        carpeta.setCursor(Qt.CursorShape.PointingHandCursor)
        carpeta.clicked.connect(lambda: subprocess.Popen(["explorer", "/select,", rutas[0]]))
        pie = QHBoxLayout()
        pie.addWidget(etiqueta(f"{len(rutas)} archivo{'s' if len(rutas) != 1 else ''} · "
                               + ("tócalas para verlas en grande" if self.visuales else "dale play"), "pie"))
        pie.addStretch(1)
        pie.addWidget(carpeta)
        caja.addLayout(pie)

    @staticmethod
    def _alto(tamano: QSize, lado: int, columnas: int) -> int:
        if not tamano.isValid() or tamano.width() == 0:
            return lado
        alto = lado * tamano.height() // tamano.width()
        return max(60, min(alto, lado * 5 // 4)) if columnas == 1 else lado


class Visor(QWidget):
    """En grande, sobre la pantalla del orbe."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(estilo.QSS + QSS_MEDIOS)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.rutas: list[str] = []
        self.indice = 0
        self.contenido: QWidget | None = None
        caja = QVBoxLayout(self)
        caja.setContentsMargins(48, 28, 48, 24)
        caja.setSpacing(14)
        arriba = QHBoxLayout()
        self.nombre = etiqueta("", "visorNombre")
        self.contador = etiqueta("", "pie")
        carpeta = _boton(CARPETA, "Ver en la carpeta", 34)
        carpeta.clicked.connect(lambda: self.rutas and subprocess.Popen(["explorer", "/select,", self.rutas[self.indice]]))
        cerrar = _boton(estilo.ICONO["cerrar"], "Cerrar (Esc)", 34)
        cerrar.clicked.connect(self.cerrar)
        arriba.addWidget(self.nombre)
        arriba.addStretch(1)
        arriba.addWidget(self.contador)
        arriba.addWidget(carpeta)
        arriba.addWidget(cerrar)
        caja.addLayout(arriba)
        self.medio = QHBoxLayout()
        self.btn_anterior = _boton(ANTERIOR, "Anterior (←)", 44)
        self.btn_anterior.clicked.connect(lambda: self.pasar(-1))
        self.btn_siguiente = _boton(SIGUIENTE, "Siguiente (→)", 44)
        self.btn_siguiente.clicked.connect(lambda: self.pasar(1))
        self.medio.addWidget(self.btn_anterior)
        self.zona = QVBoxLayout()
        self.medio.addLayout(self.zona, 1)
        self.medio.addWidget(self.btn_siguiente)
        caja.addLayout(self.medio, 1)
        caja.addWidget(etiqueta("← → para pasar · espacio: play o pausa · Esc o un clic en el fondo para cerrar", "pie"),
                       0, Qt.AlignmentFlag.AlignHCenter)

    def abrir(self, rutas: list[str], indice: int = 0, pantalla=None) -> None:
        self.rutas = [r for r in rutas if tipo_de(r)]
        if not self.rutas:
            return
        if pantalla is not None:
            self.setGeometry(pantalla.availableGeometry())
        self.mostrar(max(0, min(indice, len(self.rutas) - 1)))
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()

    def mostrar(self, indice: int) -> None:
        self._soltar()
        self.indice = indice
        ruta = self.rutas[indice]
        self.nombre.setText(Path(ruta).name)
        self.contador.setText(f"{indice + 1} de {len(self.rutas)}" if len(self.rutas) > 1 else "")
        for b in (self.btn_anterior, self.btn_siguiente):
            b.setVisible(len(self.rutas) > 1)
        tipo = tipo_de(ruta)
        if tipo == "imagen":
            self.contenido = Pantalla(leer_imagen(ruta, QSize(3840, 2160)))
            self.contenido.setCursor(Qt.CursorShape.ArrowCursor)
            self.zona.addWidget(self.contenido, 1)
        else:
            self.contenido = Reproductor(ruta, tipo == "video", con_nombre=tipo == "audio")
            if tipo == "audio":
                self.contenido.setFixedWidth(min(560, max(320, self.width() // 2)))
                self.zona.addWidget(self.contenido, 0, Qt.AlignmentFlag.AlignCenter)
            else:
                self.zona.addWidget(self.contenido, 1)
            self.contenido.reproducir()

    def pasar(self, paso: int) -> None:
        if len(self.rutas) > 1:
            self.mostrar((self.indice + paso) % len(self.rutas))

    def _soltar(self) -> None:
        if self.contenido is not None:
            if isinstance(self.contenido, Reproductor):
                self.contenido.detener()
            self.contenido.deleteLater()
            self.contenido = None

    def cerrar(self) -> None:
        self._soltar()
        self.hide()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(6, 8, 12, 236))
        p.end()

    def keyPressEvent(self, e) -> None:
        tecla = e.key()
        if tecla == Qt.Key.Key_Escape:
            self.cerrar()
        elif tecla in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.pasar(-1 if tecla == Qt.Key.Key_Left else 1)
        elif tecla == Qt.Key.Key_Space and isinstance(self.contenido, Reproductor):
            self.contenido.alternar()
        else:
            super().keyPressEvent(e)

    def mousePressEvent(self, e) -> None:
        dentro = self.contenido is not None and self.contenido.geometry().contains(e.position().toPoint())
        if isinstance(self.contenido, Pantalla) and dentro:
            dentro = self.contenido.caja().translated(self.contenido.pos().toPointF()).contains(e.position())
        if e.button() == Qt.MouseButton.LeftButton and not dentro:
            self.cerrar()  # un clic en el fondo (fuera de la imagen o el video) cierra
