"""Un solo stream de micrófono, un solo hilo, dos estados:

  ESPERANDO: cada frame de 10 ms pasa por el detector de palmadas y, si está
             entrenada, por la palabra de activación («AXIOM», axiom/voz/palabra.py).
             Nada se graba ni se transcribe.
  GRABANDO:  tras la doble palmada, la palabra (o grabar_ahora(), usado para
             confirmar), acumula audio con VAD hasta que dejas de hablar y lo entrega.

Mientras AXIOM habla, el micrófono se ignora (v1: se escuchaba a sí misma).
Elegir micrófono: HUD > Configuración, o config voz.microfono = nombre (o
parte del nombre) de uno de microfonos().
"""
import collections
import queue
import threading
from dataclasses import dataclass

import numpy as np
import sounddevice as sd
import webrtcvad

from axiom.voz import PORTAUDIO
from axiom.voz.palmadas import FRAME, SAMPLE_RATE, AjustesPalmadas, DetectorPalmadas

_SEG = SAMPLE_RATE // FRAME


def reiniciar_portaudio() -> None:
    """PortAudio solo ve los equipos que había al abrirse. Nunca con audio sonando (ver axiom.voz)."""
    with PORTAUDIO:
        sd._terminate()
        sd._initialize()


def _api(nombre: str) -> int | None:
    return next((i for i, h in enumerate(sd.query_hostapis()) if nombre in h["name"]), None)


def microfonos() -> list[str]:
    """Nombres de los micrófonos conectados, uno por equipo. Se listan los de WASAPI:
    nombre completo (MME lo corta a 31 letras) y abren a 16 kHz (DirectSound dio silencio
    con unos audífonos Bluetooth, medido)."""
    api = _api("WASAPI")
    nombres = [d["name"] for d in sd.query_devices() if d["max_input_channels"] > 0 and d["hostapi"] == api]
    return list(dict.fromkeys(nombres))


def resolver(dispositivo, dispositivos: list[dict] | None = None, wasapi: int | None = None, ks: int | None = None):
    """Nombre (o parte) -> índice de sounddevice; prefiere WASAPI y el nombre exacto.
    sounddevice solo con texto falla si el nombre aparece en varias APIs (MME, DirectSound...).
    WDM-KS nunca: lista audífonos Bluetooth apagados y no abre ("Blocking API not supported")."""
    if dispositivo is None or isinstance(dispositivo, int):
        return dispositivo
    if dispositivos is None:
        dispositivos, wasapi, ks = list(sd.query_devices()), _api("WASAPI"), _api("WDM-KS")
    entradas = [(i, d) for i, d in enumerate(dispositivos) if d["max_input_channels"] > 0 and d["hostapi"] != ks]
    buscado = str(dispositivo).lower()
    for coincide in (lambda n: n == buscado, lambda n: buscado in n):
        hallados = [(d["hostapi"] != wasapi, i) for i, d in entradas if coincide(d["name"].lower())]
        if hallados:
            return min(hallados)[1]
    return None  # ya no está conectado: el de Windows


@dataclass
class AjustesGrabacion:
    espera_max: float = 5.0  # segundos esperando que empieces a hablar
    silencio_fin: float = 1.5  # silencio que cierra el pedido (0,9 cortaba a quien piensa entre palabras)
    duracion_max: float = 30.0
    vad: int = 2  # 0 permisivo .. 3 estricto
    pre_roll: float = 0.3  # audio previo al inicio de la voz que se conserva
    ignorar_inicio: float = 0.25  # el pitido de "te escucho" no cuenta como voz


class Microfono:
    def __init__(self, on_palmadas, on_audio, on_nada, palmadas: AjustesPalmadas, grabacion: AjustesGrabacion,
                 dispositivo=None, silenciado=lambda: False, avisar=print, palabra=None, on_palabra=None):
        self._avisar = avisar  # la app lo manda también al registro
        self._on_palmadas, self._on_audio, self._on_nada = on_palmadas, on_audio, on_nada
        self._detector = DetectorPalmadas(palmadas)
        self._palabra = palabra  # DetectorPalabra, o None (sin entrenar o apagada)
        self._on_palabra = on_palabra or on_palmadas
        self._reciente: collections.deque = collections.deque(maxlen=int(grabacion.pre_roll * _SEG))
        self._oido: collections.deque = collections.deque(maxlen=2 * _SEG)  # lo que oyó la palabra al dispararse
        self.ultimo_disparo: np.ndarray | None = None  # esos 2 s (int16): la app los guarda para afinar el modelo
        self._g = grabacion
        self._vad = webrtcvad.Vad(grabacion.vad)
        self._dispositivo = dispositivo
        self._silenciado = silenciado
        self._grabar = threading.Event()
        self._parar = threading.Event()
        self.nombre_dispositivo = "?"
        self.nivel = 0.0  # RMS 0-1 del último frame grabado; el orbe del HUD lo lee para reaccionar a tu voz

    def iniciar(self) -> None:
        self._hilo = threading.Thread(target=self._correr, daemon=True, name="microfono")
        self._hilo.start()

    def detener(self) -> None:
        """Cierra el stream antes de que Python finalice (si no, PortAudio revienta al salir)."""
        self._parar.set()
        self._hilo.join(timeout=3)

    def grabar_ahora(self) -> None:
        """Empieza a grabar sin esperar palmadas (respuesta a una confirmación)."""
        self._grabar.set()

    def _correr(self) -> None:
        """Si el micrófono no abre o deja de mandar audio (audífonos Bluetooth apagados), reintenta cada 5 s."""
        primera = True
        while not self._parar.is_set():
            try:
                if not primera:
                    reiniciar_portaudio()
                self._escuchar(avisar=primera)
            except Exception as e:  # un error no puede dejar a AXIOM sordo hasta reiniciar (pasó el 15/10)
                self._avisar(f"[voz] Error en el micrófono ({type(e).__name__}: {e}); lo vuelvo a abrir.")
            primera = False
            self._parar.wait(5)

    def _escuchar(self, avisar: bool) -> None:
        frames: "queue.Queue[np.ndarray]" = queue.Queue()
        try:
            dispositivo = resolver(self._dispositivo)
            if self._dispositivo is not None and dispositivo is None and avisar:
                self._avisar(f"[voz] No encuentro el micrófono '{self._dispositivo}': uso el de Windows.")
            if dispositivo is None:
                defecto = sd.default.device[0]
                if defecto < 0 or sd.query_devices(defecto)["hostapi"] == _api("WDM-KS"):
                    # Con los audífonos Bluetooth sin manos libres, el "de Windows" es uno WDM-KS que abre
                    # pero no manda audio: se reabría cada 3 s sin fin (visto).
                    raise RuntimeError("Windows no tiene ningún micrófono conectado")
            stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME,
                                    device=dispositivo, callback=lambda d, *_: frames.put(d[:, 0].copy()))
            indice = stream.device if isinstance(stream.device, int) else stream.device[0]
            self.nombre_dispositivo = sd.query_devices(indice)["name"]
        except Exception as e:
            if avisar:
                self._avisar(f"[voz] No se pudo abrir el micrófono (reintento cada 5 s; mientras, usa el teclado): {e}")
            return
        self._avisar(f"[voz] Micrófono: {self.nombre_dispositivo}. Dos palmadas para hablar.")

        sin_audio = 0
        with stream:
            while not self._parar.is_set():
                try:
                    frame = frames.get(timeout=0.5)
                    sin_audio = 0
                except queue.Empty:
                    sin_audio += 1
                    if sin_audio >= 6:
                        self._avisar("[voz] El micrófono dejó de mandar audio (¿se desconectó?): reintento.")
                        return
                    continue
                if self._silenciado():
                    continue
                self._reciente.append(frame)
                self._oido.append(frame)
                pedido = self._grabar.is_set()
                palmadas = self._detector.procesar(frame)
                por_palabra = self._palabra is not None and self._palabra.procesar(frame) and not palmadas
                if pedido or palmadas or por_palabra:
                    self._grabar.clear()
                    if por_palabra and not pedido:
                        self.ultimo_disparo = np.concatenate(self._oido)
                        self._on_palabra()
                    elif palmadas and not pedido:
                        self._on_palmadas()
                    # Tras «AXIOM» se sigue hablando de corrido: lo dicho justo antes entra y no se salta el comienzo.
                    audio = self._grabar_pedido(frames, list(self._reciente) if por_palabra and not pedido else None)
                    _vaciar(frames)
                    self._detector = DetectorPalmadas(self._detector.ajustes)  # sin restos del pedido
                    if self._palabra is not None:
                        self._palabra.reiniciar()
                    if audio is None:
                        self._on_nada()
                    else:
                        self._on_audio(audio)

    def _grabar_pedido(self, frames: "queue.Queue[np.ndarray]", previo: list | None = None):
        frase = Frase(self._g, self._detector.ruido, self._vad, previo)
        estado = None
        while estado is None:
            try:
                frame = frames.get(timeout=3)  # 1 s cortaba la grabación cuando el Bluetooth se trababa un instante (visto)
            except queue.Empty:
                break
            self.nivel = float(np.sqrt(np.mean((frame / 32768.0) ** 2)))
            estado = frase.agregar(frame)
        self.nivel = 0.0
        return frase.audio() if estado == "listo" or (estado is None and frase.voz) else None


VOZ_MIN = 0.004  # RMS mínimo (0-1) para contar como voz, aunque el ruido de fondo sea casi cero


class Frase:
    """Dónde empieza y dónde termina lo que dices, cuadro a cuadro (10 ms).

    Un cuadro es voz solo si webrtcvad lo dice Y su volumen pasa 4 veces el ruido de fondo. Solo
    webrtcvad no bastaba: con audífonos Bluetooth marcaba "voz" en el 34-60 % del silencio (medido
    en grabaciones reales del 15/10), así que las frases de 2-3 s quedaban de 10-20 s, y un falso
    "voz" al principio cortaba la grabación antes de que empezaras a hablar."""

    def __init__(self, g: AjustesGrabacion, ruido: float, vad, previo: list | None = None):
        """previo: lo último antes de la palabra de activación (sin pitido, así que no hay nada que saltarse)."""
        self.g = g
        self.umbral = max(VOZ_MIN, 4 * ruido)
        self._vad = vad
        self._previo: collections.deque = collections.deque(previo or [], maxlen=int(g.pre_roll * _SEG))
        self._ignorar = g.ignorar_inicio if previo is None else 0.0
        self.voz: list[np.ndarray] = []
        self._seguidos = self._silencio = self._n = 0

    def agregar(self, frame: np.ndarray) -> str | None:
        """None = sigue grabando; "listo" = terminaste de hablar; "nada" = no hablaste a tiempo."""
        g = self.g
        self._n += 1
        if self._n <= self._ignorar * _SEG:  # el pitido de "te escucho" no cuenta
            return None
        rms = float(np.sqrt(np.mean((frame / 32768.0) ** 2)))
        es_voz = rms >= self.umbral and self._vad.is_speech(frame.tobytes(), SAMPLE_RATE)
        if not self.voz:
            self._previo.append(frame)
            self._seguidos = self._seguidos + 1 if es_voz else 0
            if self._seguidos >= 4:  # 40 ms de voz seguidos: empezaste a hablar
                self.voz = list(self._previo)
            elif self._n > (g.ignorar_inicio + g.espera_max) * _SEG:
                return "nada"
            return None
        self.voz.append(frame)
        self._silencio = 0 if es_voz else self._silencio + 1
        if self._silencio >= g.silencio_fin * _SEG or len(self.voz) >= g.duracion_max * _SEG:
            return "listo"
        return None

    def audio(self) -> np.ndarray:
        return np.concatenate(self.voz).astype(np.float32) / 32768.0


def _vaciar(q: queue.Queue) -> None:
    while not q.empty():
        q.get_nowait()
