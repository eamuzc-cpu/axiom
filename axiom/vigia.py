"""Modo centinela: te vas del PC y AXIOM te cuenta por Telegram cómo va lo que dejaste corriendo.
(No confundir con el Centinela de permisos, axiom/centinela.py: ese decide qué herramientas corren.)

Fuentes: cada una da sus líneas para el panel y sus novedades (lo que terminó o salió mal).
  Claude Code   las sesiones (axiom/claude_code.py; sus avisos los manda ella misma)
  Descargas     .crdownload/.part creciendo, con velocidad (sin %: ver Descargas); lo que termina de llegar a la carpeta
  Explorador    las ventanas de copiar/mover («58% completado»); avisa al cerrarse
  Steam         appmanifest_*.acf de cada biblioteca: % de lo que baja y cuando termina
  ComfyUI       la cola (/queue) y lo que terminó (/history), con la imagen generada
  PC            CPU, RAM, GPU y su temperatura; alerta si la GPU se calienta o un disco se llena
  A pedido      /vigilar <carpeta>: avisa cuando deja de crecer · /vigilar <programa>: avisa cuando se cierra
                (esto avisa aunque el modo centinela esté apagado)

Por Telegram: un panel que se edita solo cada modo_centinela.panel_s (sin sonar) y queda siempre como el último
mensaje; lo que termina llega como mensaje nuevo, con captura de pantalla (axiom/avisos.py)."""
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Annotated

from axiom import gpu_comfy
from axiom.claude_code import duracion
from axiom.gpu_comfy import COMFY_SALIDA
from axiom.herramientas import herramienta
from axiom.rapido import CARPETAS, plano

PARCIALES = {".crdownload", ".part", ".partial", ".download", ".opdownload"}
ABANDONADA_S = 600  # un parcial sin cambios hace 10 min es una descarga que quedó botada, no una en curso
_IGNORAR = {".tmp", ".temp", ".ini", ".lnk"}
TICK_S = 5


def tamano(n: float) -> str:
    for unidad, base in (("GB", 2**30), ("MB", 2**20), ("KB", 2**10)):
        if n >= base:
            return f"{n / base:.1f} {unidad}".replace(".", ",")
    return f"{int(n)} B"


@dataclass
class Novedad:
    texto: str
    imagen: bytes | None = None  # lo que generó ComfyUI: va como la foto del aviso, en vez de la captura
    categoria: str = "aviso_centinela"  # la frase de AXIOM que la encabeza (config/frases.yaml)
    video: bytes | None = None  # un video de ComfyUI (LTX, MiniMax): va como el video del aviso
    voz: str = ""  # la versión corta que AXIOM te dice en voz alta y deja en el chat (si estás frente al PC)
    archivos: list = field(default_factory=list)  # lo que salió de ComfyUI: el chat lo muestra (ver en grande, play)
    audio: bytes | None = None  # un audio de ComfyUI (ACE): va como el audio del aviso en Telegram
    solo_chat: bool = False  # va al chat de AXIOM y no a Telegram (lo que lanzaste tú en ComfyUI)


class Fuente:
    nombre = ""
    cada = TICK_S  # cada cuántos segundos se revisa

    def revisar(self, ahora: float) -> list[Novedad]:
        return []

    def lineas(self) -> list[str]:
        return []


# ---------- descargas ----------

class Descargas(Fuente):
    """Sin porcentaje: Chrome no deja ver el total de una descarga en curso a otros programas. Probado el 28/10 con
    1 GB: su historial (History) anota la descarga recién al terminar, la marca Zone.Identifier (con la URL, para un
    HEAD) también, y su botón de la barra solo dice «1 download in progress»."""
    nombre = "Descargas"

    def __init__(self, carpetas: list):
        self.carpetas = [Path(c).expanduser() for c in carpetas]
        self._conocidos: set[Path] | None = None
        self._parciales: dict[Path, tuple[int, float, float | None]] = {}  # ruta -> (tamaño, cuándo, B/s o None)
        self._esperando: dict[Path, int] = {}  # nuevo y completo, esperando que su tamaño no cambie

    def _actuales(self) -> tuple[dict[Path, int], set[Path]]:
        """({ruta: tamaño}, parciales abandonados: un .crdownload que nadie toca hace más de ABANDONADA_S)."""
        archivos, abandonados = {}, set()
        for carpeta in self.carpetas:
            try:
                for e in os.scandir(carpeta):
                    if e.is_file() and not e.name.startswith(("~$", ".")):
                        # Un archivo abierto que crece: el listado de la carpeta trae su tamaño viejo (se vio
                        # «16 KB · detenida» con Chrome bajando a 10 MB/s); os.stat le pregunta al archivo.
                        datos = os.stat(e.path) if Path(e.name).suffix.lower() in PARCIALES else e.stat()
                        archivos[Path(e.path)] = datos.st_size
                        if time.time() - datos.st_mtime > ABANDONADA_S:
                            abandonados.add(Path(e.path))
            except OSError:
                continue
        return archivos, abandonados

    def revisar(self, ahora: float) -> list[Novedad]:
        actuales, abandonados = self._actuales()
        parciales = {r: t for r, t in actuales.items() if r.suffix.lower() in PARCIALES and r not in abandonados}
        if self._conocidos is None:  # la primera vez solo se mira lo que ya había
            self._conocidos = set(actuales)
            self._parciales = {r: (t, ahora, None) for r, t in parciales.items()}
            return []
        novedades = []
        renombrada = any(r not in self._parciales for r in parciales)  # Chrome: «Sin confirmar 123.crdownload» -> «x.zip.crdownload»
        for ruta, tam in parciales.items():
            antes = self._parciales.get(ruta)
            velocidad = (tam - antes[0]) / max(ahora - antes[1], 1e-3) if antes else None
            self._parciales[ruta] = (tam, ahora, velocidad)
        llegados = [r for r in actuales if r not in self._conocidos and r not in parciales
                    and r.suffix.lower() not in _IGNORAR]
        for ruta in llegados:  # completo = el tamaño no cambió entre dos vueltas
            if self._esperando.get(ruta) == actuales[ruta]:
                self._esperando.pop(ruta)
                self._conocidos.add(ruta)
                novedades.append(Novedad(f"✅ Descarga terminada: {ruta.name} ({tamano(actuales[ruta])})"))
            else:
                self._esperando[ruta] = actuales[ruta]
        for ruta in [r for r in self._parciales if r not in parciales]:
            del self._parciales[ruta]
            final = ruta.with_suffix("")
            if final not in actuales and not llegados and not renombrada:
                novedades.append(Novedad(f"⚠️ La descarga de {final.name} se cortó o se canceló."))
        self._conocidos &= set(actuales)  # lo que borraste o moviste, se olvida
        return novedades

    def lineas(self) -> list[str]:
        salida = []
        for ruta, (tam, _cuando, velocidad) in sorted(self._parciales.items()):
            ritmo = "" if velocidad is None else f" · {tamano(velocidad)}/s" if velocidad >= 1024 else " · detenida"
            salida.append(f"⬇️ {ruta.with_suffix('').name} · {tamano(tam)}{ritmo}")
        return salida


# ---------- copias del Explorador ----------

def ventanas_de_copia() -> dict[int, str]:
    """{handle: título} de las ventanas de progreso del Explorador visibles («58% completado»)."""
    import win32gui

    vistas = {}

    def una(h, _):
        if win32gui.GetClassName(h) == "OperationStatusWindow" and win32gui.IsWindowVisible(h):
            vistas[h] = win32gui.GetWindowText(h)
    win32gui.EnumWindows(una, None)
    return vistas


class Explorador(Fuente):
    nombre = "Explorador"
    cada = 3

    def __init__(self, listar=ventanas_de_copia):
        self._listar = listar
        self._vistas: dict[int, str] = {}

    def revisar(self, ahora: float) -> list[Novedad]:
        try:
            actuales = self._listar()
        except Exception:
            return []
        novedades = []
        for h, titulo in self._vistas.items():
            if h not in actuales:
                n = re.search(r"(\d+)\s*%", titulo)
                if n and int(n.group(1)) < 95:
                    novedades.append(Novedad(f"⚠️ Se cerró una copia del Explorador al {n.group(1)} % (¿la cancelaron?)."))
                else:
                    novedades.append(Novedad("✅ El Explorador terminó de copiar/mover."))
        self._vistas = actuales
        return novedades

    def lineas(self) -> list[str]:
        return [f"📁 Explorador: {t}" for t in self._vistas.values() if t]


# ---------- Steam ----------

_KV = re.compile(r'^\s*"(\w+)"\s+"([^"]*)"', re.M)


def leer_acf(texto: str) -> dict:
    """Las claves de primer nivel de un appmanifest (name, StateFlags, BytesToDownload, BytesDownloaded…)."""
    datos = {}
    for clave, valor in _KV.findall(texto):
        datos.setdefault(clave, valor)  # la primera aparición: las de primer nivel van antes que las de depots
    return datos


def bibliotecas_steam() -> list[Path]:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as clave:
            raiz = Path(winreg.QueryValueEx(clave, "SteamPath")[0])
    except OSError:
        return []
    rutas = {raiz}
    try:
        vdf = (raiz / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="replace")
        rutas |= {Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', vdf)}
    except OSError:
        pass
    return [r / "steamapps" for r in rutas if (r / "steamapps").is_dir()]


class Steam(Fuente):
    nombre = "Steam"
    cada = 10

    def __init__(self, bibliotecas=bibliotecas_steam):
        self._bibliotecas = bibliotecas
        self._carpetas: list[Path] | None = None
        self._bajando: dict[str, dict] = {}

    def _juegos(self) -> dict[str, dict]:
        if self._carpetas is None:
            self._carpetas = self._bibliotecas()
        juegos = {}
        for carpeta in self._carpetas:
            for acf in carpeta.glob("appmanifest_*.acf"):
                try:
                    juegos[acf.stem.split("_")[-1]] = leer_acf(acf.read_text(encoding="utf-8", errors="replace"))
                except OSError:
                    continue
        return juegos

    @staticmethod
    def bajando(juego: dict) -> bool:
        flags = int(juego.get("StateFlags", "4") or 4)
        total, hecho = int(juego.get("BytesToDownload", 0) or 0), int(juego.get("BytesDownloaded", 0) or 0)
        return bool(flags & (2 | 256 | 512 | 1024)) or 0 < hecho < total

    def revisar(self, ahora: float) -> list[Novedad]:
        juegos = self._juegos()
        ahora_bajando = {i: j for i, j in juegos.items() if self.bajando(j)}
        novedades = []
        for appid, antes in self._bajando.items():
            if appid not in ahora_bajando:
                juego = juegos.get(appid)
                if juego and int(juego.get("StateFlags", 0) or 0) & 4:
                    novedades.append(Novedad(f"🎮 Steam terminó: {juego.get('name', appid)} ya está listo para jugar."))
                elif juego is None:
                    novedades.append(Novedad(f"🎮 Steam ya no muestra {antes.get('name', appid)} (¿lo quitaste?)."))
        self._bajando = ahora_bajando
        return novedades

    def lineas(self) -> list[str]:
        salida = []
        for juego in self._bajando.values():
            total, hecho = int(juego.get("BytesToDownload", 0) or 0), int(juego.get("BytesDownloaded", 0) or 0)
            avance = f"{100 * hecho / total:.0f} % ({tamano(hecho)} de {tamano(total)})" if total else "preparando"
            pausa = " · en pausa" if int(juego.get("StateFlags", 0) or 0) & 512 else ""
            salida.append(f"🎮 Steam · {juego.get('name', '?')}: {avance}{pausa}")
        return salida


# ---------- ComfyUI ----------

def _http(url: str, espera: float = 3):
    with urllib.request.urlopen(url, timeout=espera) as r:
        return r.read()


_IMAGEN = {".png", ".jpg", ".jpeg", ".webp"}
_VIDEO = {".mp4", ".webm", ".mov", ".mkv", ".gif"}
_AUDIO = {".mp3", ".wav", ".flac", ".ogg", ".opus", ".m4a"}
MEDIOS = _IMAGEN | _VIDEO | _AUDIO
LIMITE_VIDEO = 48 * 2**20  # un bot de Telegram manda videos de hasta 50 MB
_CARGADORES = ("unet_name", "ckpt_name")  # el modelo principal de un flujo (no CLIP, VAE ni LoRA)


def modelos(grafo: dict | None) -> list[str]:
    """Los modelos que carga un flujo en formato API («qwen-image-2.1-UC-Q4_K_M.gguf»): así AXIOM dice cuál usó de
    verdad. El 29/10 Gemini inventó «Qwen 2.5» y que no era el uncensored (sí lo era)."""
    vistos = []
    for nodo in (grafo or {}).values():
        for clave in _CARGADORES:
            valor = (nodo.get("inputs") or {}).get(clave) if isinstance(nodo, dict) else None
            if isinstance(valor, str) and valor not in vistos:
                vistos.append(valor)
    return vistos


def _clave_ruta(ruta) -> str:
    return os.path.normcase(os.path.abspath(str(ruta)))


def lisa(datos: bytes) -> bool:
    """Una imagen de un solo color (en blanco, en negro): al flujo le faltó algo. Se vio con un flujo de «detalle»
    corrido sin su imagen de entrada: salió blanca y llegó a Telegram como si estuviera bien."""
    try:
        from PIL import Image, ImageStat

        with Image.open(io.BytesIO(datos)) as imagen:
            return ImageStat.Stat(imagen.convert("L").resize((64, 64))).stddev[0] < 3
    except Exception:
        return False


def achicar_video(datos: bytes) -> bytes | None:
    """Un video de más de 50 MB, recomprimido (720p, H.264) para que Telegram lo acepte. None si no se pudo."""
    try:
        import imageio_ffmpeg

        with tempfile.TemporaryDirectory() as carpeta:
            entrada, salida = Path(carpeta) / "entrada.mp4", Path(carpeta) / "salida.mp4"
            entrada.write_bytes(datos)
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-i", str(entrada), "-vf", "scale='min(1280,iw)':-2",
                            "-c:v", "libx264", "-crf", "28", "-preset", "veryfast", "-c:a", "aac", "-b:a", "96k",
                            str(salida)], capture_output=True, timeout=600, check=True)
            achicado = salida.read_bytes()
    except Exception:
        return None
    return achicado if len(achicado) <= LIMITE_VIDEO else None


def _bajar(url: str, pedir, archivo: dict, espera: float) -> bytes | None:
    consulta = urllib.parse.urlencode({"filename": archivo["filename"], "subfolder": archivo.get("subfolder", ""),
                                       "type": archivo.get("type", "output")})
    try:
        return pedir(f"{url}/view?{consulta}", espera)
    except Exception:
        return None


def _en_disco(archivo: dict) -> Path:
    carpeta = COMFY_SALIDA if archivo.get("type", "output") == "output" else COMFY_SALIDA.parent / archivo["type"]
    return carpeta / archivo.get("subfolder", "") / archivo["filename"]


def terminado_comfy(url: str, pedir, entrada: dict, quien: str, segundos: float, cola: str = "",
                    categoria: str = "aviso_centinela", modelo: str = "") -> Novedad:
    """Lo que salió de un trabajo de /history: error, el video (SaveVideo lo anota como un .mp4 entre las «images»)
    o la primera imagen. Va como la foto o el video del aviso, con la ruta donde quedó en el PC; `archivos` lleva todo
    (imágenes, videos y audios) para el chat de AXIOM."""
    estado = entrada.get("status", {})
    tiempo = duracion(segundos)
    if estado.get("status_str") == "error":
        detalle = next((m[1] for m in estado.get("messages", []) if m and m[0] == "execution_error"), {})
        return Novedad(f"❌ {quien} falló ({tiempo}) en {detalle.get('node_type', '?')}: "
                       f"{str(detalle.get('exception_message', '')).strip()[:300]}{cola}", categoria=categoria)
    salidas = [i for salida in entrada.get("outputs", {}).values() for clave in ("images", "gifs", "videos", "audio")
               for i in salida.get(clave, []) if isinstance(i, dict) and i.get("filename")]
    guardadas = [i for i in salidas if i.get("type") == "output"] or salidas  # un flujo con solo vista previa: «temp»
    videos = [i for i in guardadas if Path(i["filename"]).suffix.lower() in _VIDEO]
    imagenes = [i for i in guardadas if Path(i["filename"]).suffix.lower() in _IMAGEN]
    audios = [i for i in guardadas if Path(i["filename"]).suffix.lower() in _AUDIO]
    n, partes = Novedad("", categoria=categoria), []
    n.archivos = [str(_en_disco(i)) for i in videos + imagenes + audios]
    if videos:
        datos = _bajar(url, pedir, videos[0], 180)
        n.video = achicar_video(datos) if datos and len(datos) > LIMITE_VIDEO else datos
        partes.append(f"{len(videos)} video{'s' if len(videos) != 1 else ''}"
                      + ("" if n.video or not datos else " (pesa más de 50 MB: quedó en el PC)"))
    if imagenes:
        datos = _bajar(url, pedir, imagenes[0], 30)
        if datos and lisa(datos) and not videos:
            return Novedad(f"⚠️ {quien} terminó ({tiempo}), pero la imagen salió lisa (de un solo color): al flujo le "
                           "faltó algo (una imagen de entrada, un modelo o el prompt). No te la mando como si estuviera "
                           f"bien; revisa el flujo en ComfyUI.{cola}", categoria=categoria)
        if not videos:
            n.imagen = datos if datos and len(datos) < 10 * 2**20 else None  # Telegram: fotos de hasta 10 MB
        partes.append(f"{len(imagenes)} {'imagen' if len(imagenes) == 1 else 'imágenes'}")
    if audios:
        if not videos and not imagenes:
            datos = _bajar(url, pedir, audios[0], 120)
            n.audio = datos if datos and len(datos) <= LIMITE_VIDEO else None
        partes.append(f"{len(audios)} audio{'s' if len(audios) != 1 else ''}")
    if modelo:
        partes.append(f"modelo {modelo}")
    principal = (videos or imagenes or audios or [None])[0]
    donde = (f"\n📁 {COMFY_SALIDA / principal.get('subfolder', '') / principal['filename']}"
             if principal and principal.get("type") == "output" else "")
    n.texto = f"🎨 {quien} terminó ({tiempo}) · {' · '.join(partes) or 'sin imágenes'}{cola}.{donde}"
    return n


# Errores que piden cerrar y abrir ComfyUI limpio (la GPU o su entorno quedaron mal) y errores que no se arreglan
# relanzando (al flujo le falta algo: un modelo, un archivo, una entrada): esos se avisan sin reintentar.
REINICIAR = re.compile(r"cudnn|cuda error|cublas|device-side|illegal memory|sublibrary", re.I)
SIN_ARREGLO = re.compile(r"value not in list|required input|no such file|not found|does not exist|invalid prompt|"
                         r"missing", re.I)
REINTENTOS = 2  # además del primer intento
CAIDO_S = 45  # ComfyUI sin responder tanto tiempo y con el puerto cerrado = se cayó con el trabajo
TRABAJOS_COMFY: dict[str, dict] = {}  # id original -> {estado, detalle, intento, id}: lo lee resultado_imagen
# relanzar(grafo, reiniciar) -> prompt_id del plugin de ComfyUI (lo pone al cargarse). Un trabajo retomado tras
# reiniciar AXIOM no lo trae: antes se rendía al primer fallo («se cayó… No lo intento más», 29/10 17:06).
relanzar_comfy = None


class TrabajoComfy(Fuente):
    """Un trabajo que encolaste con AXIOM (generar_imagen): avisa cuando sale, con la imagen y tu prompt. Si falla
    (error en un nodo, ComfyUI se cae o pierde el trabajo), lo relanza solo con la memoria limpia hasta REINTENTOS
    veces (relanzar, del plugin: libera RAM y VRAM y, si el error es de CUDA/cuDNN, abre ComfyUI de nuevo), y te avisa
    cada vez. Antes solo se enteraba el panel: a ti nadie te lo decía."""
    cada = 3
    MAXIMO_S = 3600

    def __init__(self, prompt_id: str, flujo: str = "", prompt: str = "", url: str = "", pedir=_http,
                 desde: float | None = None, liberar=gpu_comfy.liberar, grafo: dict | None = None, relanzar=None,
                 reintentos: int = REINTENTOS, abierto=gpu_comfy.abierto, que: str = "la imagen"):
        """grafo + relanzar(grafo, reiniciar) -> prompt_id nuevo: para volver a lanzarlo (sin grafo solo avisa). El
        grafo se guarda en vigia.json: un trabajo retomado tras reiniciar AXIOM también se relanza (con relanzar_comfy)."""
        self.prompt_id, self.flujo, self.prompt = prompt_id, flujo, prompt
        self.que = que  # «la imagen», «el video», «el audio»: lo que dicen los avisos
        self.original = prompt_id
        self.url = (url or os.environ.get("COMFYUI_URL") or "http://127.0.0.1:8188").rstrip("/")
        self._pedir, self._liberar, self._abierto = pedir, liberar, abierto
        self.grafo, self._relanzar, self.reintentos = grafo, relanzar, reintentos
        self.desde = desde or time.time()
        self.nombre = f"ComfyUI · {flujo or prompt_id[:8]}"
        self.terminada = False
        self.intento = 0
        self._caido_desde: float | None = None
        self._fuera_de_cola = 0
        self._mirada_cola = 0.0
        self._hilo: threading.Thread | None = None
        self._error_relanzar = ""
        self.modelo = " + ".join(modelos(grafo))
        _SEGUIDOS.add(prompt_id)
        con = f" (modelo {self.modelo})" if self.modelo else ""
        self._anotar("generando", f"Generando con «{flujo}»{con} (lo sigo y te aviso apenas salga).")

    @property
    def clave(self) -> dict:
        return {"tipo": "comfy", "objetivo": self.prompt_id, "flujo": self.flujo, "prompt": self.prompt, "desde": self.desde,
                "grafo": self.grafo, "que": self.que}

    @property
    def _relanzador(self):
        return self._relanzar or relanzar_comfy

    def _anotar(self, estado: str, detalle: str) -> None:
        TRABAJOS_COMFY[self.original] = {"estado": estado, "detalle": detalle, "intento": self.intento + 1,
                                         "id": self.prompt_id}

    def revisar(self, ahora: float) -> list[Novedad]:
        if self._hilo is not None:  # relanzando (puede tardar: abrir ComfyUI de nuevo son 1-2 min)
            if self._hilo.is_alive():
                return []
            self._hilo = None
            if self._error_relanzar:
                return [self._final(ahora, f"no pude relanzarlo ({self._error_relanzar})")]
            # relanzado: sigue de largo y mira el trabajo nuevo en esta misma vuelta
        if ahora - self.desde > self.MAXIMO_S:
            return [self._final(ahora, "lleva más de una hora sin terminar: dejo de esperarlo")]
        try:
            entrada = json.loads(self._pedir(f"{self.url}/history/{self.prompt_id}")).get(self.prompt_id)
        except Exception:  # ocupado o reiniciándose... o se cayó: eso se sabe porque el puerto queda cerrado
            self._caido_desde = self._caido_desde or ahora
            if ahora - self._caido_desde >= CAIDO_S and not self._abierto(self.url):
                return self._fallo(ahora, "se cayó: ComfyUI se cerró con el trabajo a medias", reiniciar=True)
            return []
        self._caido_desde = None
        if not entrada:
            return self._sigue_en_cola(ahora)
        estado = entrada.get("status", {})
        if estado.get("status_str") == "error":
            detalle = next((m[1] for m in estado.get("messages", []) if m and m[0] == "execution_error"), {})
            mensaje = str(detalle.get("exception_message", "")).strip()
            if not SIN_ARREGLO.search(mensaje):
                return self._fallo(ahora, f"falló en {detalle.get('node_type', '?')}: {mensaje[:200]}",
                                   reiniciar=bool(REINICIAR.search(mensaje)))
        self.terminada = True
        n = terminado_comfy(self.url, self._pedir, entrada, self.flujo or "ComfyUI", ahora - self.desde,
                            categoria="aviso_imagen", modelo=self.modelo)
        if n.texto.startswith(("❌", "⚠️")):  # un error que relanzar no arregla, o la imagen salió lisa
            n.voz = f"La generación con {self.flujo} falló y no se arregla relanzándola: revisa el flujo."
            self._anotar("fallo", n.texto)
        else:
            reintento = f" (al intento {self.intento + 1})" if self.intento else ""
            que = "el audio" if n.audio else "la generación" if n.video else "la imagen"
            n.voz = f"Listo, terminó {que} con {self.flujo}{reintento}."
            self._anotar("listo", n.texto.replace("🎨 ", "Lista: ", 1))
        if self.intento:
            n.texto = n.texto.replace(" terminó (", f" terminó al intento {self.intento + 1} (", 1)
        if self.prompt:
            n.texto += f"\n📝 {self.prompt[:300]}"
        if self._liberar:
            self._liberar(self.url)  # regla 3 de axiom/gpu_comfy.py: ComfyUI suelta VRAM y RAM si no queda más en cola
        return [n]

    def _sigue_en_cola(self, ahora: float) -> list[Novedad]:
        """Sin historia todavía: ¿está en la cola? Si ComfyUI se reinició, el trabajo ya no está en ninguna parte."""
        if ahora - self._mirada_cola < 20:
            return []
        self._mirada_cola = ahora
        try:
            cola = json.loads(self._pedir(f"{self.url}/queue"))
        except Exception:
            return []
        ids = {p[1] for clave in ("queue_running", "queue_pending") for p in cola.get(clave, []) if len(p) > 1}
        self._fuera_de_cola = 0 if self.prompt_id in ids else self._fuera_de_cola + 1
        if self._fuera_de_cola >= 2:  # dos miradas seguidas: ni en la cola ni en el historial
            return self._fallo(ahora, "se perdió: ComfyUI ya no lo tiene (¿se reinició?)", reiniciar=False)
        return []

    def _fallo(self, ahora: float, motivo: str, reiniciar: bool) -> list[Novedad]:
        if self._relanzador is None or self.grafo is None or self.intento >= self.reintentos:
            return [self._final(ahora, motivo)]
        self.intento += 1
        self._caido_desde, self._fuera_de_cola, self._error_relanzar = None, 0, ""
        como = ("cierro ComfyUI, lo abro limpio" if reiniciar else "libero la RAM y la VRAM") + " y lo lanzo de nuevo"
        self._anotar("reintentando", f"Falló ({motivo}). Lo estoy relanzando solo: intento {self.intento + 1} de "
                                     f"{self.reintentos + 1}.")
        self._hilo = threading.Thread(target=self._otra_vez, args=(reiniciar,), daemon=True, name="comfy-reintento")
        self._hilo.start()
        return [Novedad(f"⚠️ {self.nombre} {motivo}.\n🔁 Lo intento de nuevo solo: {como} (intento {self.intento + 1} "
                        f"de {self.reintentos + 1}).", categoria="aviso_imagen",
                        voz=f"{self.que.capitalize()} con {self.flujo} falló. {como.capitalize()}, intento "
                            f"{self.intento + 1}.")]

    def _otra_vez(self, reiniciar: bool) -> None:
        try:
            nuevo = self._relanzador(self.grafo, reiniciar)
        except Exception as e:
            self._error_relanzar = str(e)[:200]
            return
        _SEGUIDOS.add(nuevo)
        self.prompt_id, self._mirada_cola = nuevo, 0.0
        self._anotar("generando", f"Generando de nuevo con «{self.flujo}» (intento {self.intento + 1} de "
                                  f"{self.reintentos + 1}).")

    def _final(self, ahora: float, motivo: str) -> Novedad:
        self.terminada = True
        veces = f" (lo intenté {self.intento + 1} veces)" if self.intento else ""
        texto = f"❌ {self.nombre} {motivo}{veces}. No lo intento más."
        self._anotar("fallo", texto + " ¿Lo lanzo de nuevo o reviso el flujo?")
        if self.prompt:
            texto += f"\n📝 {self.prompt[:300]}"
        if self._liberar:
            self._liberar(self.url)
        return Novedad(texto, categoria="aviso_imagen",
                       voz=f"{self.que.capitalize()} con {self.flujo} falló{' otra vez' if self.intento else ''}: {motivo[:120]}. "
                           "No lo intento más.")

    def lineas(self) -> list[str]:
        if self._hilo is not None:
            return [f"🔁 {self.nombre}: relanzando (intento {self.intento + 1} de {self.reintentos + 1})"]
        intento = f" · intento {self.intento + 1}" if self.intento else ""
        return [f"🎨 {self.nombre}: generando hace {duracion(time.time() - self.desde)}{intento}"]


class GuardiaComfy(Fuente):
    """Mientras AXIOM tenga algo que ver con ComfyUI (lo usó, o soltó el modelo local por él): si lo abrió AXIOM, lo
    cierra tras `minutos()` sin trabajo y con la cola vacía; cuando ComfyUI se cierra (por AXIOM o por ti), AXIOM
    vuelve a lo de antes (gpu_comfy.cerrado: el modelo local, Gemma de la voz)."""
    nombre = "ComfyUI (GPU)"
    cada = 15

    def __init__(self, minutos=lambda: 5.0, abierto=gpu_comfy.abierto, cola_vacia=gpu_comfy.cola_vacia,
                 cerrar=gpu_comfy.cerrar_comfyui):
        self._minutos, self._abierto, self._cola_vacia, self._cerrar = minutos, abierto, cola_vacia, cerrar
        self.terminada = False
        gpu_comfy.estado["guardia"] = True

    @property
    def clave(self) -> dict:
        return {"tipo": "guardia_comfy", "objetivo": ""}

    def revisar(self, ahora: float) -> list[Novedad]:
        if not self._abierto():
            self.terminada = True
            gpu_comfy.estado["guardia"] = False
            gpu_comfy.cerrado()
            return []
        minutos = float(self._minutos() or 0)
        if (gpu_comfy.estado["abierto_por_axiom"] and minutos > 0
                and ahora - gpu_comfy.estado["ultimo_trabajo"] >= minutos * 60 and self._cola_vacia()):
            self._cerrar()  # la próxima vuelta lo ve cerrado y AXIOM vuelve a lo de antes
        return []

    def lineas(self) -> list[str]:
        if not gpu_comfy.estado["abierto_por_axiom"]:
            return []
        return [f"🎨 ComfyUI abierto por AXIOM: se cierra solo tras {float(self._minutos() or 0):g} min sin trabajo"]


# Lo que mandan los plugins (generar_imagen): Novedad = avisar ya; Fuente = vigilar hasta que termine. El Vigia lo toma
# en su próxima vuelta (máx. TICK_S) y lo avisa por Telegram y en el HUD aunque el modo centinela esté apagado.
_EXTERNO: list = []
_SEGUIDOS: set[str] = set()  # prompt_id que ya sigue un TrabajoComfy: la fuente general de ComfyUI no los repite
GENERADOS: list[str] = []  # lo último que salió de ComfyUI (rutas, lo más nuevo al final): mostrar_en_pantalla
_MOSTRADOS: set[str] = set()  # rutas que ya llegaron al chat: SalidaComfy no las repite


def recientes(carpeta: Path = COMFY_SALIDA, desde: float = 0.0) -> list[tuple[float, Path]]:
    """(fecha, ruta) de las imágenes, videos y audios en la carpeta y sus subcarpetas, cambiados desde `desde`."""
    salida = []
    try:
        entradas = list(os.scandir(carpeta))
    except OSError:
        return salida
    for e in entradas:
        try:
            if e.is_dir():
                salida += recientes(Path(e.path), desde)
            elif Path(e.name).suffix.lower() in MEDIOS and e.stat().st_mtime >= desde:
                salida.append((e.stat().st_mtime, Path(e.path)))
        except OSError:
            continue
    return salida


def ultimos_generados(cuantas: int = 1, tipo: str = "") -> list[str]:
    """Las últimas `cuantas` cosas que salieron de ComfyUI (tipo imagen|video|audio o todo): primero lo que entregó
    esta sesión; si no alcanza (AXIOM recién abierto), lo más nuevo de la carpeta output."""
    extensiones = {"imagen": _IMAGEN, "video": _VIDEO, "audio": _AUDIO}.get(tipo, MEDIOS)
    elegidos = [r for r in reversed(GENERADOS) if Path(r).suffix.lower() in extensiones and Path(r).is_file()]
    if len(elegidos) < cuantas:
        vistos = {_clave_ruta(r) for r in elegidos}
        en_disco = sorted(recientes(COMFY_SALIDA), reverse=True)
        elegidos += [str(r) for _f, r in en_disco if r.suffix.lower() in extensiones and _clave_ruta(r) not in vistos]
    return list(reversed(elegidos[:cuantas]))  # en el orden en que salieron


class SalidaComfy(Fuente):
    """Todo lo que ComfyUI guarda (imagen, video o audio), lo hayas pedido a AXIOM o lanzado tú en ComfyUI, aparece
    en el chat de AXIOM para verlo en grande o darle play. Solo al chat: a Telegram va lo que le pediste a AXIOM."""
    nombre = "ComfyUI (chat)"
    cada = 10
    QUIETO_S = 15  # lo que pediste a AXIOM lo entrega antes su TrabajoComfy (con tu prompt): esto no lo repite

    def __init__(self, carpeta: Path = COMFY_SALIDA):
        self.carpeta, self.desde = Path(carpeta), time.time()

    def revisar(self, ahora: float) -> list[Novedad]:
        nuevos = [str(r) for fecha, r in sorted(recientes(self.carpeta, self.desde))
                  if ahora - fecha >= self.QUIETO_S and _clave_ruta(r) not in _MOSTRADOS]
        if not nuevos:
            return []
        for r in nuevos:  # aunque el chat no lo pinte, no se vuelve a avisar
            _MOSTRADOS.add(_clave_ruta(r))
        cuantos = f"{len(nuevos)} archivos" if len(nuevos) > 1 else Path(nuevos[0]).name
        return [Novedad(f"🎨 ComfyUI guardó {cuantos}.", categoria="aviso_imagen", archivos=nuevos, solo_chat=True)]
_CANDADO_EXTERNO = threading.Lock()


def reportar(novedad: "Novedad") -> None:
    with _CANDADO_EXTERNO:
        _EXTERNO.append(novedad)


def seguir(fuente: Fuente) -> None:
    with _CANDADO_EXTERNO:
        _EXTERNO.append(fuente)


class ComfyUI(Fuente):
    nombre = "ComfyUI"
    cada = 5

    def __init__(self, url: str = "", pedir=_http):
        self.url = (url or os.environ.get("COMFYUI_URL") or "http://127.0.0.1:8188").rstrip("/")
        self._pedir = pedir
        self._corriendo: dict[str, float] = {}  # prompt_id -> desde
        self._en_cola = 0
        self._en_linea = False

    def revisar(self, ahora: float) -> list[Novedad]:
        try:
            cola = json.loads(self._pedir(self.url + "/queue"))
        except Exception:
            caido = self._en_linea and self._corriendo
            self._en_linea, self._corriendo, self._en_cola = False, {}, 0
            return [Novedad("⚠️ ComfyUI se cerró con trabajos a medias.")] if caido else []
        self._en_linea = True
        corriendo = [p[1] for p in cola.get("queue_running", []) if len(p) > 1]
        pendientes = {p[1] for p in cola.get("queue_pending", []) if len(p) > 1}
        self._en_cola = len(pendientes)
        novedades = []
        for pid, desde in list(self._corriendo.items()):
            if pid not in corriendo and pid not in pendientes:
                del self._corriendo[pid]
                if pid not in _SEGUIDOS:  # lo que pediste a AXIOM lo entrega su TrabajoComfy, con tu prompt
                    novedades.append(self._terminado(pid, ahora - desde))
        for pid in corriendo:
            self._corriendo.setdefault(pid, ahora)
        return novedades

    def _terminado(self, pid: str, segundos: float) -> Novedad:
        quedan = f" · quedan {self._en_cola} en cola" if self._en_cola else ""
        try:
            entrada = json.loads(self._pedir(f"{self.url}/history/{pid}")).get(pid, {})
        except Exception:
            return Novedad(f"🎨 ComfyUI terminó un trabajo ({duracion(segundos)}){quedan}.")
        return terminado_comfy(self.url, self._pedir, entrada, "ComfyUI", segundos, quedan)

    def lineas(self) -> list[str]:
        if not self._corriendo and not self._en_cola:
            return []
        desde = min(self._corriendo.values(), default=time.time())
        trabajando = f"generando hace {duracion(time.time() - desde)}" if self._corriendo else "en espera"
        return [f"🎨 ComfyUI: {trabajando}" + (f" · {self._en_cola} en cola" if self._en_cola else "")]


# ---------- el PC ----------

class PC(Fuente):
    nombre = "PC"
    cada = 30

    def __init__(self, ajustes=lambda: {}):
        self._ajustes = ajustes
        self._linea = ""
        self._alertado: dict[str, float] = {}

    def _alerta(self, clave: str, texto: str, ahora: float) -> list[Novedad]:
        if ahora - self._alertado.get(clave, -1e9) < 3600:  # la misma alerta, una vez por hora
            return []
        self._alertado[clave] = ahora
        return [Novedad(texto)]

    def revisar(self, ahora: float) -> list[Novedad]:
        import psutil

        from axiom.hud.sistema_datos import discos, nvidia

        gpu = nvidia()
        partes = [f"CPU {psutil.cpu_percent():.0f} %", f"RAM {psutil.virtual_memory().percent:.0f} %"]
        novedades = []
        if gpu:
            partes.append(f"GPU {gpu.uso:.0f} %" if gpu.uso is not None else "GPU")
            if gpu.temp is not None:
                partes.append(f"{gpu.temp:.0f} °C")
                umbral = float(self._ajustes().get("temperatura_gpu", 85))
                if gpu.temp >= umbral:
                    novedades += self._alerta("gpu", f"🌡️ La GPU está a {gpu.temp:.0f} °C (aviso desde {umbral:.0f}).", ahora)
            if gpu.vram_usada is not None and gpu.vram_total:
                partes.append(f"VRAM {gpu.vram_usada:.1f}/{gpu.vram_total:.0f} GB".replace(".", ","))
        minimo = float(self._ajustes().get("disco_minimo_gb", 5))
        for d in discos():
            if d.libre < minimo:
                novedades += self._alerta(f"disco{d.unidad}", f"💾 Queda poco espacio en {d.unidad} ({d.libre:.1f} GB libres)."
                                          .replace(".", ",", 1), ahora)
        self._linea = "🖥️ " + " · ".join(partes)
        return novedades

    def lineas(self) -> list[str]:
        return [self._linea] if self._linea else []


# ---------- a pedido: una carpeta o un programa ----------

def medir(ruta: Path, tope: int = 300_000) -> tuple[int, int]:
    """(bytes, archivos) de una carpeta o archivo, sin pasar de `tope` archivos (una carpeta enorme no frena todo)."""
    if ruta.is_file():
        return ruta.stat().st_size, 1
    total = cuantos = 0
    pendientes = [ruta]
    while pendientes and cuantos < tope:
        try:
            with os.scandir(pendientes.pop()) as entradas:
                for e in entradas:
                    if e.is_dir(follow_symlinks=False):
                        pendientes.append(Path(e.path))
                    elif e.is_file(follow_symlinks=False):
                        total += e.stat().st_size
                        cuantos += 1
        except OSError:
            continue
    return total, cuantos


class Carpeta(Fuente):
    """Avisa cuando la carpeta (o archivo) creció y después se quedó quieta: la copia, el render o la descarga terminó."""
    cada = 15

    def __init__(self, ruta: str | Path, quieta_s: float = 60, medir=medir):
        self.ruta = Path(ruta).expanduser()
        self.nombre = self.ruta.name or str(self.ruta)
        self.quieta_s, self._medir = quieta_s, medir
        self._antes: tuple[int, int] | None = None
        self._cambio = 0.0
        self._ritmo = 0.0
        self._crecio = False
        self.terminada = False

    @property
    def clave(self) -> dict:
        return {"tipo": "carpeta", "objetivo": str(self.ruta)}

    def revisar(self, ahora: float) -> list[Novedad]:
        if not self.ruta.exists():
            return []
        actual = self._medir(self.ruta)
        if self._antes is not None and actual != self._antes:
            self._ritmo = (actual[0] - self._antes[0]) / max(ahora - self._cambio, 1e-3) if self._cambio else 0.0
            self._crecio, self._cambio = True, ahora
        elif self._antes is None:
            self._cambio = ahora
        self._antes = actual
        if self._crecio and ahora - self._cambio >= self.quieta_s:
            self.terminada = True
            return [Novedad(f"✅ {self.nombre} dejó de cambiar: {tamano(actual[0])} en {actual[1]} archivo"
                            f"{'s' if actual[1] != 1 else ''}. Parece que terminó.")]
        return []

    def lineas(self) -> list[str]:
        if self._antes is None:
            return [f"📂 {self.nombre}: midiendo…"]
        estado = f" · {tamano(self._ritmo)}/s" if self._ritmo > 1024 and time.time() - self._cambio < 60 else \
            (" · sin cambios todavía" if not self._crecio else " · quieta")
        return [f"📂 {self.nombre}: {tamano(self._antes[0])} · {self._antes[1]} archivos{estado}"]


class Programa(Fuente):
    """Avisa cuando se cierra un programa (un instalador, un render, un juego que se actualiza)."""
    cada = 5

    def __init__(self, nombre: str, buscar=None):
        self.nombre = nombre
        self._buscar = buscar or self._procesos
        self._desde = time.time()
        self.terminada = False

    @property
    def clave(self) -> dict:
        return {"tipo": "programa", "objetivo": self.nombre}

    def _procesos(self) -> list:
        import psutil

        buscado = plano(self.nombre).removesuffix(".exe")
        return [p for p in psutil.process_iter(["name"]) if buscado in plano(p.info["name"] or "")]

    def revisar(self, ahora: float) -> list[Novedad]:
        if self._buscar():
            return []
        self.terminada = True
        return [Novedad(f"✅ Se cerró {self.nombre} (lo vigilé {duracion(ahora - self._desde)}).")]

    def lineas(self) -> list[str]:
        return [f"⚙️ {self.nombre}: sigue abierto ({duracion(time.time() - self._desde)})"]


# ---------- el modo centinela ----------

class Vigia:
    def __init__(self, ruta: Path, ajustes=lambda: {}, claude=None, bus=None, avisar=None, telegram=lambda: None,
                 frase=None, fuentes=None):
        """avisar(texto, botones, frase, ventana, extra) -> ids (axiom.avisos.Avisos.mandar, con captura).
        telegram: () -> PuertaTelegram (para editar el panel). fuentes: () -> lista de Fuente (pruebas)."""
        self.ruta, self.ajustes, self.claude, self.bus = Path(ruta), ajustes, claude, bus
        self._avisar, self._telegram = avisar, telegram
        self._frase = frase or (lambda _c, **_d: "")
        self._hacer_fuentes = fuentes or self._fuentes_por_defecto
        self.activo, self.desde = False, 0.0
        self._fuentes: list[Fuente] = []
        # Siempre, con el modo centinela apagado: lo que ComfyUI guarda llega al chat (las pruebas pasan sus fuentes).
        self._siempre: list[Fuente] = [SalidaComfy()] if fuentes is None and ajustes().get("chat_comfy", True) else []
        self._a_pedido: list[Fuente] = []
        self._ultima: dict[int, float] = {}
        self._panel_id: int | None = None
        self._panel_texto = ""
        self._panel_hora = 0.0
        self._resumen_hora = 0.0
        self._candado = threading.RLock()
        self._parar = threading.Event()
        self._cargar()

    def _fuentes_por_defecto(self) -> list[Fuente]:
        a = self.ajustes()
        fuentes: list[Fuente] = [Descargas(a.get("descargas") or ["~/Downloads"])]
        if a.get("explorador", True):
            fuentes.append(Explorador())
        if a.get("steam", True):
            fuentes.append(Steam())
        if a.get("comfyui", True):
            fuentes.append(ComfyUI(a.get("comfyui_url", "")))
        if a.get("pc", True):
            fuentes.append(PC(self.ajustes))
        return fuentes

    # ---------- estado guardado ----------

    def _cargar(self) -> None:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        self.activo, self.desde = bool(datos.get("activo")), float(datos.get("desde") or 0)
        self._panel_id = datos.get("panel")
        for v in datos.get("vigilancias", []):
            try:
                if v["tipo"] == "guardia_comfy":  # lo vuelve a poner la app si hace falta
                    continue
                if v["tipo"] == "comfy":  # una imagen que se estaba generando cuando AXIOM se cerró
                    self._a_pedido.append(TrabajoComfy(v["objetivo"], v.get("flujo", ""), v.get("prompt", ""),
                                                       desde=v.get("desde"), grafo=v.get("grafo"),
                                                       que=v.get("que", "la imagen")))
                else:
                    self._a_pedido.append(Carpeta(v["objetivo"]) if v["tipo"] == "carpeta" else Programa(v["objetivo"]))
            except (KeyError, TypeError):
                continue
        if self.activo:
            self._fuentes = self._hacer_fuentes()

    def _guardar(self) -> None:
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            self.ruta.write_text(json.dumps({"activo": self.activo, "desde": self.desde, "panel": self._panel_id,
                                             "vigilancias": [f.clave for f in self._a_pedido]}), encoding="utf-8")
        except OSError:
            pass

    # ---------- el ciclo ----------

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, daemon=True, name="centinela").start()

    def detener(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        while not self._parar.wait(TICK_S):
            try:
                self.tick()
            except Exception as e:
                if self.bus:
                    self.bus.emitir("error", texto=f"Modo centinela: {e}")

    def tick(self, ahora: float | None = None) -> list[Novedad]:
        ahora = ahora or time.time()
        with _CANDADO_EXTERNO:
            externo = _EXTERNO[:]
            _EXTERNO.clear()
        with self._candado:
            novedades = [n for n in externo if isinstance(n, Novedad)]
            nuevas = [f for f in externo if isinstance(f, Fuente)]
            self._a_pedido += nuevas
            if nuevas:
                self._guardar()
            fuentes = self._siempre + (self._fuentes if self.activo else []) + self._a_pedido
            for f in fuentes:
                if ahora - self._ultima.get(id(f), 0) >= f.cada:
                    self._ultima[id(f)] = ahora
                    try:
                        novedades += f.revisar(ahora)
                    except Exception as e:  # una fuente rota (Steam movido, permisos) no apaga las otras
                        if self.bus:
                            self.bus.emitir("error", texto=f"Modo centinela ({f.nombre}): {e}")
            terminadas = [f for f in self._a_pedido if getattr(f, "terminada", False)]
            for f in terminadas:
                self._a_pedido.remove(f)
            if terminadas:
                self._guardar()
        for n in novedades:
            self._contar(n)
        a = self.ajustes()
        if self.activo:
            resumen = float(a.get("resumen_min", 0) or 0) * 60
            if resumen and ahora - self._resumen_hora >= resumen:
                self._resumen_hora = ahora
                self.refrescar(nuevo=True, ahora=ahora)
            elif novedades or ahora - self._panel_hora >= float(a.get("panel_s", 30)):
                self.refrescar(ahora=ahora)
        return novedades

    def _contar(self, n: Novedad) -> None:
        for r in n.archivos:  # para «muéstramela en grande» (mostrar_en_pantalla) y para que SalidaComfy no la repita
            _MOSTRADOS.add(_clave_ruta(r))
            GENERADOS.append(r)
        del GENERADOS[:-50]
        if self.bus:  # voz: la versión corta que la app te dice y deja en el chat (antes solo salía una burbuja)
            self.bus.emitir("centinela", evento="novedad", texto=n.texto, voz=n.voz, archivos=n.archivos,
                            titulo="ComfyUI" if n.categoria == "aviso_imagen" else "Modo centinela")
        if self._avisar and not n.solo_chat:
            extra = {"video": n.video} if n.video else {}
            if n.audio:
                extra = {"audio": n.audio, "nombre_audio": Path(n.archivos[0]).name if n.archivos else "audio.mp3"}
            self._avisar(n.texto, None, self._frase(n.categoria, novedad=n.texto), extra=n.imagen, **extra)

    # ---------- el panel ----------

    def panel(self) -> str:
        """Cómo va todo, en un mensaje. Con el modo apagado igual se puede pedir (/estado)."""
        with self._candado:
            fuentes = self._fuentes if self.activo else self._hacer_fuentes()
            if not self.activo:
                for f in fuentes:  # una mirada suelta: la velocidad de las descargas sale en la próxima vuelta
                    try:
                        f.revisar(time.time())
                    except Exception:
                        pass
            lineas = []
            if self.claude is not None:
                try:
                    sesiones = self.claude.vivas()
                    conocidas = [s for s in sesiones if s.estado != "?"]
                    lineas += [self.claude.linea(s) for s in conocidas]
                    if len(sesiones) > len(conocidas):
                        lineas.append(f"❔ {len(sesiones) - len(conocidas)} sesión(es) de Claude Code sin datos "
                                      "(abiertas antes de los ganchos)")
                except Exception:
                    pass
            for f in fuentes + self._a_pedido:
                lineas += f.lineas()
        hora = f"{datetime.now():%H:%M}"
        cabeza = (f"🛰️ Modo centinela · {hora} · activo hace {duracion(time.time() - self.desde)}" if self.activo
                  else f"📊 Estado del PC · {hora}")
        cuerpo = "\n".join(lineas) or "Todo tranquilo: nada descargando, copiando ni generando."
        return f"{cabeza}\n\n{cuerpo}"

    def refrescar(self, nuevo: bool = False, ahora: float | None = None, forzar: bool = False) -> None:
        """El panel en Telegram: se edita si sigue siendo el último mensaje; si no, se borra y sale de nuevo abajo.
        forzar (botón «Actualizar»): siempre se nota, con la hora de la revisión al segundo."""
        tg = self._telegram()
        if not self.activo or not tg or not tg.activo:
            return
        texto = self.panel() + (f"\n\n🔄 Revisado a las {datetime.now():%H:%M:%S}" if forzar else "")
        botones = [[("🔄 Actualizar", "vg:actualizar"), ("🛑 Apagar centinela", "vg:apagar")]]
        with self._candado:
            self._panel_hora = ahora or time.time()
            if self._panel_id and not nuevo and tg.ultimo_id <= self._panel_id:
                if texto != self._panel_texto and tg.editar(self._panel_id, texto, botones):
                    self._panel_texto = texto
                return
            if self._panel_id:
                tg.borrar(self._panel_id)
            self._panel_id = tg.avisar(texto, botones, silencioso=not nuevo)
            self._panel_texto = texto
            self._guardar()

    # ---------- encender y apagar ----------

    def activar(self, encender: bool = True) -> str:
        with self._candado:
            if encender == self.activo:
                if encender:
                    self.refrescar(nuevo=True)
                return "El modo centinela ya estaba activo." if encender else "El modo centinela ya estaba apagado."
            self.activo = encender
            if encender:
                self.desde = self._resumen_hora = time.time()
                self._fuentes = self._hacer_fuentes()
                self._ultima.clear()
                for f in self._fuentes:  # la foto de partida: lo que ya estaba no es novedad
                    try:
                        f.revisar(self.desde)
                    except Exception:
                        pass
            else:
                self._fuentes = []
            self._guardar()
        if self.bus:
            self.bus.emitir("centinela", evento="modo", activo=encender)
        tg = self._telegram()
        conectado = bool(tg and tg.activo)
        if encender:
            self.refrescar(nuevo=True)
            return ("Modo centinela activo: te cuento por Telegram cómo van Claude Code, las descargas, las copias, "
                    "Steam, ComfyUI y el PC." if conectado else
                    "Modo centinela activo, pero Telegram no está conectado: revisa el token y tu chat_id en "
                    "Configuración > Claves.")
        if self._panel_id and conectado:  # el último panel queda como registro, sin botones
            tg.editar(self._panel_id, f"🛰️ Modo centinela apagado a las {datetime.now():%H:%M} "
                                      f"(estuvo {duracion(time.time() - self.desde)}).")
        self._panel_id = None
        self._guardar()
        return "Modo centinela apagado. Bienvenido de vuelta."

    def vigilar(self, que: str) -> str:
        """Una carpeta o archivo (avisa cuando deja de crecer) o un programa abierto (avisa cuando se cierra)."""
        que = (que or "").strip().strip('"')
        if not que:
            return "¿Qué vigilo? Dame una carpeta (por ejemplo D:\\Juegos) o el nombre de un programa abierto."
        ruta = Path(CARPETAS.get(plano(que), que)).expanduser()
        if ruta.exists():
            fuente: Fuente = Carpeta(ruta, float(self.ajustes().get("quieta_s", 60)))
            texto = f"Vigilo {ruta}: te aviso cuando deje de cambiar."
        else:
            claude = self._claude(que)
            if claude is not None:
                return claude
            fuente = Programa(que)
            if not fuente._buscar():
                return f"No encontré la carpeta ni un programa abierto llamado «{que}»."
            texto = f"Vigilo {que}: te aviso cuando se cierre."
        with self._candado:
            if any(f.clave == fuente.clave for f in self._a_pedido):
                return f"Ya estaba vigilando {fuente.nombre}."
            self._a_pedido.append(fuente)
            self._guardar()
        return texto

    def _claude(self, que: str) -> str | None:
        """«Claude Code», «la sesión de cloud» (así lo escribe Whisper), su carpeta o su tema: lo vigila claude_code.py
        con sus ganchos. None = no es una sesión de Claude (sigue como programa)."""
        if self.claude is None:
            return None
        nombrada = re.search(r"\b(?:claude|cloud)\b", plano(que))
        resto = re.sub(r"\b(?:la|el|de|del|en|sesion|sesiones|claude|cloud|code)\b", " ", plano(que)).strip()
        try:
            return self.claude.vigilar(resto if nombrada else que)
        except ValueError as e:  # SinElegir: varias sesiones (pregunta cuál) o ninguna abierta
            return str(e) if nombrada else None

    # ---------- herramientas ----------

    @herramienta(riesgo="seguro")
    def modo_centinela(self, activar: Annotated[bool, "true = encenderlo (el usuario se va), false = apagarlo (volvió)"] = True) -> str:
        """Modo centinela: mientras el usuario está lejos del PC, le avisa por Telegram (con capturas) cómo van Claude
        Code, descargas, copias del Explorador, Steam, ComfyUI y el PC, en un panel que se actualiza solo."""
        return self.activar(activar)

    @herramienta(riesgo="seguro")
    def vigilar_hasta_que_termine(self, que: Annotated[str, "Carpeta o archivo (avisa cuando deja de crecer), «Claude Code» o "
                                                             "el nombre o tema de una sesión de Claude Code (avisa cuando "
                                                             "termine), o nombre de un programa abierto (avisa cuando se cierra)"]) -> str:
        """Avisa por Telegram cuando algo termina: una copia o descarga a una carpeta, una sesión de Claude Code (también
        lo que dejó corriendo en su terminal, como una descarga) o un programa que se cierra."""
        return self.vigilar(que)

    @herramienta(riesgo="seguro")
    def estado_centinela(self) -> str:
        """Cómo va todo lo que vigila el modo centinela: Claude Code, descargas, copias, Steam, ComfyUI y el PC."""
        return self.panel()
