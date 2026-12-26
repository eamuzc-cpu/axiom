"""Entrena la palabra de activación «AXIOM» (openWakeWord) para despertar a AXIOM sin aplaudir.

Pasos (cada uno se puede repetir; los datos quedan en data/palabra/, fuera de git):
  negativos   baja ~230 h de audio que NO es la palabra: huellas ya calculadas por openWakeWord (2 GB, una vez)
  sintetizar  «AXIOM» dicho por las voces en español de Edge (velocidades y tonos distintos), palabras parecidas
              («canción», «opción», «así»…) y frases sin la palabra
  rescatar    tus «AXIOM» reales de los pedidos que AXIOM grabó (logs/audio guarda los últimos 30: correrlo de vez
              en cuando junta más); Whisper marca dónde termina la palabra y se corta ahí
  grabar      tu voz con tu micrófono: 40 veces «AXIOM» y 15 frases sin la palabra (~4 min)
  entrenar    lo junta, lo ensucia (ruido, eco, volumen), entrena y mide: aciertos con voces que no vio y falsas
              alarmas por hora en 10,7 h de audio real; guarda data/palabra/axiom.npz (AXIOM lo usa al reiniciar)
  probar      escucha el micrófono y muestra el puntaje en vivo (Ctrl+C para salir)

  .venv\\Scripts\\python.exe tools\\palabra_activacion.py <paso>"""
import asyncio
import io
import random
import re
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from axiom.voz.palabra import HUELLAS, puntajes  # noqa: E402

DATOS = RAIZ / "data" / "palabra"
SINTETICO, GRABADO, REAL = DATOS / "sintetico", DATOS / "grabado", DATOS / "real"
MODELO = DATOS / "axiom.npz"
SR = 16000
LARGO = 2 * SR  # cada ejemplo: 2 s = 16 huellas
URL = "https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main/"
FILAS_ACAV = 400_000  # de 5,6 millones (ventanas de 1,28 s): ~140 h, 1,2 GB

# Cómo suena «AXIOM» dicho en español (el usuario lo dice «ak-SIÓM»: Whisper lo anotaba «Acción»), escrito de
# varias formas para que las voces de Edge lo pronuncien distinto; y con «oye» / «hola» antes.
POSITIVOS = ["Axiom", "Aksióm", "Axióm", "Acsióm", "Oye, Aksióm", "Hola, Axióm", "Aksiom",
             "Acción", "Oye, acción", "Aksión"]  # así lo dice el usuario de verdad (medido: el modelo sin estas, 0 de 6)
PARECIDAS = ["canción", "opción", "función", "conexión", "misión", "estación", "excepción", "así", "taxi",
             "oxígeno", "Alexa", "Siri", "acceso", "aquí", "a ver", "lección", "pasión", "visión", "atención",
             "occisión", "axila", "anexo", "ok", "sí, señor"]
FRASES = ["pon música de Michael Jackson", "qué hora es", "sube el volumen", "abre YouTube Music", "cómo está el clima hoy",
          "genera una imagen de un faro al atardecer", "mándame la foto a Telegram", "cierra la pestaña",
          "ponme la canción de Adele", "cuánta RAM me queda", "recuérdame en diez minutos sacar la ropa",
          "qué tengo en el calendario mañana", "lee los correos nuevos", "baja el volumen un poco", "para la música",
          "hazme una canción de cumbia", "muéstrame la última imagen en grande", "abre el panel", "toma una captura",
          "cuánto es quince por ciento de dos mil", "vamos a jugar", "ya volví", "me voy al tiro", "pon la siguiente",
          "oye, ¿y la canción que te pedí?", "dile a Claude que corra los tests", "abre la carpeta de descargas",
          "busca un video para aprender a cocinar", "apaga el computador en una hora", "modo trabajo por favor",
          "la reunión es a las cinco de la tarde", "estoy cansado, voy a tomar un café", "qué bacán te quedó eso",
          "no, no, te había pedido otra cosa", "dónde quedó el archivo que bajé", "tráeme la ventana de Chrome",
          "escribe un correo para mi jefe", "cuál es el precio del dólar hoy", "cómo va lo de la imagen",
          "ponle estilo cyberpunk a la foto"]
VARIANTES = [("+0%", "+0Hz"), ("+18%", "-25Hz"), ("-15%", "+30Hz")]


def _bajar(url: str, destino: Path, inicio: int, cuantos: int, base: int = 0, conexiones: int = 8) -> None:
    """Los bytes [inicio, inicio+cuantos) de la url, escritos en destino desde `base`. En pedazos de 32 MB por varias
    conexiones a la vez: una sola iba a 0,3 MB/s (Hugging Face limita cada conexión)."""
    from concurrent.futures import ThreadPoolExecutor

    pedazo, hecho, t0 = 32 << 20, [0], time.time()
    with open(destino, "r+b") as f:
        f.truncate(base + cuantos)

    def uno(desde: int) -> None:
        hasta = min(desde + pedazo, cuantos) - 1
        for intento in range(5):
            try:
                pedido = urllib.request.Request(url, headers={"Range": f"bytes={inicio + desde}-{inicio + hasta}"})
                with urllib.request.urlopen(pedido, timeout=120) as r:
                    datos = r.read()
                if len(datos) != hasta - desde + 1:
                    raise IOError("pedazo incompleto")
                with open(destino, "r+b") as f:
                    f.seek(base + desde)
                    f.write(datos)
                break
            except Exception:
                if intento == 4:
                    raise
                time.sleep(3 * (intento + 1))
        hecho[0] += hasta - desde + 1
        print(f"\r  {destino.name}: {hecho[0] / 2**30:.2f} de {cuantos / 2**30:.2f} GB "
              f"({hecho[0] / 2**20 / max(time.time() - t0, 1e-3):.1f} MB/s)", end="", flush=True)

    with ThreadPoolExecutor(conexiones) as hilos:
        list(hilos.map(uno, range(0, cuantos, pedazo)))
    print()


def negativos() -> None:
    """Las huellas que openWakeWord publica para entrenar (ACAV100M: habla, ruido y música de todo tipo) y su set de
    validación (10,7 h seguidas, para contar falsas alarmas por hora). Del grande solo los primeros 2 GB."""
    from numpy.lib import format as fmt

    DATOS.mkdir(parents=True, exist_ok=True)
    acav, validacion, listo = DATOS / "acav.npy", DATOS / "validacion.npy", DATOS / "negativos.listo"
    if not listo.exists():
        with open(acav, "wb") as f:
            fmt.write_array_header_1_0(f, {"descr": "<f2", "fortran_order": False, "shape": (FILAS_ACAV, 16, 96)})
            base = f.tell()
        _bajar(URL + "openwakeword_features_ACAV100M_2000_hrs_16bit.npy", acav, 128, FILAS_ACAV * 16 * 96 * 2, base)
        validacion.write_bytes(b"")
        _bajar(URL + "validation_set_features.npy", validacion, 0, 128 + 481345 * 96 * 4)
        listo.write_text("ok")
    print("negativos listos:", np.load(acav, mmap_mode="r").shape, np.load(validacion, mmap_mode="r").shape)


# ---------- sintetizar ----------

def _a_16k(mp3: bytes) -> np.ndarray:
    import soundfile as sf
    from scipy.signal import resample_poly

    audio, sr = sf.read(io.BytesIO(mp3), dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    return resample_poly(audio, SR, sr).astype(np.float32) if sr != SR else audio


def _guardar(ruta: Path, audio: np.ndarray) -> None:
    import soundfile as sf

    ruta.parent.mkdir(parents=True, exist_ok=True)
    sf.write(ruta, np.clip(audio, -1, 1), SR, subtype="PCM_16")


async def _sintetizar(trabajos: list[tuple[Path, str, str, str, str]]) -> None:
    import edge_tts

    candado, hechos, fallas = asyncio.Semaphore(6), [0], [0]

    async def uno(ruta, texto, voz, velocidad, tono):
        async with candado:
            for intento in range(3):
                try:
                    datos = b""
                    async for parte in edge_tts.Communicate(texto, voz, rate=velocidad, pitch=tono).stream():
                        if parte["type"] == "audio":
                            datos += parte["data"]
                    _guardar(ruta, _a_16k(datos))
                    break
                except Exception:
                    await asyncio.sleep(2 * (intento + 1))
            else:
                fallas[0] += 1
            hechos[0] += 1
            print(f"\r  {hechos[0]} de {len(trabajos)} (fallaron {fallas[0]})", end="", flush=True)

    await asyncio.gather(*(uno(*t) for t in trabajos))
    print()


def sintetizar() -> None:
    import edge_tts

    voces = asyncio.run(edge_tts.list_voices())
    espanol = sorted(v["ShortName"] for v in voces if v["Locale"].startswith("es-"))
    ingles = sorted(v["ShortName"] for v in voces if v["Locale"] in ("en-US", "en-GB"))[:10]
    print(f"{len(espanol)} voces en español y {len(ingles)} en inglés")
    azar = random.Random(29)
    trabajos = []
    for voz in espanol + ingles:
        textos = POSITIVOS if voz in espanol else ["Axiom", "Hey, Axiom"]
        for i, texto in enumerate(textos):
            for j, (velocidad, tono) in enumerate(VARIANTES):
                trabajos.append((SINTETICO / "positivo" / f"{voz}-{i}-{j}.wav", texto, voz, velocidad, tono))
        for i, texto in enumerate(PARECIDAS):
            velocidad, tono = azar.choice(VARIANTES)
            trabajos.append((SINTETICO / "parecida" / f"{voz}-{i}.wav", texto, voz, velocidad, tono))
    for i, texto in enumerate(FRASES):
        for voz in azar.sample(espanol, 3):
            trabajos.append((SINTETICO / "frase" / f"{voz}-{i}.wav", texto, voz, *azar.choice(VARIANTES)))
    pendientes = [t for t in trabajos if not t[0].exists()]
    print(f"{len(trabajos)} clips ({len(pendientes)} por hacer)")
    asyncio.run(_sintetizar(pendientes))


# ---------- tu voz ----------

_LLAMADA = re.compile(r"^(?:hola|oye|ey|eh|ok)?\W*(?:axi|axiom|acci[oó]n|action|axi[oó]n|aksi\w*)\W*$", re.I)


def rescatar() -> None:
    """1) Corta «AXIOM» (como lo dijiste, con «hola»/«oye» si iba) del comienzo de tus pedidos grabados: hasta 0,15 s
    después de donde Whisper dice que terminó la palabra. 2) Los disparos que AXIOM guardó (data/palabra/disparos: los
    2 s antes de cada «AXIOM» que oyó): si Whisper oye tu llamada, es un acierto; si no, una falsa alarma.
    Quedan en data/palabra/real/positivo y real/negativo."""
    from faster_whisper import WhisperModel

    con, _sin = _registro()
    hechos = {r.name for r in REAL.glob("*/*.wav")}
    nuevos = [r for r in con if r.name not in hechos]
    disparos = [r for r in sorted((DATOS / "disparos").glob("*.wav")) if r.name not in hechos]
    if not nuevos and not disparos:
        print("No hay pedidos ni disparos nuevos.")
        return
    whisper = WhisperModel("large-v3-turbo", device="cpu", compute_type="int8")
    llamada = re.compile(r"\b(?:axi\w*|acci[oó]n|action|aksi\w*)\b", re.I)
    cuenta = {"positivo": 0, "negativo": 0}
    for ruta in disparos:
        audio = _leer(ruta)
        texto = " ".join(s.text for s in whisper.transcribe(audio, language="es")[0]).strip()
        destino = "positivo" if llamada.search(texto) else "negativo"
        _guardar(REAL / destino / ruta.name, audio)
        cuenta[destino] += 1
    if disparos:
        print(f"  disparos: {cuenta['positivo']} eran tu «AXIOM» y {cuenta['negativo']} falsas alarmas")
    for ruta in nuevos:
        audio = _leer(ruta)
        segmentos, _ = whisper.transcribe(audio, language="es", word_timestamps=True)
        palabras = [p for s in segmentos for p in s.words][:3]
        fin = next((p.end for p in palabras if _LLAMADA.match(p.word.strip())), None)
        if fin is None or fin > 2.5:
            print(f"  ✘ {ruta.name}: no encontré la llamada al comienzo ({' '.join(p.word for p in palabras)})")
            continue
        _guardar(REAL / "positivo" / ruta.name, audio[:int((fin + 0.15) * SR)])
        print(f"  ✔ {ruta.name}: «{' '.join(p.word.strip() for p in palabras)}…» termina en {fin:.2f} s")


# ---------- grabar tu voz ----------

def _microfono():
    from axiom import config
    from axiom.voz.microfono import resolver

    return resolver(config.obtener(config.cargar(RAIZ), "voz.microfono", None))


def grabar(veces: int = 40, frases: int = 15) -> None:
    import sounddevice as sd

    dispositivo = _microfono()
    estilos = ["normal", "normal", "más fuerte", "más bajito", "rápido", "lento", "como pregunta", "desde más lejos",
               "con «oye» antes", "medio cansado"]
    print("Te pido que digas «AXIOM» como se lo dices a AXIOM. Cada vez tienes 2 segundos; espera el «ya».\n")
    hechos = len(list((GRABADO / "positivo").glob("*.wav")))
    i = 0
    while i < veces:
        estilo = estilos[i % len(estilos)]
        input(f"[{i + 1}/{veces}] Di «AXIOM» ({estilo}). Enter y después habla… ")
        print("  ya")
        audio = sd.rec(LARGO, samplerate=SR, channels=1, dtype="float32", device=dispositivo)
        sd.wait()
        audio = audio[:, 0]
        if np.sqrt(np.mean(audio**2)) < 0.003:
            print("  no te escuché: otra vez")
            continue
        _guardar(GRABADO / "positivo" / f"tu_{hechos + i:03d}.wav", audio)
        i += 1
    print("\nAhora frases SIN decir AXIOM (lo que se te ocurra: «pon música», «qué hora es»…). 3 segundos cada una.\n")
    hechos = len(list((GRABADO / "negativo").glob("*.wav")))
    for i in range(frases):
        input(f"[{i + 1}/{frases}] Enter y di una frase cualquiera sin «AXIOM»… ")
        audio = sd.rec(3 * SR, samplerate=SR, channels=1, dtype="float32", device=dispositivo)
        sd.wait()
        _guardar(GRABADO / "negativo" / f"tu_{hechos + i:03d}.wav", audio[:, 0])
    print("Listo. Ahora: entrenar.")


# ---------- entrenar ----------

def _leer(ruta: Path) -> np.ndarray:
    import soundfile as sf

    audio, sr = sf.read(ruta, dtype="float32")
    if audio.ndim > 1:
        audio = audio.mean(axis=1)
    if sr != SR:
        from scipy.signal import resample_poly

        audio = resample_poly(audio, SR, sr).astype(np.float32)
    return audio


def _recortar(audio: np.ndarray) -> np.ndarray:
    """Sin el silencio de los bordes (la voz de Edge trae ~100-300 ms a cada lado)."""
    nivel = np.abs(audio)
    umbral = max(0.02 * nivel.max(), 1e-4)
    voz = np.flatnonzero(nivel > umbral)
    return audio[max(voz[0] - 400, 0):voz[-1] + 800] if len(voz) else audio


def _eco(audio: np.ndarray, azar: np.random.Generator) -> np.ndarray:
    """Una pieza con eco: ruido que se apaga en 0,15-0,6 s (sin bajar respuestas de salas reales)."""
    largo = int(SR * azar.uniform(0.15, 0.6))
    respuesta = azar.standard_normal(largo) * np.exp(-6.9 * np.arange(largo) / largo)
    respuesta[0] = 1.0 / azar.uniform(0.2, 0.6)
    from scipy.signal import fftconvolve

    salida = fftconvolve(audio, respuesta)[:len(audio)]  # np.convolve tardaba ~0,1 s por clip
    return salida / (np.abs(salida).max() + 1e-6) * np.abs(audio).max()


def _fondo(fondos: list[np.ndarray], azar: np.random.Generator) -> np.ndarray:
    """2 s de lo que se escucha detrás: casi silencio, ruido blanco o rosado, o un pedazo de audio real (frases,
    tus grabaciones del registro)."""
    tipo = azar.random()
    if tipo < 0.2 or not fondos:
        return azar.standard_normal(LARGO).astype(np.float32) * azar.uniform(1e-4, 2e-3)
    if tipo < 0.45:
        blanco = azar.standard_normal(LARGO)
        rosado = np.cumsum(blanco) if azar.random() < 0.5 else blanco
        rosado = rosado - np.convolve(rosado, np.ones(400) / 400, "same") if azar.random() < 0.5 else rosado
        return (rosado / (np.abs(rosado).max() + 1e-6)).astype(np.float32)
    fuente = fondos[azar.integers(len(fondos))]
    if len(fuente) <= LARGO:
        return np.pad(fuente, (0, LARGO - len(fuente)))
    inicio = azar.integers(len(fuente) - LARGO)
    return fuente[inicio:inicio + LARGO]


def _armar(palabra: np.ndarray, fondos: list[np.ndarray], azar: np.random.Generator) -> np.ndarray:
    """2 s con la palabra terminando entre 1,5 y 1,95 s (cuando AXIOM debe reaccionar), sobre un fondo, con eco a
    veces y volumen al azar. Devuelve int16, como llega del micrófono."""
    if azar.random() < 0.35:
        palabra = _eco(palabra, azar)
    fin = int(SR * azar.uniform(1.5, 1.95))
    palabra = palabra[-fin:]
    lienzo = np.zeros(LARGO, np.float32)
    lienzo[fin - len(palabra):fin] = palabra / (np.abs(palabra).max() + 1e-6)
    fondo = _fondo(fondos, azar)
    snr = azar.uniform(6, 30)
    potencia = np.sqrt(np.mean(lienzo[fin - len(palabra):fin] ** 2)) + 1e-6
    fondo = fondo / (np.sqrt(np.mean(fondo**2)) + 1e-6) * potencia / 10 ** (snr / 20)
    mezcla = (lienzo + fondo) * 10 ** (azar.uniform(-24, -1) / 20)
    return (np.clip(mezcla, -1, 1) * 32767).astype(np.int16)


def _trozos(audio: np.ndarray, azar: np.random.Generator, cuantos: int) -> list[np.ndarray]:
    """Pedazos de 2 s al azar de un audio largo (o el audio entero, relleno), como int16."""
    if len(audio) <= LARGO:
        audio = np.pad(audio, (LARGO - len(audio), 0))
        return [(np.clip(audio, -1, 1) * 32767).astype(np.int16)]
    salida = []
    for _ in range(cuantos):
        inicio = azar.integers(len(audio) - LARGO + 1)
        pedazo = audio[inicio:inicio + LARGO] * 10 ** (azar.uniform(-18, 0) / 20)
        salida.append((np.clip(pedazo, -1, 1) * 32767).astype(np.int16))
    return salida


def _huellas(rasgos, clips: list[np.ndarray]) -> np.ndarray:
    if not clips:
        return np.zeros((0, HUELLAS, 96), np.float32)
    salida = []
    for i in range(0, len(clips), 512):
        salida.append(rasgos.embed_clips(np.stack(clips[i:i + 512]), batch_size=128, ncpu=4)[:, -HUELLAS:, :])
    return np.concatenate(salida).astype(np.float32)


def _registro() -> tuple[list[Path], list[Path]]:
    """Tus pedidos grabados por AXIOM (logs/audio): los que empiezan con tu llamada («Acción…», «AXIOM…», «Axi…»)
    y los demás. Sirven para medir con tu voz y tu micrófono reales."""
    texto = (RAIZ / "logs" / "registro.log").read_text(encoding="utf-8", errors="replace")
    llamada = re.compile(r"^\W*(?:(?:hola|oye|ey|eh|ok)\W+)?(?:axi|axiom|acci[oó]n|action|axi[oó]n|aksi)\b", re.I)
    con, sin = [], []
    for frase, archivo in re.findall(r"AUDIO .*?«(.*?)» · (\d{8}-\d{6}-\d+\.wav)", texto):
        ruta = RAIZ / "logs" / "audio" / archivo
        if ruta.exists():
            (con if llamada.search(frase) else sin).append(ruta)
    return con, sin


class _Red:
    """La misma red que lee axiom/voz/palabra.puntajes, en torch para entrenarla."""

    def __init__(self, torch, oculta: int = 64):
        n = torch.nn
        self.modelo = n.Sequential(n.Flatten(), n.Linear(HUELLAS * 96, oculta), n.LayerNorm(oculta), n.ReLU(),
                                   n.Linear(oculta, oculta), n.LayerNorm(oculta), n.ReLU(), n.Linear(oculta, 1))

    def pesos(self) -> dict:
        m = [c for c in self.modelo if hasattr(c, "weight")]
        a = lambda t: t.detach().cpu().numpy().astype(np.float32)  # noqa: E731
        return {"w1": a(m[0].weight).T, "b1": a(m[0].bias), "g1": a(m[1].weight), "n1": a(m[1].bias),
                "w2": a(m[2].weight).T, "b2": a(m[2].bias), "g2": a(m[3].weight), "n2": a(m[3].bias),
                "w3": a(m[4].weight).T, "b3": a(m[4].bias)}


def _alarmas_por_hora(pesos: dict, validacion: np.ndarray, umbral: float, seguidos: int = 2) -> float:
    """Falsas alarmas en las horas de validación, contadas como lo haría DetectorPalabra (`seguidos` trozos sobre el
    umbral y 2 s de descanso)."""
    ventanas = _ventanas(validacion)
    altos = np.zeros(len(ventanas), bool)
    for i in range(0, len(ventanas), 50_000):
        altos[i:i + 50_000] = puntajes(pesos, np.ascontiguousarray(ventanas[i:i + 50_000])) >= umbral
    alarmas, racha, descanso = 0, 0, 0
    for alto in altos:
        if descanso:
            descanso -= 1
            continue
        racha = racha + 1 if alto else 0
        if racha >= seguidos:
            alarmas, racha, descanso = alarmas + 1, 0, 25
    return alarmas / (len(validacion) * 0.08 / 3600)


def _en_vivo(pesos: dict, audio: np.ndarray, umbral: float, seguidos: int = 2) -> list[float]:
    """Pasa un audio por el detector como si fuera el micrófono: los segundos en que se dispararía."""
    from axiom.voz.palabra import DetectorPalabra

    detector = DetectorPalabra.__new__(DetectorPalabra)
    from openwakeword.utils import AudioFeatures

    detector.pesos, detector.umbral, detector.seguidos = pesos, umbral, seguidos
    detector._rasgos, detector._frames, detector._altos, detector._descanso, detector.ultimo = \
        AudioFeatures(inference_framework="onnx"), [], 0, 0, 0.0
    muestras = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
    return [i / SR for i in range(0, len(muestras) - 160, 160) if detector.procesar(muestras[i:i + 160])]


def _ventanas(huellas: np.ndarray, paso: int = 1) -> np.ndarray:
    """Un audio largo en huellas (N, 96) -> ventanas de 2 s (M, 16, 96), cada `paso` trozos de 80 ms."""
    return np.lib.stride_tricks.sliding_window_view(huellas, (HUELLAS, 96))[::paso, 0]


def entrenar(pasos: int = 12000) -> None:
    import torch
    from openwakeword.utils import AudioFeatures

    azar = np.random.default_rng(29)
    rasgos = AudioFeatures(inference_framework="onnx", ncpu=4)
    positivos = sorted((SINTETICO / "positivo").glob("*.wav"))
    if not positivos:
        sys.exit("Primero: sintetizar (y negativos).")
    # Voces que el modelo nunca ve, para medir si generaliza: las de Chile y Argentina (las más parecidas a ti).
    apartadas = ("es-CL", "es-AR")
    grabados, reales = sorted((GRABADO / "positivo").glob("*.wav")), sorted((REAL / "positivo").glob("*.wav"))
    tuyos = grabados + reales
    tuyos_prueba = grabados[::5] + reales[1::2]  # una parte de tu voz no la ve: con esa se mide
    con_llamada, sin_llamada = _registro()
    fondos = [_leer(r) for r in sorted((SINTETICO / "frase").glob("*.wav"))[:80]]
    fondos += [_leer(r) for r in sin_llamada + sorted((GRABADO / "negativo").glob("*.wav"))]

    print("armando ejemplos…", flush=True)
    clips_pos, clips_prueba, clips_tuyos = [], [], []
    for ruta in positivos:
        palabra = _recortar(_leer(ruta))
        destino = clips_prueba if ruta.name.startswith(apartadas) else clips_pos
        destino += [_armar(palabra, fondos, azar) for _ in range(1 if destino is clips_prueba else 4)]
    for ruta in tuyos:
        palabra = _recortar(_leer(ruta))
        if ruta in tuyos_prueba:
            clips_tuyos += [_armar(palabra, fondos, azar) for _ in range(5)]
        else:
            clips_pos += [_armar(palabra, fondos, azar) for _ in range(30)]  # tu voz pesa más
    clips_neg = []
    for ruta in sorted((SINTETICO / "parecida").glob("*.wav")):  # en el mismo lugar que la palabra: que las distinga
        clips_neg += [_armar(_recortar(_leer(ruta)), fondos, azar) for _ in range(2)]
    for ruta in sorted((SINTETICO / "frase").glob("*.wav")) + sorted((GRABADO / "negativo").glob("*.wav")):
        clips_neg += _trozos(_leer(ruta), azar, 3)
    for ruta in sin_llamada:
        clips_neg += _trozos(_leer(ruta), azar, 6)
    for ruta in sorted((REAL / "negativo").glob("*.wav")):  # falsas alarmas reales: las que más enseñan
        audio = _leer(ruta)[-LARGO:]
        clips_neg += [(np.clip(np.pad(audio, (LARGO - len(audio), 0)) * 10 ** (azar.uniform(-6, 3) / 20), -1, 1)
                       * 32767).astype(np.int16) for _ in range(10)]
    for ruta in con_llamada:  # lo que dijiste DESPUÉS de llamarlo (sin los primeros 2,5 s)
        audio = _leer(ruta)[int(2.5 * SR):]
        clips_neg += _trozos(audio, azar, 3) if len(audio) > SR else []
    for _ in range(400):  # solo el fondo (ruido, voces, silencio), a cualquier volumen
        fondo = _fondo(fondos, azar)
        fondo = fondo / (np.abs(fondo).max() + 1e-6) * 10 ** (azar.uniform(-45, -3) / 20)
        clips_neg.append((fondo * 32767).astype(np.int16))
    print(f"  positivos {len(clips_pos)} (tu voz: {len(tuyos) - len(tuyos_prueba)} grabaciones) · prueba "
          f"{len(clips_prueba)} + tu voz {len(clips_tuyos)} · negativos propios {len(clips_neg)}", flush=True)

    print("calculando huellas…", flush=True)
    x_pos, x_prueba, x_neg = _huellas(rasgos, clips_pos), _huellas(rasgos, clips_prueba), _huellas(rasgos, clips_neg)
    x_tuyos = _huellas(rasgos, clips_tuyos)
    acav = np.load(DATOS / "acav.npy", mmap_mode="r")
    validacion = np.load(DATOS / "validacion.npy", mmap_mode="r").astype(np.float32)
    # La mitad de las 10,7 h de validación entra a entrenar (habla real y larga); la otra mitad, que nunca ve, mide.
    mitad = len(validacion) // 2
    x_acav = np.concatenate([np.asarray(acav, dtype=np.float32), _ventanas(validacion[:mitad], 4)])
    validacion = validacion[mitad:]

    dispositivo = "cuda" if torch.cuda.is_available() else "cpu"
    red = _Red(torch)
    modelo = red.modelo.to(dispositivo)
    t = lambda a: torch.from_numpy(np.ascontiguousarray(a)).to(dispositivo)  # noqa: E731
    pos, neg_propios, neg_acav = t(x_pos), t(x_neg), t(x_acav)
    duros = neg_acav
    optimizador = torch.optim.Adam(modelo.parameters(), lr=1e-3)
    perdida = torch.nn.BCEWithLogitsLoss(reduction="none")
    print(f"entrenando en {dispositivo} ({pasos} pasos, {len(x_acav)} negativos de afuera)…", flush=True)
    for paso in range(pasos):
        if paso == pasos // 2:  # segunda vuelta: los negativos que más lo confunden salen más seguido
            with torch.no_grad():
                notas = torch.cat([modelo(neg_acav[i:i + 65536])[:, 0] for i in range(0, len(neg_acav), 65536)])
            duros = neg_acav[torch.topk(notas, 30_000).indices]
            print(f"  negativos difíciles: el peor puntaje {torch.sigmoid(notas.max()).item():.2f}", flush=True)
        lote = torch.cat([pos[torch.randint(len(pos), (192,), device=dispositivo)],
                          neg_propios[torch.randint(len(neg_propios), (96,), device=dispositivo)],
                          neg_acav[torch.randint(len(neg_acav), (160,), device=dispositivo)],
                          duros[torch.randint(len(duros), (64,), device=dispositivo)]])
        etiquetas = torch.cat([torch.ones(192, device=dispositivo), torch.zeros(320, device=dispositivo)])
        # Cada vez castiga más las falsas alarmas (como openWakeWord): al final, un falso positivo pesa 30 veces.
        peso_neg = 1 + 29 * paso / pasos
        pesos_lote = torch.cat([torch.ones(192, device=dispositivo), torch.full((320,), peso_neg, device=dispositivo)])
        error = (perdida(modelo(lote)[:, 0], etiquetas) * pesos_lote).mean()
        optimizador.zero_grad()
        error.backward()
        optimizador.step()
        if paso % 2000 == 0:
            print(f"  paso {paso}: error {error.item():.4f}", flush=True)
    pesos = red.pesos()

    print(f"midiendo (falsas alarmas en {len(validacion) * 0.08 / 3600:.1f} h que no vio)…", flush=True)
    resultados = []
    for seguidos in (2, 3):
        for umbral in (0.3, 0.5, 0.7, 0.8, 0.9):
            voces = float((puntajes(pesos, x_prueba) >= umbral).mean())
            tuya = float((puntajes(pesos, x_tuyos) >= umbral).mean()) if len(x_tuyos) else voces
            acierto = (voces + tuya) / 2  # lo que importa es tu voz, sin olvidar las otras
            alarmas = _alarmas_por_hora(pesos, validacion, umbral, seguidos)
            resultados.append((umbral, seguidos, acierto, alarmas))
            print(f"  umbral {umbral:.2f} · {seguidos} trozos: reconoce {voces:.0%} de voces que no vio y "
                  f"{tuya:.0%} de tu voz que no vio · {alarmas:.2f} falsas alarmas por hora")
    aceptables = [r for r in resultados if r[3] <= 0.5] or [min(resultados, key=lambda r: r[3])]
    umbral, seguidos, acierto, alarmas = max(aceptables, key=lambda r: (r[2], -r[1], r[0]))
    pesos.update(umbral=np.float32(umbral), seguidos=np.int32(seguidos), acierto=np.float32(acierto),
                 alarmas_hora=np.float32(alarmas))
    DATOS.mkdir(parents=True, exist_ok=True)
    np.savez(MODELO, **pesos)
    print(f"\nModelo: {MODELO} · umbral {umbral:.2f} · {seguidos} trozos · reconoce {acierto:.0%} · "
          f"{alarmas:.2f} falsas alarmas por hora")
    if con_llamada:
        print("\nCon tus pedidos reales grabados por AXIOM (tu voz, tu micrófono):")
        entreno = {r.name for r in tuyos if r not in tuyos_prueba}
        for ruta in con_llamada:
            disparos = _en_vivo(pesos, _leer(ruta), umbral, seguidos)
            print(f"  {'✔' if disparos and disparos[0] < 3 else '✘'} {ruta.name}: "
                  f"{', '.join(f'{s:.1f} s' for s in disparos) or 'no la oyó'}"
                  + (" (entrenó con este)" if ruta.name in entreno else " (no lo vio)"))
        falsas = sum(len(_en_vivo(pesos, _leer(r), umbral, seguidos)) for r in sin_llamada)
        print(f"  falsas alarmas en {len(sin_llamada)} pedidos sin la palabra: {falsas}")


# ---------- probar ----------

def probar() -> None:
    import sounddevice as sd

    from axiom.voz.palabra import DetectorPalabra

    detector = DetectorPalabra(MODELO)
    print(f"Di «AXIOM» (umbral {detector.umbral:.2f}). Ctrl+C para salir.")
    with sd.InputStream(samplerate=SR, channels=1, dtype="int16", blocksize=160, device=_microfono()) as entrada:
        while True:
            frame, _ = entrada.read(160)
            if detector.procesar(frame[:, 0]):
                print(f"\n>>> ¡AXIOM! ({detector.ultimo:.2f})")
            elif len(detector._frames) == 0:
                barra = "█" * int(detector.ultimo * 40)
                print(f"\r{detector.ultimo:.2f} {barra:<40}", end="", flush=True)


if __name__ == "__main__":
    pasos = {"negativos": negativos, "sintetizar": sintetizar, "rescatar": rescatar, "grabar": grabar,
             "entrenar": entrenar, "probar": probar}
    if len(sys.argv) < 2 or sys.argv[1] not in pasos:
        sys.exit(__doc__)
    pasos[sys.argv[1]]()
