"""Gemma 4 escucha el audio directo (Transformers, en tu GPU). El audio no sale del PC.
Modelos: google/gemma-4-E2B-it (~10 GB en bf16, cabe en la 5060 Ti sin el llama-server encendido), E4B y 12B.
La guía oficial limita cada audio a 30 s; AXIOM graba como mucho 18 s."""
import os
import re
import tempfile
import threading
import wave

import numpy as np

from axiom.voz.stt import SAMPLE_RATE, limpiar, normalizar

INSTRUCCION_AUDIO = (  # prompt de la guía oficial; un contexto en español hacía que repitiera la instrucción
    "Transcribe the following speech segment in its original language. Only output the transcription, with no newlines. "
    "When transcribing numbers, write the digits, i.e. write 1.7 and not one point seven, and write 3 instead of three.")


GIB_PARA_CARGAR = {"E2B": 10.0, "E4B": 12.0}  # E2B medido (~9,5 GiB en bf16); E4B es una estimación sin medir


def motivo(e: Exception) -> str:
    """La causa real: transformers envuelve el error original y la última línea es la que dice qué pasó."""
    lineas = [linea.strip() for linea in str(e).splitlines() if linea.strip()]
    return (lineas[-1] if lineas else type(e).__name__)[:200]


def texto_de_salida(generado) -> str:
    """El pipeline devuelve texto o una lista de mensajes según la versión; el modelo puede dejar marcas de turno."""
    if isinstance(generado, list):
        generado = generado[-1].get("content", "") if generado else ""
    if isinstance(generado, list):  # contenido en partes: [{"type": "text", "text": ...}]
        generado = "".join(p.get("text", "") for p in generado if isinstance(p, dict))
    return re.sub(r"<[^>]+\|>", "", str(generado)).strip()


def _escribir_wav(audio: np.ndarray, ruta: str) -> None:
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(normalizar(audio), -1, 1) * 32767).astype(np.int16).tobytes())


class GemmaAudio:
    def __init__(self, modelo: str = "google/gemma-4-E2B-it"):
        self.modelo = modelo
        self._pipe = None
        self._config = None
        self._lock = threading.Lock()

    def cargar(self):
        """Carga el modelo (tarda decenas de segundos la primera vez). Se llama en segundo plano al elegir este motor."""
        with self._lock:
            if self._pipe is None:
                import torch
                from transformers import GenerationConfig, pipeline

                # Sin VRAM suficiente, Transformers descarga a la CPU y falla con un error de memoria que oculta la causa.
                necesita = GIB_PARA_CARGAR["E2B" if "E2B" in self.modelo else "E4B"]
                if not torch.cuda.is_available():
                    raise RuntimeError("no hay GPU CUDA para Gemma")
                libre = torch.cuda.mem_get_info()[0] / 2**30
                if libre < necesita:
                    raise RuntimeError(f"VRAM libre {libre:.1f} GiB, Gemma necesita ~{necesita:.0f} GiB; "
                                       "el modelo local (llama-server) ocupa la GPU")
                self._pipe = pipeline(task="any-to-any", model=self.modelo, device_map="auto", dtype="auto")
                self._config = GenerationConfig.from_pretrained(self.modelo)
                self._config.max_new_tokens = 96  # una orden corta; el tope evita un bucle de palabras
            return self._pipe

    def transcribir(self, audio: np.ndarray) -> str:
        pipe = self.cargar()
        descriptor, ruta = tempfile.mkstemp(suffix=".wav")
        os.close(descriptor)
        try:
            _escribir_wav(audio, ruta)
            mensajes = [{"role": "user", "content": [
                {"type": "text", "text": INSTRUCCION_AUDIO},
                {"type": "audio", "audio": ruta}]}]
            with self._lock:
                salida = pipe(mensajes, return_full_text=False, generate_kwargs={"generation_config": self._config})
        finally:
            os.remove(ruta)
        return limpiar(texto_de_salida(salida[0]["generated_text"]))
