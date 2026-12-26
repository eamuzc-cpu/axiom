"""Detector de doble palmada. Numpy puro, sin modelo: corre siempre con un
costo de CPU despreciable y el audio nunca sale de la máquina.

Una palmada es un transitorio con tres rasgos que la voz no tiene juntos:
  1. ataque brusco: el nivel salta varias veces sobre el ruido de fondo y
     sobre el frame anterior;
  2. banda ancha: buena parte de la energía está sobre 1.5 kHz (las vocales
     y los golpes graves, como un portazo o un bombo, se quedan abajo);
  3. muere rápido: cae a un tercio en menos de 80 ms (voz y música sostienen).

Doble palmada = exactamente dos, separadas 0.12-0.7 s, y ninguna más durante
0.35 s. Una tercera (aplausos, teclado) anula el patrón y abre una "ráfaga"
que se ignora hasta que haya silencio de palmadas.

Los umbrales dependen del micrófono: calibrar con tools/calibrar_palmadas.py."""
from dataclasses import dataclass, field

import numpy as np

SAMPLE_RATE = 16000
FRAME = 160  # 10 ms
_SEG = SAMPLE_RATE / FRAME  # frames por segundo
_VENTANA = np.hanning(FRAME).astype(np.float32)
_CORTE_AGUDOS = int(1500 * FRAME / SAMPLE_RATE)  # bin de 1.5 kHz


@dataclass
class AjustesPalmadas:
    pico_min: float = 0.25  # amplitud mínima (0-1) del golpe
    sobre_ruido: float = 6.0  # nivel RMS vs ruido de fondo
    ataque: float = 3.0  # nivel RMS vs frame anterior
    agudos_min: float = 0.3  # fracción de energía sobre 1.5 kHz
    caida: float = 0.35  # debe caer a esta fracción de su máximo...
    caida_ms: int = 80  # ...antes de este tiempo
    intervalo_min: float = 0.12  # segundos entre la 1ª y la 2ª
    intervalo_max: float = 0.7
    cierre: float = 0.35  # silencio de palmadas exigido tras la 2ª


@dataclass
class _Candidata:
    inicio: int
    nivel: float
    pico: float
    agudos: float


@dataclass
class DetectorPalmadas:
    ajustes: AjustesPalmadas = field(default_factory=AjustesPalmadas)
    diagnostico: list | None = None  # si es una lista, guarda cada transitorio evaluado

    def __post_init__(self):
        self._t = 0
        self._ruido = 0.002  # pieza silenciosa típica; se ajusta solo en ~2 s
        self._rms_previo = 0.0
        self._candidata: _Candidata | None = None
        self._palmadas: list[int] = []
        self._rafaga_hasta = -1

    @property
    def ruido(self) -> float:
        """RMS del ruido de fondo (0-1), estimado mientras espera palmadas: lo usa Frase para el fin de frase."""
        return self._ruido

    def procesar(self, frame: np.ndarray) -> bool:
        """Recibe 10 ms de audio (int16 o float -1..1). True cuando se completa una doble palmada."""
        x = frame.astype(np.float32).ravel()
        if frame.dtype == np.int16:
            x /= 32768.0
        rms = float(np.sqrt(np.mean(x * x)) + 1e-9)
        t = self._t
        self._t += 1
        a = self.ajustes

        if self._candidata is not None:
            c = self._candidata
            if rms > c.nivel:
                c.nivel, c.pico = rms, max(c.pico, float(np.max(np.abs(x))))
                c.agudos = _agudos(x)
            if rms < c.nivel * a.caida:
                self._resolver(c, palmada=c.agudos >= a.agudos_min)
            elif (t - c.inicio) * 1000 / _SEG > a.caida_ms:
                self._resolver(c, palmada=False)  # sonido sostenido: voz, música, golpe con eco
        elif self._es_ataque(x, rms):
            self._candidata = _Candidata(t, rms, float(np.max(np.abs(x))), _agudos(x))
        else:
            # Ruido de fondo: baja rápido, sube lento (~2 s), así un golpe no lo infla.
            k = 0.1 if rms < self._ruido else 0.005
            self._ruido += k * (rms - self._ruido)

        self._rms_previo = rms
        return self._patron(t)

    def _es_ataque(self, x: np.ndarray, rms: float) -> bool:
        a = self.ajustes
        return (
            float(np.max(np.abs(x))) >= a.pico_min
            and rms >= self._ruido * a.sobre_ruido
            and rms >= self._rms_previo * a.ataque
        )

    def _resolver(self, c: _Candidata, palmada: bool) -> None:
        self._candidata = None
        if self.diagnostico is not None:
            self.diagnostico.append(
                {"t": c.inicio / _SEG, "pico": c.pico, "sobre_ruido": c.nivel / self._ruido, "agudos": c.agudos, "palmada": palmada}
            )
        if not palmada:
            return
        a = self.ajustes
        if c.inicio <= self._rafaga_hasta:
            self._rafaga_hasta = c.inicio + int(a.intervalo_max * _SEG)
            return
        if len(self._palmadas) == 2:  # tercera antes del cierre: aplausos o teclado
            self._palmadas = []
            self._rafaga_hasta = c.inicio + int(a.intervalo_max * _SEG)
            return
        if self._palmadas:
            separacion = (c.inicio - self._palmadas[0]) / _SEG
            if separacion < a.intervalo_min:
                return  # eco de la misma palmada
            if separacion > a.intervalo_max:
                self._palmadas = []
        self._palmadas.append(c.inicio)

    def _patron(self, t: int) -> bool:
        a = self.ajustes
        if len(self._palmadas) == 1 and (t - self._palmadas[0]) / _SEG > a.intervalo_max:
            self._palmadas = []
        # Si hay un golpe en evaluación dentro de la ventana de cierre, puede ser una tercera: esperar.
        pendiente = self._candidata is not None and len(self._palmadas) == 2 and (
            (self._candidata.inicio - self._palmadas[1]) / _SEG < a.cierre
        )
        if len(self._palmadas) == 2 and not pendiente and (t - self._palmadas[1]) / _SEG >= a.cierre:
            self._palmadas = []
            return True
        return False


def calibrar(audio: np.ndarray) -> tuple[float | None, list[dict]]:
    """audio int16 mono a 16 kHz con varias dobles palmadas -> (pico_min sugerido o None, golpes evaluados).
    Sugerido = mitad de la mediana de tus palmadas: deja margen si aplaudes más suave o más lejos."""
    golpes: list[dict] = []
    detector = DetectorPalmadas(AjustesPalmadas(pico_min=0.02, sobre_ruido=3, agudos_min=0), golpes)  # bajo: ver TODOS
    for n in range(len(audio) // FRAME):
        detector.procesar(audio[n * FRAME:(n + 1) * FRAME])
    picos = [g["pico"] for g in golpes if g["palmada"] and g["agudos"] >= 0.2]
    return (round(max(0.05, 0.5 * float(np.median(picos))), 2) if picos else None), golpes


def _agudos(x: np.ndarray) -> float:
    espectro = np.abs(np.fft.rfft(x * _VENTANA)) ** 2
    total = float(espectro.sum()) + 1e-12
    return float(espectro[_CORTE_AGUDOS:].sum()) / total
