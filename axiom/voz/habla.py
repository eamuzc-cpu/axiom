"""Habla. El motor se elige en Configuración (habla.motor):
  edge:   Edge TTS (voz neuronal de Microsoft, gratis, necesita internet; ~1-3 s por frase, todo es red)
  kokoro: Kokoro-82M en tu GPU (~0,2 s por frase, sin internet); mientras carga o con ComfyUI abierto, la misma voz
          por la CPU (~0,5 s por cada segundo de audio)
  qwen:   Qwen3-TTS 0.6B en tu GPU con faster-qwen3-tts, clona la voz de un audio de referencia (~1,2 s por frase)
y si el elegido falla, el siguiente (pedido 2026-10-30: Qwen primero, después Kokoro, recién después Edge): Kokoro en
la GPU (con Qwen queda cargado al lado), Kokoro en la CPU, Edge, y al final la voz de Windows (SAPI).
Kokoro (GPU) y Qwen corren en otro proceso con su propio venv (.venv-voz, axiom/voz/motor_gpu.py).
`hablando` queda activo mientras suena, y el micrófono lo usa para no oírse.

Mejoras: la respuesta suena frase a frase (la siguiente se sintetiza mientras suena la actual), los números y siglas
se leen en palabras, lo largo se corta en una frase completa, las frases ya dichas quedan en caché en disco, y la
velocidad, el tono y el volumen se ajustan en Configuración."""
import asyncio
import base64
import hashlib
import json
import queue
import re
import subprocess
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import sounddevice as sd
from num2words import num2words

from axiom.voz import PORTAUDIO

COLA_ECO = 0.4  # reverberación del cuarto tras cortar el parlante
MAX_CARACTERES = 700  # lo largo se lee en pantalla, no se recita
CACHE_MAX = 300  # frases guardadas; se borran las más viejas
FRECUENCIA = 24000  # lo que devuelve Edge TTS tras convertirlo (Kokoro y Qwen ya salen a 24 kHz)
COLA_SILENCIO_S = 0.6  # silencio mínimo al final de cada frase de los motores locales (ver Voz._con_cola)
MOTORES = ("edge", "kokoro", "qwen")
VOCES_KOKORO = ("em_alex", "ef_dora", "em_santa")  # las de español de Kokoro v1.0
RAIZ = Path(__file__).resolve().parents[2]
KOKORO_CPU = RAIZ / "data" / "modelos" / "kokoro"
_KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
TEXTO_REFERENCIA = ("Hola, soy tu asistente. Hoy revisé tus correos, ordené la agenda de la semana y te dejé anotado "
                    "lo pendiente para que no se te olvide nada.")

_SIGLAS = {"VRAM": "ve ram", "GPU": "ge pe u", "CPU": "ce pe u", "ComfyUI": "comfi ui", "USD": "dólares", "CLP": "pesos chilenos"}
_UNIDADES = {"MiB": "mebibytes", "GiB": "gibibytes", "MB": "megabytes", "GB": "gigabytes", "KB": "kilobytes",
             "TB": "terabytes", "kHz": "kilohercios", "Hz": "hercios", "ms": "milisegundos", "%": "por ciento",
             "°C": "grados Celsius"}
# 15 876 / 15.876 (miles) o 1,7 / 1.7 (decimal)
_NUMERO = r"\d{1,3}(?:[ .]\d{3})+(?:,\d+)?|\d+(?:[,.]\d+)?"


def _palabras(numero: str) -> str:
    """«15 876» -> «quince mil ochocientos setenta y seis»; «1,7» -> «uno coma siete» (decimal de Chile)."""
    if re.fullmatch(r"\d{1,3}(?:[ .]\d{3})+(?:,\d+)?", numero):  # separadores de miles: fuera
        entero, coma, decimal = numero.partition(",")
        numero = re.sub(r"[ .]", "", entero) + (f".{decimal}" if coma else "")
    elif "," in numero:
        numero = numero.replace(",", ".")
    texto = num2words(float(numero) if "." in numero else int(numero), lang="es")
    return texto.replace(" punto ", " coma ")


def normalizar_voz(texto: str) -> str:
    """Lo que se escribe en pantalla no siempre se dice bien: siglas, unidades y números pasan a palabras."""
    for sigla, dicha in _SIGLAS.items():
        texto = re.sub(rf"\b{re.escape(sigla)}\b", dicha, texto)
    unidad = re.compile(rf"({_NUMERO})\s?({'|'.join(map(re.escape, _UNIDADES))})(?!\w)")
    texto = unidad.sub(lambda m: f"{_palabras(m.group(1))} {_UNIDADES[m.group(2)]}", texto)
    return re.sub(rf"({_NUMERO})", lambda m: _palabras(m.group(1)), texto)


def para_voz(texto: str) -> str:
    """Saca markdown, código y URLs: se escriben en pantalla, no se dicen."""
    texto = re.sub(r"```.*?```", " (código en pantalla) ", texto, flags=re.S)
    texto = re.sub(r"https?://\S+", "el enlace", texto)
    texto = re.sub(r"[*_`#>|]", "", texto)
    texto = re.sub(r"\s+", " ", texto).strip()
    return " ".join(limitar(partir_frases(normalizar_voz(texto))))


def partir_frases(texto: str) -> list[str]:
    """Frases completas. Un fragmento corto (sin verbo, p. ej. «Listo.») se pega a la frase anterior: si no, suena cortado."""
    frases: list[str] = []
    for trozo in re.split(r"(?<=[.!?;:])\s+", texto.strip()):
        if not trozo:
            continue
        if frases and len(trozo) < 20:
            frases[-1] += " " + trozo
        else:
            frases.append(trozo)
    return frases


def limitar(frases: list[str]) -> list[str]:
    """Hasta MAX_CARACTERES, cortando entre frases. Solo si la primera frase ya es enorme se corta en una palabra."""
    elegidas, total = [], 0
    for frase in frases:
        if total + len(frase) > MAX_CARACTERES:
            if not elegidas:
                corte = frase[:MAX_CARACTERES].rsplit(" ", 1)[0]
                elegidas.append(corte)
            break
        elegidas.append(frase)
        total += len(frase) + 1
    return elegidas


def _clave(texto: str, voz: str, prosodia: dict) -> str:
    return hashlib.sha256(f"{voz}|{prosodia}|{texto}".encode()).hexdigest()


def _podar(carpeta: Path) -> None:
    archivos = sorted(carpeta.glob("*.npy"), key=lambda p: p.stat().st_mtime)
    for viejo in archivos[:-CACHE_MAX]:
        viejo.unlink(missing_ok=True)


class MotorGPU:
    """El proceso de voz en la GPU (axiom/voz/motor_gpu.py con .venv-voz). Arranca y carga el modelo en segundo plano:
    mientras tanto habla el respaldo. Con ComfyUI abierto no arranca (regla de la GPU, axiom/gpu_comfy.py)."""
    INTENTOS = 3  # arranques fallidos antes de dejar de insistir (p. ej. sin VRAM): hasta que cambies la voz

    def __init__(self, raiz: Path = RAIZ):
        from axiom.vram import Liberador

        self._python = raiz / ".venv-voz" / "Scripts" / "python.exe"
        self._log = raiz / "logs" / "voz_gpu.log"
        self._proceso: subprocess.Popen | None = None
        self.listo = threading.Event()
        self._arrancando = threading.Event()
        self._io = threading.Lock()
        self._fallos = 0
        # Regla de la VRAM (axiom/vram.py): sin frases por gpu.liberar_tras_s, el proceso se cierra y suelta ~3,5 GB.
        self._liberador = Liberador(self.soltar, ocupado=self._io.locked)

    def disponible(self) -> bool:
        return self._python.exists()

    def preparar(self, preparar: dict) -> None:
        """No bloquea. preparar = {"preparar": "kokoro", ...}: lo que el proceso carga antes del primer pedido."""
        if self.listo.is_set() or self._arrancando.is_set() or self._fallos >= self.INTENTOS or not self.disponible():
            return
        self._arrancando.set()
        threading.Thread(target=self._arrancar, args=(preparar,), daemon=True, name="voz-gpu").start()

    def _arrancar(self, preparar: dict) -> None:
        from axiom import gpu_comfy
        from axiom.cerebros.openai_compat import _atar_a_axiom

        try:
            if gpu_comfy.abierto():
                return  # ComfyUI tiene la GPU: la voz sigue por la CPU y se vuelve a probar en la próxima frase
            self._log.parent.mkdir(parents=True, exist_ok=True)
            with open(self._log, "ab") as log:
                self._proceso = subprocess.Popen([str(self._python), str(Path(__file__).with_name("motor_gpu.py"))],
                                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                                 creationflags=subprocess.CREATE_NO_WINDOW)
            _atar_a_axiom(self._proceso.pid)  # si AXIOM se cae, Windows cierra también este proceso y su VRAM
            respuesta = self._pedir(preparar, espera=600)  # la 1.ª vez descarga el modelo (~0,3 o ~2 GB)
            if not respuesta.get("listo"):
                raise RuntimeError(respuesta.get("error") or "no cargó")
            self.listo.set()
            self._fallos = 0
            self._liberador.usar()  # cargado y sin usar tampoco se queda: corre el plazo
        except Exception as e:
            if self._proceso is not None:  # si no, lo cerró soltar() (ComfyUI pidió la GPU): eso no es una falla
                self._fallos += 1
                try:
                    with open(self._log, "a", encoding="utf-8") as log:
                        log.write(f"\n[AXIOM {time.strftime('%Y-%m-%d %H:%M:%S')}] {preparar.get('preparar')} no cargó "
                                  f"(intento {self._fallos} de {self.INTENTOS}): {e}\n")
                except OSError:
                    pass
            self.soltar()
        finally:
            self._arrancando.clear()

    def sintetizar(self, pedido: dict, espera: float = 180) -> tuple[np.ndarray, int]:
        self._liberador.usar()
        r = self._pedir(pedido, espera)
        if "error" in r:
            raise RuntimeError(r["error"])
        return np.frombuffer(base64.b64decode(r["pcm"]), dtype=np.float32), int(r["sr"])

    def _pedir(self, pedido: dict, espera: float) -> dict:
        with self._io:
            proceso = self._proceso
            if proceso is None or proceso.poll() is not None:
                raise RuntimeError("el proceso de voz no está corriendo")
            vigia = threading.Timer(espera, proceso.kill)  # colgado: se mata y readline vuelve vacío
            vigia.start()
            try:
                proceso.stdin.write((json.dumps(pedido) + "\n").encode())
                proceso.stdin.flush()
                linea = proceso.stdout.readline()
            finally:
                vigia.cancel()
        if not linea:
            raise RuntimeError("el proceso de voz se cerró")
        return json.loads(linea)

    def vivo(self) -> bool:
        return self._proceso is not None and self._proceso.poll() is None

    def soltar(self) -> bool:
        """Cierra el proceso y suelta su VRAM. Devuelve si estaba corriendo."""
        self._liberador.cancelar()
        self.listo.clear()
        proceso, self._proceso = self._proceso, None
        if proceso is None or proceso.poll() is not None:
            return False
        proceso.kill()
        return True


class Voz:
    def __init__(self, voz_edge: str = "es-CL-CatalinaNeural", velocidad_pct: int = 0, tono_hz: int = 0,
                 volumen_pct: int = 0, cache: Path | None = None, motor: str = "edge", voz_kokoro: str = "em_alex",
                 referencia: Path | None = None, gpu: MotorGPU | None = None):
        self.voz_edge = voz_edge
        self.motor = motor if motor in MOTORES else "edge"
        self.voz_kokoro = voz_kokoro if voz_kokoro in VOCES_KOKORO else "em_alex"
        self.referencia = referencia or RAIZ / "data" / "voz" / "referencia.wav"  # Qwen clona esta voz
        self._gpu = gpu or MotorGPU()
        self.sin_gpu = False  # modo gamer: la voz va por la CPU hasta que salgas del juego
        self._kokoro_cpu = None
        self.hablando = threading.Event()
        self._callar = threading.Event()
        self.nivel = 0.0  # volumen 0-1 de lo que está sonando (lo lee el orbe)
        self._cache = cache
        self._base = (int(velocidad_pct), int(tono_hz), int(volumen_pct))
        self._prosodia: dict = {}
        self._velocidad = 1.0
        self.ajustar_modo(0, 0)
        self._sintesis = ThreadPoolExecutor(max_workers=1, thread_name_prefix="voz-sintesis")  # una frase a la vez

    def ajustar_modo(self, velocidad_extra: int, tono_extra: int) -> None:
        """El modo de personalidad suma su ritmo a la voz base (Axi más vivo, AXIOM más sobrio)."""
        velocidad, tono, volumen = self._base
        self._prosodia = {"rate": f"{velocidad + velocidad_extra:+d}%", "pitch": f"{tono + tono_extra:+d}Hz",
                          "volume": f"{volumen:+d}%"}
        self._velocidad = max(0.5, 1 + (velocidad + velocidad_extra) / 100)  # Kokoro: sin tono, solo velocidad

    @classmethod
    def desde_config(cls, habla: dict, cache: Path) -> "Voz":
        voz = cls(habla.get("voz_edge", "es-CL-CatalinaNeural"), habla.get("velocidad_pct", 0), habla.get("tono_hz", 0),
                  habla.get("volumen_pct", 0), cache, habla.get("motor", "edge"), habla.get("voz_kokoro", "em_alex"),
                  RAIZ / habla["qwen_referencia"] if habla.get("qwen_referencia") else None)
        return voz  # sin precargar: por la regla de la VRAM carga al llegar un pedido (preparar) y se suelta después

    def preparar(self) -> None:
        """Kokoro o Qwen: carga el modelo en la GPU en segundo plano (al llegar un pedido que se dirá en voz alta);
        mientras carga habla el respaldo. Se suelta solo tras gpu.liberar_tras_s sin frases (axiom/vram.py)."""
        if self.motor == "edge" or self.sin_gpu:
            return
        if self.motor == "qwen":  # y Kokoro al lado (+0,7 GB): si Qwen falla, Kokoro entra al tiro y no en frío
            threading.Thread(target=lambda: self._gpu.preparar({"preparar": ["qwen", "kokoro"], "voz": self.voz_kokoro,
                                                                **self._clon()}),
                             daemon=True, name="voz-referencia").start()  # la referencia puede tener que grabarse con Edge
        else:
            self._gpu.preparar({"preparar": "kokoro"})

    def soltar_gpu(self) -> bool:
        """ComfyUI o el modo gamer necesitan la GPU: se cierra el proceso de voz (mientras tanto, Kokoro por la CPU).
        Vuelve solo en la próxima frase, cuando la GPU esté libre."""
        return self._gpu.soltar()

    def cerrar(self) -> None:
        self.callar()
        self._gpu.soltar()

    def callar(self) -> None:
        self._callar.set()

    def en_vivo(self) -> "Locucion":
        """Para una respuesta que llega por partes: cada frase suena apenas está completa."""
        return Locucion(self)

    def decir(self, texto: str) -> None:
        frases = partir_frases(para_voz(texto))
        if not frases:
            return
        self._callar.clear()
        self.hablando.set()
        try:
            pendiente = self._sintesis.submit(self._sintetizar, frases[0])
            for i in range(len(frases)):
                try:
                    pcm, frecuencia = pendiente.result()
                except Exception:
                    if i == 0:  # sin Edge: la voz de Windows dice todo
                        self._sapi(" ".join(frases))
                        return
                    break  # una frase falló a mitad: se corta ahí
                if i + 1 < len(frases):  # la siguiente se sintetiza mientras esta suena
                    pendiente = self._sintesis.submit(self._sintetizar, frases[i + 1])
                if not self._reproducir(pcm, frecuencia):
                    break
            time.sleep(COLA_ECO)
        finally:
            self.nivel = 0.0
            self.hablando.clear()

    def _reproducir(self, pcm: np.ndarray, frecuencia: int) -> bool:
        """Suena una frase. Devuelve False si la cortaron (callar)."""
        with PORTAUDIO:
            sd.play(pcm, frecuencia)
            inicio = time.monotonic()
            while sd.get_stream().active:
                if self._callar.is_set():
                    sd.stop()
                    return False
                # Volumen de lo que suena ahora: el orbe de partículas late con él.
                i = int((time.monotonic() - inicio) * frecuencia)
                tramo = pcm[i:i + frecuencia // 20]
                self.nivel = float(np.sqrt(np.mean(np.square(tramo, dtype=np.float32)))) if len(tramo) else 0.0
                time.sleep(0.05)
        return True

    def _voz_id(self) -> str:
        """La voz de la caché: Edge conserva la clave de antes (la caché ya guardada sigue sirviendo)."""
        return {"edge": self.voz_edge, "kokoro": f"kokoro:{self.voz_kokoro}", "qwen": f"qwen:{self.referencia}"}[self.motor]

    def _sintetizar(self, texto: str):
        """Caché primero: una frase ya dicha con la misma voz y ajustes no se vuelve a sintetizar."""
        ruta = self._cache / f"{_clave(texto, self._voz_id(), self._prosodia)}.npy" if self._cache else None
        if ruta is not None and ruta.exists():
            try:
                pcm = np.load(ruta)
                return (pcm if self.motor == "edge" else self._con_cola(pcm)), FRECUENCIA  # la caché de antes, sin cola
            except (OSError, ValueError):
                pass  # archivo roto: se vuelve a pedir
        pcm, frecuencia, propia = self._generar(texto)
        if ruta is not None and propia:  # lo dicho por un respaldo no queda guardado como si fuera la voz elegida
            try:
                ruta.parent.mkdir(parents=True, exist_ok=True)
                np.save(ruta, pcm)
                _podar(self._cache)
            except OSError:
                pass  # sin caché no falla la voz
        return pcm, frecuencia

    def _generar(self, texto: str) -> tuple[np.ndarray, int, bool]:
        """(audio, frecuencia, si lo dijo el motor elegido). Kokoro y Qwen en la GPU si el proceso está listo (si no,
        se arranca para la próxima); mientras tanto, Kokoro por la CPU; sin Kokoro, Edge."""
        if self.motor == "edge":
            return *self._edge(texto), True
        if self._gpu.listo.is_set():
            # Pedido 2026-10-30: primero Qwen; si falla, Kokoro (ya cargado en el mismo proceso); después lo de abajo.
            for motor in ("qwen", "kokoro") if self.motor == "qwen" else ("kokoro",):
                try:
                    pedido = {"motor": "kokoro", "texto": texto, "voz": self.voz_kokoro, "velocidad": self._velocidad} \
                        if motor == "kokoro" else {"motor": "qwen", "texto": texto, **self._clon()}
                    pcm, frecuencia = self._gpu.sintetizar(pedido)
                    return self._con_cola(self._a_24k(pcm, frecuencia) * self._ganancia()), FRECUENCIA, motor == self.motor
                except Exception:
                    if not self._gpu.vivo():
                        self._gpu.soltar()  # se cayó o estaba colgado: se vuelve a arrancar
                        break
        self.preparar()
        try:
            return self._con_cola(self._kokoro_en_cpu(texto) * self._ganancia()), FRECUENCIA, self.motor == "kokoro"
        except Exception:
            return *self._edge(texto), False

    def _ganancia(self) -> float:
        return max(0.0, 1 + self._base[2] / 100)  # Edge sube el volumen en la síntesis; los locales, aquí

    @staticmethod
    def _con_cola(pcm: np.ndarray) -> np.ndarray:
        """Al menos COLA_SILENCIO_S de silencio al final. Kokoro deja 130-230 ms y Qwen 0-40 ms; con los audífonos
        Bluetooth (MME, ~0,2-0,4 s de retardo) el audio se cierra antes de que suene lo último y la última palabra
        salía cortada a la mitad (2026-10-30). Edge trae ~860 ms de silencio: por eso con él no pasaba."""
        sonido = np.flatnonzero(np.abs(pcm) > 0.01)
        cola = len(pcm) - 1 - sonido[-1] if len(sonido) else len(pcm)
        falta = int(COLA_SILENCIO_S * FRECUENCIA) - cola
        return np.concatenate([pcm, np.zeros(falta, np.float32)]) if falta > 0 else pcm

    @staticmethod
    def _a_24k(pcm: np.ndarray, frecuencia: int) -> np.ndarray:
        if frecuencia == FRECUENCIA:
            return pcm
        largo = round(len(pcm) * FRECUENCIA / frecuencia)
        return np.interp(np.linspace(0, len(pcm) - 1, largo), np.arange(len(pcm)), pcm).astype(np.float32)

    def _kokoro_en_cpu(self, texto: str) -> np.ndarray:
        """Kokoro en ONNX por la CPU (kokoro-onnx, en el venv de AXIOM): la misma voz que en la GPU, ~0,5 s por cada
        segundo de audio. En GPU no: ONNX Runtime falló con CUDA 12 (cuDNN), CUDA 13 y DirectML en esta RTX 5060 Ti."""
        if self._kokoro_cpu is None:
            from kokoro_onnx import Kokoro

            archivos = {"kokoro-v1.0.int8.onnx": None, "voices-v1.0.bin": None}
            for nombre in archivos:
                ruta = archivos[nombre] = KOKORO_CPU / nombre
                if not ruta.exists():  # la primera vez: 88 MB + 27 MB
                    ruta.parent.mkdir(parents=True, exist_ok=True)
                    urllib.request.urlretrieve(_KOKORO_URL + nombre, ruta.with_suffix(".parcial"))
                    ruta.with_suffix(".parcial").replace(ruta)
            self._kokoro_cpu = Kokoro(str(archivos["kokoro-v1.0.int8.onnx"]), str(archivos["voices-v1.0.bin"]))
        pcm, frecuencia = self._kokoro_cpu.create(texto, voice=self.voz_kokoro, speed=self._velocidad, lang="es")
        return self._a_24k(np.asarray(pcm, dtype=np.float32), frecuencia)

    def _clon(self) -> dict:
        """La voz que clona Qwen: un audio de 5-15 s y su texto (mismo nombre, .txt). Si no hay, se graba una vez con
        tu voz de Edge; cámbialo por cualquier audio limpio (tu propia voz, por ejemplo)."""
        texto_ruta = self.referencia.with_suffix(".txt")
        if not self.referencia.exists():
            import soundfile as sf

            pcm, frecuencia = self._edge(TEXTO_REFERENCIA)
            self.referencia.parent.mkdir(parents=True, exist_ok=True)
            sf.write(self.referencia, pcm, frecuencia)
            texto_ruta.write_text(TEXTO_REFERENCIA, encoding="utf-8")
        texto = texto_ruta.read_text(encoding="utf-8").strip() if texto_ruta.exists() else ""
        return {"referencia": str(self.referencia), "referencia_texto": texto}

    def _edge(self, texto: str):
        import edge_tts
        import imageio_ffmpeg

        async def sintetizar() -> bytes:
            datos = bytearray()
            async for trozo in edge_tts.Communicate(texto, self.voz_edge, **self._prosodia).stream():
                if trozo["type"] == "audio":
                    datos.extend(trozo["data"])
            return bytes(datos)

        mp3 = asyncio.run(sintetizar())
        if not mp3:
            raise RuntimeError("Edge TTS no devolvió audio")
        pcm = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-i", "pipe:0", "-f", "s16le", "-ar", str(FRECUENCIA), "-ac", "1", "pipe:1"],
            input=mp3, capture_output=True, check=True,
        ).stdout
        return np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0, FRECUENCIA

    def _sapi(self, texto: str) -> None:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            voz = win32com.client.Dispatch("SAPI.SpVoice")
            for v in voz.GetVoices():  # preferir una voz en español si está instalada
                if "Spanish" in v.GetDescription() or "Español" in v.GetDescription():
                    voz.Voice = v
                    break
            self.hablando.set()
            voz.Speak(texto, 1)  # 1 = asíncrono, para poder cortarlo
            while not voz.WaitUntilDone(50):
                if self._callar.is_set():
                    voz.Speak("", 2)  # 2 = purgar lo pendiente
                    break
            time.sleep(COLA_ECO)
        finally:
            self.hablando.clear()
            pythoncom.CoUninitialize()


class Locucion:
    """Una respuesta que llega por partes: cada trozo de frases se sintetiza apenas llega (Edge, de a una) y suena en
    orden mientras el cerebro sigue escribiendo. Corta en MAX_CARACTERES como decir()."""

    def __init__(self, voz: Voz):
        self._voz = voz
        self._cola: queue.Queue = queue.Queue()
        self._hilo: threading.Thread | None = None
        self._dichos = 0
        self.error: Exception | None = None

    @property
    def algo_dicho(self) -> bool:
        return self._hilo is not None

    def agregar(self, texto: str) -> None:
        if not texto or self._dichos >= MAX_CARACTERES:
            return
        for frase in partir_frases(para_voz(texto)):
            if self._dichos >= MAX_CARACTERES:
                break
            self._dichos += len(frase) + 1
            if self._hilo is None:
                self._voz._callar.clear()
                self._hilo = threading.Thread(target=self._tocar, daemon=True, name="voz-en-vivo")
                self._hilo.start()
            self._cola.put((frase, self._voz._sintesis.submit(self._voz._sintetizar, frase)))

    def terminar(self) -> None:
        self._cola.put(None)

    def esperar(self) -> None:
        if self._hilo is not None:
            self._hilo.join()

    def cancelar(self) -> None:
        """Lo dicho por un cerebro que se retractó o falló: se corta y no se dice lo que faltaba."""
        if self._hilo is not None:
            self._voz.callar()
            self.terminar()
            self._hilo.join(0.3)

    def _tocar(self) -> None:
        voz = self._voz
        voz.hablando.set()
        try:
            while (item := self._cola.get()) is not None:
                frase, futuro = item
                if voz._callar.is_set():
                    break
                try:
                    pcm, frecuencia = futuro.result()
                except Exception:  # sin Edge: la voz de Windows dice esta frase
                    voz._sapi(frase)
                    voz.hablando.set()
                    continue
                if not voz._reproducir(pcm, frecuencia):
                    break
            time.sleep(COLA_ECO)
        except Exception as e:  # sin parlantes: quien la creó lo informa
            self.error = e
        finally:
            voz.nivel = 0.0
            voz.hablando.clear()
