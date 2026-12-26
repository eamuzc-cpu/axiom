"""Palabra de activación: «AXIOM» despierta a AXIOM sin aplaudir. Todo local, en CPU: openWakeWord saca cada 80 ms
una «huella» de 96 números del audio (su modelo de embeddings, ONNX) y un clasificador chico entrenado para «AXIOM»
(tools/palabra_activacion.py, numpy puro: data/palabra/axiom.npz) mira las últimas 16 huellas (~2 s).

Corre en el mismo hilo que las palmadas (axiom/voz/microfono.py): las dos sirven para despertarlo.

Filtro de fondo: tu «AXIOM» suena más fuerte que lo que hay detrás; una voz en una canción o un video sale al nivel de
todo lo demás. El 29/10 la palabra se disparó 14 veces en 25 min con música sonando: ahora el momento de la palabra
debe sonar `sobre_ambiente` veces más fuerte que la mediana de los últimos 10 s."""
import collections
from pathlib import Path

import numpy as np

HUELLAS = 16  # ~2 s de audio: lo que mira el clasificador
TROZO = 1280  # 80 ms a 16 kHz: openWakeWord calcula una huella por trozo


def puntajes(pesos: dict, ventanas: np.ndarray) -> np.ndarray:
    """(N, 16, 96) -> N puntajes 0-1. La red: 2 capas densas con LayerNorm y ReLU, y una salida sigmoide (la
    misma forma que los modelos de openWakeWord, entrenada en tools/palabra_activacion.py)."""
    x = ventanas.reshape(len(ventanas), -1).astype(np.float32)
    for capa in (1, 2):
        x = x @ pesos[f"w{capa}"] + pesos[f"b{capa}"]
        media, var = x.mean(axis=1, keepdims=True), x.var(axis=1, keepdims=True)
        x = (x - media) / np.sqrt(var + 1e-5) * pesos[f"g{capa}"] + pesos[f"n{capa}"]
        x = np.maximum(x, 0)
    z = (x @ pesos["w3"] + pesos["b3"])[:, 0]
    return 1 / (1 + np.exp(-np.clip(z, -30, 30)))


class DetectorPalabra:
    """procesar(frame de 10 ms, int16) -> True cuando oye la palabra: `seguidos` trozos de 80 ms sobre el umbral.
    Después descansa 2 s (no se dispara dos veces con la misma palabra)."""

    def __init__(self, modelo: Path, umbral: float = 0.0, seguidos: int = 0, sobre_ambiente: float = 2.5):
        """umbral y seguidos: 0 = los que eligió el entrenamiento (guardados en el modelo). sobre_ambiente: 0 = sin
        filtro de fondo."""
        from openwakeword.utils import AudioFeatures

        with np.load(modelo) as datos:
            self.pesos = {k: datos[k] for k in datos.files}
        self.umbral = float(umbral or self.pesos.get("umbral", 0.5))
        self.seguidos = int(seguidos or self.pesos.get("seguidos", 2))
        self.sobre_ambiente = sobre_ambiente
        self._energias: collections.deque = collections.deque(maxlen=125)  # 10 s de trozos: el fondo
        self.descartadas = 0  # las que el filtro de fondo frenó (para el registro y para afinarlo)
        self._rasgos = AudioFeatures(inference_framework="onnx", ncpu=1)
        self._frames: list[np.ndarray] = []
        self._altos = 0
        self._descanso = 0
        self.ultimo = 0.0  # el último puntaje (para probar y para el registro)

    def reiniciar(self) -> None:
        """Tras un pedido: sin restos de lo que se oyó antes (la misma «AXIOM» no lo vuelve a despertar)."""
        self._rasgos.reset()
        self._frames, self._altos, self._descanso = [], 0, 0

    def procesar(self, frame: np.ndarray) -> bool:
        self._frames.append(frame)
        if sum(len(f) for f in self._frames) < TROZO:
            return False
        trozo = np.concatenate(self._frames).astype(np.int16)
        self._frames = []
        self._energias.append(float(np.sqrt(np.mean((trozo / 32768.0) ** 2))))
        self._rasgos(trozo)
        self.ultimo = float(puntajes(self.pesos, self._rasgos.get_features(HUELLAS))[0])
        if self._descanso:
            self._descanso -= 1
            return False
        self._altos = self._altos + 1 if self.ultimo >= self.umbral else 0
        if self._altos >= self.seguidos:
            self._altos = 0
            if not self._sobresale():
                self.descartadas += 1
                return False
            self._descanso = 25  # 25 trozos = 2 s
            return True
        return False

    def _sobresale(self) -> bool:
        """¿El último segundo (donde está la palabra) suena más fuerte que el fondo de los 9 s anteriores?"""
        energias = list(self._energias)
        if self.sobre_ambiente <= 0 or len(energias) < 30:  # apagado, o recién encendido: sin fondo que comparar
            return True
        fondo = float(np.median(energias[:-12]))
        return max(energias[-12:]) >= self.sobre_ambiente * max(fondo, 1e-4)


def crear(ajustes: dict, raiz: Path, avisar=print) -> DetectorPalabra | None:
    """voz.palabra en la config: {activa, modelo, umbral}. None si está apagada o aún no se entrenó."""
    if not ajustes.get("activa", True):
        return None
    modelo = raiz / ajustes.get("modelo", "data/palabra/axiom.npz")
    if not modelo.is_file():
        return None
    try:
        detector = DetectorPalabra(modelo, float(ajustes.get("umbral", 0) or 0),
                                   sobre_ambiente=float(ajustes.get("sobre_ambiente", 2.5)))
    except Exception as e:  # sin openWakeWord o el modelo roto: quedan las palmadas
        avisar(f"[voz] La palabra de activación no cargó ({type(e).__name__}: {e}); sigo con las palmadas.")
        return None
    avisar(f"[voz] Palabra de activación lista: di «AXIOM» (umbral {detector.umbral:.2f}).")
    return detector
