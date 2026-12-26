"""Transcripción local con faster-whisper. El audio nunca sale del PC.

Medido 2026-10-15 (i5-12400, frases típicas de AXIOM con ruido y banda de Bluetooth):
  small en CPU:           18-20 % de palabras mal, ~3 s por frase
  large-v3-turbo en CPU:  11 %, ~15 s por frase (demasiado lento)
  large-v3-turbo en GPU:  el mismo 11 %, en una fracción de segundo
Para la GPU, cuBLAS/cuDNN de CUDA 12 vienen como paquetes pip (nvidia-cublas-cu12,
nvidia-cudnn-cu12). Si la GPU falla, cae solo a small en CPU.

Sin prompt inicial: con "AXIOM, Axi, ComfyUI..." como prompt, Whisper escribía
"AXIOM, AXIOM.cpp" sobre el silencio (visto en vivo y medido). El filtro de voz
(Silero) quita el silencio antes de transcribir."""
import functools
import importlib.util
import os
import re
import threading
import time
import wave
from datetime import datetime
from pathlib import Path

import numpy as np

from axiom import carpetas

# Frases que Whisper inventa sobre silencio o ruido (vienen de subtítulos de YouTube).
_ALUCINACIONES = ("amara.org", "gracias por ver", "suscríbete", "subtítulos realizados")
# Si TODO lo transcrito son estas palabras, era ruido ("Gracias. Gracias." sobre nada: visto el 15/10).
_RELLENO = {"gracias", "muchas", "chao", "adiós", "adios", "ok", "mm", "mmm", "eh", "ah", "um", "hmm", "uh"}
# Filtro de voz (Silero) menos estricto que el de fábrica (0,5): con audífonos Bluetooth borraba frases enteras.
_VAD = {"threshold": 0.35, "min_silence_duration_ms": 600, "speech_pad_ms": 300}
SAMPLE_RATE = 16000


def banda_angosta(audio: np.ndarray) -> bool:
    """¿Audio "de teléfono"? (casi nada sobre 3,5 kHz: audífonos Bluetooth en manos libres). Medido el 15/10 con
    la voz real del usuario: con ese audio Whisper erró 85 % de las palabras; ahí no sirve ni de respaldo."""
    espectro = np.abs(np.fft.rfft(audio)) ** 2
    frec = np.fft.rfftfreq(len(audio), 1 / SAMPLE_RATE)
    total = float(espectro.sum())
    return total > 1e-9 and float(espectro[frec > 3500].sum()) < 0.005 * total  # silencio puro: no se sabe


def normalizar(audio: np.ndarray) -> np.ndarray:
    """Sube el volumen hasta que el pico quede en 0,9 (tope x10): el micrófono Bluetooth llega bajito."""
    pico = float(np.max(np.abs(audio))) if len(audio) else 0.0
    return audio if pico < 1e-4 else (audio * min(10.0, 0.9 / pico)).astype(np.float32)


def limpiar(texto: str) -> str:
    bajo = texto.lower()
    palabras = re.findall(r"\w+", bajo)
    if any(a in bajo for a in _ALUCINACIONES) or (palabras and set(palabras) <= _RELLENO):
        return ""
    return texto


INSTRUCCION_GEMINI = (
    "Transcribe exactamente lo que dice este audio en español de Chile. Es una orden hablada para un asistente "
    "de PC llamado Axi o AXIOM; puede nombrar VRAM, GPU, YouTube, YouTube Music, ComfyUI, Netflix, Gemini, Claude, "
    "Obsidian, Steam, Chrome, PowerShell. Responde solo con el texto dicho, sin comillas. Si no se oye una voz "
    "clara, responde exactamente: (vacío)")


# Si el modelo elegido está saturado (503), sin cuota (429) o rechaza el pedido (400), se prueban estos antes
# de caer a Whisper. Visto el 15/10: 11 de 12 pedidos fallaron con un solo modelo (503 "high demand").
RESPALDO_GEMINI = ("gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-flash-latest")
TIEMPO_GEMINI = 6  # s por intento; antes 20 s de espera hacían un pedido de 22 s
PRESUPUESTO_GEMINI = 12  # s en total probando modelos; después, Whisper


def transcribir_gemini(audio: np.ndarray, clave: str, modelo: str = "gemini-3.1-flash-lite",
                       sin_pensar: bool = True) -> str:
    """Medido el 15/10 con voz tipo audífono Bluetooth (banda de teléfono + ruido): 5 % de palabras mal vs 17 %
    de Whisper turbo, y acierta VRAM y ComfyUI; pero tarda ~2,2 s (Whisper 0,4 s) y el audio sale del PC."""
    import base64
    import io
    import json
    import urllib.error
    import urllib.request

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(normalizar(audio), -1, 1) * 32767).astype(np.int16).tobytes())
    generacion = {"temperature": 0, **({"thinkingConfig": {"thinkingBudget": 0}} if sin_pensar else {})}
    cuerpo = {"contents": [{"parts": [{"text": INSTRUCCION_GEMINI}, {"inline_data": {
                  "mime_type": "audio/wav", "data": base64.b64encode(buffer.getvalue()).decode()}}]}],
              "generationConfig": generacion}
    pedido = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent",
        data=json.dumps(cuerpo).encode(), method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": clave})  # en cabecera: la clave no queda en errores
    try:
        with urllib.request.urlopen(pedido, timeout=TIEMPO_GEMINI) as r:
            datos = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 400 and sin_pensar:  # algunos modelos (pro) no aceptan apagar el razonamiento
            return transcribir_gemini(audio, clave, modelo, sin_pensar=False)
        raise
    texto = "".join(p.get("text", "") for p in datos["candidates"][0]["content"].get("parts", [])).strip()
    return "" if texto.strip("() .").lower() in ("vacío", "vacio", "") else texto


def guardar_wav(audio: np.ndarray, carpeta: Path, maximo: int = 30) -> Path:
    """Guarda lo grabado (para depurar la transcripción con tu voz real) y deja solo los últimos `maximo`."""
    carpeta.mkdir(parents=True, exist_ok=True)
    # Windows da la misma hora a dos grabaciones seguidas: sin ruta_libre la segunda pisaba a la primera.
    ruta = carpetas.ruta_libre(carpeta / f"{datetime.now():%Y%m%d-%H%M%S-%f}.wav")
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())
    for viejo in sorted(carpeta.glob("*.wav"))[:-maximo]:
        viejo.unlink(missing_ok=True)
    return ruta


@functools.cache  # Whisper puede volver a cargar: no repetir las carpetas en PATH
def _bibliotecas_cuda() -> None:
    spec = importlib.util.find_spec("nvidia")
    for base in (spec.submodule_search_locations if spec else []):
        for carpeta in Path(base).glob("*/bin"):
            os.add_dll_directory(str(carpeta))
            os.environ["PATH"] = f"{carpeta}{os.pathsep}{os.environ.get('PATH', '')}"  # ctranslate2 las busca por PATH


class Transcriptor:
    def __init__(self, modelo: str = "small", dispositivo: str = "cpu", computo: str = "int8", idioma: str = "es",
                 motor: str = "local", modelo_gemini: str = "gemini-3.1-flash-lite",
                 modelo_gemma_audio: str = "google/gemma-4-E2B-it", modelo_correccion: str = "gemma-4-12b",
                 fijo: bool = False):
        from axiom.vram import Liberador

        self._args = (modelo, dispositivo, computo)
        # Regla de la VRAM (axiom/vram.py): Whisper (~1,2 GB) carga al usar el micrófono y Gemma (~10 GB) al escuchar;
        # los dos se sueltan tras gpu.liberar_tras_s sin uso.
        # fijo (voz.stt.fijo, pedido 2026-12-21): Whisper queda cargado. Recargarlo costaba 9-28 s por pedido y
        # transcribir solo 0,6 s. Lo sueltan igual ComfyUI y el modo gamer (soltar_whisper directo).
        self.fijo = fijo
        self._liberar_whisper = Liberador(self.soltar_whisper if not fijo else lambda: None)
        self._liberar_gemma = Liberador(self.soltar_gemma,
                                        ocupado=lambda: self._gemma is not None and self._gemma._lock.locked())
        self._hilo: threading.Thread | None = None
        # local (Whisper) | local-corregido (Whisper + Gemma corrige el texto) | gemini (nube) | gemma-audio (Gemma escucha)
        self.motor = motor
        self.modelo_gemini = modelo_gemini
        self.modelo_gemma_audio = modelo_gemma_audio
        self.modelo_correccion = modelo_correccion
        self._gemma = None  # GemmaAudio, se crea al elegir el motor gemma-audio
        self._aviso_correccion = False  # el aviso de "Gemma no respondió" sale una vez, no en cada frase
        self._gemini_bueno: str | None = None  # el último modelo de Gemini que respondió
        self._idioma = idioma
        self._modelo = None
        self._lock = threading.Lock()
        self.descripcion = f"{modelo} ({dispositivo})"
        self.avisar = print  # la app lo manda también al registro
        self.sin_filtro = False  # la última transcripción necesitó la pasada sin filtro de voz
        self.uso = "whisper"  # qué transcribió la última vez (whisper | gemini), para el registro

    def precargar(self) -> None:
        """Al arrancar: nada en la VRAM (regla de la VRAM), salvo Whisper si es fijo. Gemma carga al usar el micrófono."""
        if self.fijo and self.usa_whisper():
            self.preparar()

    def usa_whisper(self) -> bool:
        """¿Whisper transcribe de primera? Con Gemini (con clave) o Gemma es solo el respaldo: carga si hace falta."""
        return self.motor in ("local", "local-corregido") or (self.motor == "gemini" and not os.environ.get("GEMINI_API_KEY"))

    def preparar(self) -> None:
        """Al empezar a grabar (palmadas, botón o atajo): Whisper (o Gemma, si es la que escucha) carga mientras hablas."""
        self._liberar_whisper.usar()
        if self.motor == "gemma-audio" and (self._gemma is None or self._gemma._pipe is None):
            self.precargar_gemma()
        if self.usa_whisper() and self._modelo is None and not (self._hilo and self._hilo.is_alive()):
            self._hilo = threading.Thread(target=self._cargar, daemon=True, name="stt-carga")
            self._hilo.start()

    def soltar_whisper(self) -> bool:
        """Libera la VRAM de Whisper (lo llama solo el Liberador tras gpu.liberar_tras_s sin uso, o ComfyUI y el modo
        gamer). Una transcripción en curso guarda su propia referencia: termina bien y recién ahí se libera."""
        import gc

        with self._lock:
            if self._modelo is None:
                return False
            self._modelo = None
        gc.collect()
        return True

    def precargar_gemma(self) -> None:
        """Carga Gemma para escuchar el audio (al usar el micrófono o al cambiar a este motor)."""
        from axiom.voz.gemma_audio import GemmaAudio

        if self._gemma is None:
            self._gemma = GemmaAudio(self.modelo_gemma_audio)
        threading.Thread(target=self._cargar_gemma, daemon=True, name="gemma-carga").start()

    def soltar_gemma(self) -> None:
        """Libera la VRAM de Gemma: tras gpu.liberar_tras_s sin escuchar (regla de la VRAM), al cambiar de motor, o
        por ComfyUI y el modo gamer."""
        import gc
        import sys

        self._liberar_gemma.cancelar()
        self._gemma = None
        gc.collect()
        torch = sys.modules.get("torch")  # si nunca se cargó torch, no hay VRAM que liberar
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()

    def _cargar_gemma(self) -> None:
        from axiom.voz.gemma_audio import motivo

        try:
            self._gemma.cargar()
            self._liberar_gemma.usar()  # cargada y sin usar tampoco se queda
        except Exception as e:
            self.avisar(f"[voz] Gemma no cargó: {motivo(e)}. Uso Whisper.")

    def cerrar(self) -> None:
        """Espera a que termine la carga: cortarla a la mitad al salir hace caer el proceso."""
        if getattr(self, "_hilo", None):
            self._hilo.join(timeout=120)

    def _cargar(self):
        with self._lock:
            if self._modelo is None:
                from faster_whisper import WhisperModel

                modelo, dispositivo, computo = self._args
                if dispositivo == "cuda":
                    _bibliotecas_cuda()
                    try:
                        self._modelo = WhisperModel(modelo, device="cuda", compute_type=computo)
                        list(self._modelo.transcribe(np.zeros(16000, np.float32), language=self._idioma)[0])  # carga cuDNN ya, no en tu primer pedido
                    except Exception as e:
                        self.avisar(f"[voz] La GPU no pudo transcribir ({e}); uso small en CPU.")
                        self._modelo, self.descripcion = WhisperModel("small", device="cpu", compute_type="int8"), "small (cpu, respaldo)"
                else:
                    self._modelo = WhisperModel(modelo, device=dispositivo, compute_type=computo)
                self._liberar_whisper.usar()
            return self._modelo

    def transcribir(self, audio: np.ndarray) -> str:
        self.sin_filtro = False
        self.uso = "whisper"
        if self.motor == "gemma-audio":
            try:
                if self._gemma is None:
                    self.precargar_gemma()
                self.uso = f"gemma {self.modelo_gemma_audio.rsplit('/', 1)[-1]}"
                texto = self._gemma.transcribir(audio)
                self._liberar_gemma.usar()  # el plazo para soltarla corre desde que terminó
                return texto
            except Exception as e:  # sin VRAM, modelo sin bajar o error de Transformers: Whisper responde
                from axiom.voz.gemma_audio import motivo

                self.avisar(f"[voz] Gemma no pudo escuchar: {motivo(e)}. Uso Whisper.")
        if self.motor == "gemini" and os.environ.get("GEMINI_API_KEY"):
            inicio, fallas = time.monotonic(), []
            # Primero el que funcionó la última vez: no perder segundos en uno saturado en cada pedido.
            for modelo in dict.fromkeys(m for m in (self._gemini_bueno, self.modelo_gemini, *RESPALDO_GEMINI) if m):
                if time.monotonic() - inicio > PRESUPUESTO_GEMINI:
                    break
                try:
                    texto = limpiar(transcribir_gemini(audio, os.environ["GEMINI_API_KEY"], modelo))
                    self.uso = modelo
                    if texto or float(np.max(np.abs(audio))) < 0.03:
                        self._gemini_bueno = modelo
                        return texto
                    # flash-lite contesta "(vacío)" con voz bajita que 3.5-flash sí entiende (visto 15/10 23:53):
                    # vacío con audio claro = ese modelo no sirvió, probar el siguiente.
                    fallas.append(f"{modelo}: vacío")
                    continue
                except Exception as e:  # saturado, sin cuota o sin internet: el siguiente modelo
                    fallas.append(f"{modelo}: {str(e)[:60]}")
            self._gemini_bueno = None
            if fallas and all("vacío" in f for f in fallas):
                return ""  # todos oyeron lo mismo: no había voz clara
            if banda_angosta(audio):
                # Whisper con audio de teléfono inventa ("Crea unilasso y unilasso..."): mejor pedir que repitas.
                self.uso = "nadie (Google saturado)"
                self.avisar("[voz] Google está saturado y con este micrófono Whisper se equivoca: repítelo en unos segundos.")
                return ""
            self.avisar(f"[voz] Gemini no pudo transcribir ({'; '.join(fallas)}); uso Whisper local.")
        audio = normalizar(audio)
        modelo = self._cargar()
        self.uso = f"whisper {self._args[0]}"

        def pasada(con_filtro: bool) -> str:
            segmentos, _ = modelo.transcribe(audio, language=self._idioma, vad_filter=con_filtro,
                                             vad_parameters=_VAD if con_filtro else None, condition_on_previous_text=False)
            return " ".join(s.text.strip() for s in segmentos).strip()

        texto = pasada(True)
        if not texto and len(audio) >= 0.8 * SAMPLE_RATE:
            # El filtro descartó todo: el 15/10 borró 9 de 13 pedidos dichos por audífonos Bluetooth
            # (la transcripción "terminaba" en 15 ms). Segunda pasada sin filtro; limpiar() quita lo inventado.
            texto = pasada(False)
            self.sin_filtro = True
        texto = limpiar(texto)
        self._liberar_whisper.usar()  # el plazo para soltarlo corre desde que terminó
        if self.motor == "local-corregido" and texto:
            texto = self._corregir(texto)
        return texto

    def _corregir(self, texto: str) -> str:
        """Gemma corrige el texto de Whisper. Sin el modelo local encendido, queda el texto de Whisper."""
        from axiom.voz.correccion import corregir

        try:
            corregido = corregir(texto, self.modelo_correccion)
        except Exception as e:
            if not self._aviso_correccion:
                self._aviso_correccion = True
                self.avisar(f"[voz] Gemma no corrigió la frase ({str(e)[:60]}); uso el texto de Whisper. "
                            "Enciende el modelo local.")
            return texto
        self._aviso_correccion = False
        if corregido != texto:
            self.uso += " + gemma"
        return corregido
