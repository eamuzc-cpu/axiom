"""La cámara web: video en vivo para la ventana «Cámara» del HUD y la foto que mira el modelo de visión (camara_web).

Un solo ffmpeg (el de imageio-ffmpeg, ya instalado) abre la cámara por DirectShow y entrega JPEG a ~12 cuadros por
segundo. La cámara está encendida solo mientras alguien la usa (la ventana abierta o la herramienta sacando la foto):
al cerrar la ventana se apaga y se apaga su luz. Lo que pide la herramienta se ve en la ventana: ves lo mismo que AXIOM."""
import asyncio
import io
import re
import subprocess
import threading
import time
from datetime import datetime
from typing import Annotated

from axiom import carpetas
from axiom.herramientas import herramienta

CUADROS_PARA_EXPONER = 15  # los primeros salen oscuros mientras la cámara ajusta la luz (~1 s)
_INICIO, _FIN = b"\xff\xd8", b"\xff\xd9"


def _ffmpeg() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def camaras() -> list[str]:
    """Las cámaras que ve DirectShow (el nombre tal como lo pide ffmpeg)."""
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15)
    return re.findall(r'"([^"]+)"\s*\(video\)', r.stderr)


def cortar_jpeg(datos: bytearray) -> list[bytes]:
    """Saca del búfer los JPEG completos (de FFD8 a FFD9) y deja lo que falta del siguiente."""
    cuadros = []
    while True:
        inicio = datos.find(_INICIO)
        fin = datos.find(_FIN, inicio + 2) if inicio >= 0 else -1
        if inicio < 0 or fin < 0:
            if inicio > 0:
                del datos[:inicio]
            return cuadros
        cuadros.append(bytes(datos[inicio:fin + 2]))
        del datos[:fin + 2]


def entrada_ip(url: str) -> list[str]:
    """Una cámara IP para ffmpeg: RTSP por TCP (por UDP se pierden cuadros en Wi-Fi) o HTTP/MJPEG tal cual."""
    return (["-rtsp_transport", "tcp"] if url.lower().startswith("rtsp") else []) + ["-i", url]


class Camara:
    def __init__(self, bus=None, mirar=None, ip=None):
        """mirar(imagen, instrucción) -> texto: quién mira (MiniCPM local); sin él, vision.preguntar (Gemini).
        ip() -> {nombre: dirección}: las cámaras IP de la config (camaras.ip)."""
        self._bus = bus
        self._mirar = mirar
        self._ip = ip or (lambda: {})
        self._lock = threading.Lock()
        self._usuarios = 0
        self._proceso: subprocess.Popen | None = None
        self._nombre = ""
        self.ultimo: bytes | None = None
        self.cuadros = 0  # desde que se encendió
        self.error = ""
        self.oyentes: list = []  # f(jpeg) por cada cuadro; f(b"") si la cámara falló (lee .error)

    # ---------- encender y apagar ----------

    def tomar(self, nombre: str = "") -> None:
        """Alguien empieza a usarla (la ventana o la herramienta): si estaba apagada, se enciende."""
        with self._lock:
            self._usuarios += 1
            if self._usuarios > 1:
                return
            self.ultimo, self.cuadros, self.error, self._nombre = None, 0, "", nombre
        threading.Thread(target=self._correr, daemon=True, name="camara").start()

    def soltar(self) -> None:
        """Dejó de usarla: si nadie más la usa, se apaga (y su luz)."""
        with self._lock:
            self._usuarios = max(0, self._usuarios - 1)
            if self._usuarios or self._proceso is None:
                return
            proceso, self._proceso = self._proceso, None
        proceso.kill()

    @property
    def encendida(self) -> bool:
        return self._usuarios > 0

    def apagar(self) -> None:
        """Al cerrar AXIOM: apagada aunque alguien la estuviera usando."""
        with self._lock:
            self._usuarios = 0
            proceso, self._proceso = self._proceso, None
        if proceso is not None:
            proceso.kill()

    def _entrada(self) -> list[str]:
        """Los argumentos de ffmpeg para abrir la cámara (las pruebas usan una imagen de prueba): una IP de la config si
        el nombre coincide; si no, la cámara web (DirectShow)."""
        if self._nombre:
            url = next((u for n, u in (self._ip() or {}).items() if self._nombre.lower() in str(n).lower()), None)
            if url:
                return entrada_ip(str(url))
        disponibles = camaras()
        elegida = next((c for c in disponibles if self._nombre.lower() in c.lower()), None)
        if elegida is None:
            raise RuntimeError("no encontré ninguna cámara conectada" if not disponibles else
                               f"no hay una cámara «{self._nombre}» (hay: {', '.join(disponibles)})")
        return ["-f", "dshow", "-i", f"video={elegida}"]

    def _correr(self) -> None:
        try:
            proceso = subprocess.Popen([_ffmpeg(), "-hide_banner", "-loglevel", "error", *self._entrada(),
                                        "-vf", "scale=960:-2", "-r", "12", "-f", "mjpeg", "-q:v", "5", "pipe:1"],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
            with self._lock:
                if not self._usuarios:  # la soltaron mientras se buscaba la cámara
                    proceso.kill()
                    return
                self._proceso = proceso
            bufer = bytearray()
            while trozo := proceso.stdout.read1(65536):
                bufer += trozo
                for cuadro in cortar_jpeg(bufer):
                    self.ultimo, self.cuadros = cuadro, self.cuadros + 1
                    for oyente in list(self.oyentes):
                        oyente(cuadro)
            if self._proceso is proceso:  # terminó sin que la apagaran: otra app la usa o se desconectó
                self.error = (proceso.stderr.read().decode("utf-8", "replace").strip()[-200:]
                              or "la cámara dejó de mandar imagen")
        except Exception as e:
            self.error = str(e)
        if self.error:
            for oyente in list(self.oyentes):
                oyente(b"")

    def foto(self, espera: float = 4.0) -> bytes:
        """El cuadro más reciente, ya con la luz ajustada. RuntimeError si la cámara no entrega imagen."""
        fin = time.monotonic() + espera
        while self.cuadros < CUADROS_PARA_EXPONER and not self.error and time.monotonic() < fin:
            time.sleep(0.05)
        if self.ultimo is None:
            raise RuntimeError(self.error or "la cámara no entregó imagen (¿la está usando otra app, como Zoom?)")
        return self.ultimo

    # ---------- la herramienta ----------

    @herramienta(riesgo="preguntar")
    async def camara_web(self, pregunta: Annotated[str, "Qué quieres saber de lo que se ve en la cámara"] = "Describe qué se ve.",
                         camara: Annotated[str, "Nombre de una cámara IP de la config o parte del nombre de la cámara "
                                                "web; vacío = la cámara web"] = "") -> str:
        """Mira por la cámara web (o una cámara IP configurada) y responde una pregunta sobre lo que se ve (quién
        está, un objeto en la mano, un documento físico, un componente electrónico, un QR). La imagen aparece en la
        ventana «Cámara» para que el usuario vea lo mismo. Siempre pide permiso: enciende la cámara. La mira
        MiniCPM-o en la GPU del PC (la imagen no sale); si no se puede, Gemini (y lo dice)."""
        from PIL import Image

        from axiom import vision

        if self.encendida and camara and camara.lower() not in (self._nombre or "").lower():
            return (f"La ventana «Cámara» está mostrando otra cámara ({self._nombre or 'la web'}): ciérrala y vuelve "
                    "a pedírmelo.")  # shortcut: una cámara a la vez; con varias IP, una Camara por fuente
        if self._bus:
            self._bus.emitir("ventana", nombre="camara", accion="mostrar", nota="Mirando…")
        self.tomar(camara)
        try:
            cuadro = await asyncio.to_thread(self.foto)
        except RuntimeError as e:
            return f"No pude usar la cámara: {e}"
        finally:
            self.soltar()
        # Queda en Documentos/AXIOM/Cámara: se borra sola a los 7 días (axiom/carpetas.py).
        (carpetas.carpeta("camara") / f"camara-{datetime.now():%Y%m%d-%H%M%S}.jpg").write_bytes(cuadro)
        carpetas.limpiar()
        with Image.open(io.BytesIO(cuadro)) as imagen:
            respuesta = await asyncio.to_thread(
                self._mirar or vision.preguntar, imagen,
                f"Es una foto de la cámara {camara or 'web'} del usuario. Responde en español, breve y concreto: {pregunta}")
        if self._bus:
            self._bus.emitir("ventana", nombre="camara", accion="mostrar", nota=respuesta)
        return respuesta
