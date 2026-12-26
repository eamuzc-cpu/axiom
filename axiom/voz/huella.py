"""Tu huella de voz: AXIOM te responde a ti y no a la tele, a un video ni a otra persona que diga «AXIOM».

Portado de OpenUltron (src/ultron/voice_id.py, Apache 2.0, © colaboradores de OpenUltron / OpenJarvis). Modelo:
WeSpeaker ResNet34 entrenado en VoxCeleb (CC BY 4.0, github.com/wenet-e2e/wespeaker), con onnxruntime en la CPU.
Todo local: el audio no sale del PC.

  «aprende mi voz»: las próximas 3 frases que digas (con «AXIOM», palmadas o F9) son la muestra. La huella es el
  promedio de las 3 y queda en data/voz_id/dueno.npy. Desde ahí cada grabación se compara con ella y lo que
  claramente no eres tú se ignora (no se transcribe ni llega al cerebro).
  Sin modelo o sin huella, todos pasan: la función está apagada. Un modelo roto nunca deja sordo a AXIOM.
  Las frases muy cortas («sí», «para», menos de 0,8 s de voz) no se pueden juzgar y pasan siempre."""
import hashlib
import threading
import urllib.request
from functools import lru_cache
from pathlib import Path
from typing import Annotated

import numpy as np

from axiom.herramientas import herramienta

URL = "https://huggingface.co/Wespeaker/wespeaker-voxceleb-resnet34-LM/resolve/main/voxceleb_resnet34_LM.onnx"
SHA256 = "7bb2f06e9df17cdf1ef14ee8a15ab08ed28e8d0ef5054ee135741560df2ec068"
SR = 16000
MIN_VOZ_S = 0.8
MUESTRAS = 3
FRASES = ("AXIOM, ¿cómo va a estar el clima hoy en la tarde?",
          "AXIOM, abre mi correo y léeme el último mensaje que llegó.",
          "AXIOM, pon un temporizador de diez minutos y recuérdame estirar.")


@lru_cache(maxsize=1)
def _banco_mel() -> np.ndarray:
    """Los 80 filtros mel triangulares de Kaldi sobre 256 bandas de la FFT (20 Hz a 8 kHz)."""
    def mel(f):
        return 1127.0 * np.log(1.0 + np.asarray(f) / 700.0)

    bordes = np.linspace(mel(20.0), mel(SR / 2), 82)
    bandas = mel(np.arange(256) * SR / 512)
    bajo, medio, alto = bordes[:-2, None], bordes[1:-1, None], bordes[2:, None]
    return np.maximum(0.0, np.minimum((bandas - bajo) / (medio - bajo), (alto - bandas) / (alto - medio)))


def fbank(audio: np.ndarray) -> np.ndarray:
    """(cuadros, 80) log-mel normalizados por la media, como Kaldi/WeSpeaker. audio: float de -1 a 1 a 16 kHz."""
    x = audio.astype(np.float64) * 32768.0
    n = 1 + (len(x) - 400) // 160
    cuadros = x[np.arange(400)[None, :] + 160 * np.arange(n)[:, None]]
    cuadros -= cuadros.mean(axis=1, keepdims=True)
    cuadros[:, 1:] -= 0.97 * cuadros[:, :-1].copy()
    cuadros[:, 0] *= 0.03
    ventana = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    potencia = np.abs(np.fft.rfft(cuadros * ventana, 512)) ** 2
    rasgos = np.log(np.maximum(potencia[:, :256] @ _banco_mel().T, 1.19e-7))
    return (rasgos - rasgos.mean(axis=0)).astype(np.float32)


def segundos_de_voz(audio: np.ndarray) -> float:
    """Segundos con voz de verdad (cuadros de 20 ms sobre el 15 % del más fuerte): un «sí» en 1,5 s de grabación es
    casi todo silencio, y juzgar el silencio rechazaba al dueño."""
    cuadros = audio[: len(audio) // 320 * 320].reshape(-1, 320)
    if not len(cuadros):
        return 0.0
    rms = np.sqrt((cuadros.astype(np.float64) ** 2).mean(axis=1))
    return float((rms > 0.15 * rms.max()).sum() * 0.02) if rms.max() > 0 else 0.0


class HuellaVoz:
    def __init__(self, carpeta: Path, ajustes=lambda: {}, avisar=print, sesion=None):
        """ajustes: () -> config voz.voz_id ({activo, umbral}). sesion: un modelo falso para las pruebas."""
        self.carpeta = carpeta
        self.modelo = carpeta / "voxceleb_resnet34_LM.onnx"
        self.ruta_huella = carpeta / "dueno.npy"
        self._ajustes, self._avisar = ajustes, avisar
        self._sesion = sesion
        self._huella = None
        self.muestras: list[np.ndarray] | None = None  # aprendiendo: las frases que van

    # ---------- modelo ----------

    def _bajar_modelo(self) -> bool:
        if self.modelo.exists() and hashlib.sha256(self.modelo.read_bytes()).hexdigest() == SHA256:
            return True
        self.carpeta.mkdir(parents=True, exist_ok=True)
        parcial = self.modelo.with_suffix(".parcial")
        try:
            with urllib.request.urlopen(URL, timeout=120) as r:
                parcial.write_bytes(r.read())
        except OSError as e:
            self._avisar(f"[voz] no pude bajar el modelo de huella de voz: {e}")
            return False
        if hashlib.sha256(parcial.read_bytes()).hexdigest() != SHA256:
            parcial.unlink(missing_ok=True)
            self._avisar("[voz] el modelo de huella de voz bajó dañado (no calza su suma de verificación)")
            return False
        parcial.replace(self.modelo)
        return True

    def _modelo_listo(self):
        if self._sesion is None:
            import onnxruntime as ort

            self._sesion = ort.InferenceSession(str(self.modelo), providers=["CPUExecutionProvider"])
        return self._sesion

    def vector(self, audio: np.ndarray) -> np.ndarray:
        """La huella de una grabación: 256 números de largo 1."""
        salida = self._modelo_listo().run(None, {"feats": fbank(audio)[None]})[0][0]
        return salida / np.linalg.norm(salida)

    # ---------- huella ----------

    def huella(self) -> np.ndarray | None:
        if self._huella is None and self.ruta_huella.exists():
            self._huella = np.load(self.ruta_huella)
        return self._huella

    @property
    def activa(self) -> bool:
        return (self._ajustes().get("activo", True) and self.huella() is not None
                and (self._sesion is not None or self.modelo.exists()))

    def parecido(self, audio: np.ndarray) -> float | None:
        """Qué tanto se parece a tu voz (de -1 a 1), o None si no se puede juzgar."""
        if not self.activa or segundos_de_voz(audio) < MIN_VOZ_S:
            return None
        return float(self.vector(audio) @ self.huella())

    def es_del_dueno(self, audio: np.ndarray) -> bool:
        """True salvo que la huella esté activa y la grabación claramente no sea tuya."""
        try:
            puntaje = self.parecido(audio)
        except Exception as e:  # noqa: BLE001 - un modelo roto nunca deja sordo a AXIOM
            self._avisar(f"[voz] la huella de voz falló: {e}")
            return True
        # Medido en OpenUltron: el dueño 0,36-0,54 con el micrófono del escritorio; otras voces ~0,1.
        return puntaje is None or puntaje >= float(self._ajustes().get("umbral", 0.25))

    # ---------- aprender ----------

    def agregar_muestra(self, audio: np.ndarray) -> str:
        """Una frase más mientras aprende. Devuelve qué decirle al usuario."""
        if segundos_de_voz(audio) < 1.5:
            return f"Esa fue muy corta. Repite la frase {len(self.muestras) + 1}: «{FRASES[len(self.muestras)]}»"
        self.muestras.append(audio)
        if len(self.muestras) < MUESTRAS:
            return f"Bien. Ahora la frase {len(self.muestras) + 1}: «{FRASES[len(self.muestras)]}»"
        muestras, self.muestras = self.muestras, None
        promedio = np.mean([self.vector(m) for m in muestras], axis=0)
        self.carpeta.mkdir(parents=True, exist_ok=True)
        np.save(self.ruta_huella, promedio / np.linalg.norm(promedio))
        self._huella = None
        return "Listo, ya conozco tu voz: desde ahora ignoro las voces que no son la tuya (la tele, videos, otras personas)."

    @herramienta(riesgo="seguro")
    def mi_voz(self, accion: Annotated[str, "aprender (las próximas 3 frases del usuario son su muestra), olvidar "
                                            "(vuelve a escuchar a todos) o estado"] = "estado") -> str:
        """Huella de voz: AXIOM responde solo a la voz del usuario e ignora la tele, videos y otras personas. Todo
        local. Para «aprende mi voz», «olvida mi voz», «¿reconoces mi voz?»."""
        accion = accion.strip().lower()
        if accion.startswith("aprend"):
            if not self._bajar_modelo():
                return "No pude bajar el modelo de huella de voz (26 MB, de Hugging Face). Revisa internet y reintenta."
            self.muestras = []
            return ("Bien. Llámame («AXIOM», palmadas o F9) y lee estas 3 frases, una por vez:\n"
                    + "\n".join(f"{i}. {f}" for i, f in enumerate(FRASES, 1)))
        if accion.startswith("olvid"):
            existia = self.ruta_huella.exists()
            self.ruta_huella.unlink(missing_ok=True)
            self._huella, self.muestras = None, None
            return "Olvidé tu huella de voz: vuelvo a escuchar a todos." if existia else "No tenía tu huella de voz."
        if self.muestras is not None:
            return f"Estoy aprendiendo tu voz: van {len(self.muestras)} de {MUESTRAS} frases."
        if self.activa:
            return f"Reconozco tu voz: ignoro las voces que no son la tuya (umbral {self._ajustes().get('umbral', 0.25)})."
        return "No tengo tu huella de voz: escucho a todos. Di «aprende mi voz» para activarla."


def precargar(huella: HuellaVoz) -> None:
    """Carga el modelo en segundo plano para que la primera frase no espere ~1 s."""
    if huella.activa:
        threading.Thread(target=huella._modelo_listo, daemon=True, name="huella-voz").start()
