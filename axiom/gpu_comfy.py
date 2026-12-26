"""AXIOM y ComfyUI comparten una GPU de 16 GB. Reglas (pedidas por el usuario el 2026-10-28):

0. (2026-10-30, manda sobre todo) REGLA DE LA VRAM, axiom/vram.py: todo modelo que AXIOM carga en la GPU se libera al
   terminar de usarlo (gpu.liberar_tras_s); nada queda cargado en reposo. La regla 3 es su versión para ComfyUI.

1. Antes de que AXIOM use ComfyUI suelta lo suyo de la GPU (el modelo local, Gemma de la voz, Whisper, la voz de
   Kokoro o Qwen: habla por la CPU y no vuelve a la GPU mientras ComfyUI siga abierto) y, si estaba
   pensando con el modelo local, pasa a Gemini o Claude (antes_de_usar -> lo que registró la app con al_usar).
2. Mientras ComfyUI esté abierto, AXIOM no usa el modelo local por ninguna razón (respaldo, «modo local», bandeja):
   siempre un cerebro online. Lo aplica el núcleo con abierto().
3. Después de cada trabajo de AXIOM, con la cola vacía, ComfyUI suelta los modelos de la VRAM y la RAM (liberar). Si
   lo abrió AXIOM, lo cierra tras comfyui.cerrar_tras_min sin trabajo (cerrar_comfyui), y cuando ComfyUI se cierra
   AXIOM vuelve a lo de antes (al_cerrar: el modelo local, Gemma). Lo vigila vigia.GuardiaComfy.
4. ComfyUI se abre con el entorno limpio (entorno_limpio): sin el cuDNN del venv de AXIOM en el PATH.
5. Si un trabajo falla, AXIOM lo relanza solo con la memoria limpia (vigia.TrabajoComfy + plugin relanzar) y te avisa.

Aquí solo hay funciones y el estado compartido: lo usan el plugin (plugins/comfyui), el Vigia y la app."""
import json
import os
import re
import socket
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from axiom.rapido import plano

COMFY_URL = os.environ.get("COMFYUI_URL", "http://127.0.0.1:8188").rstrip("/")
COMFY_DIR = Path(os.environ.get("COMFYUI_DIR", r"D:\ComfyUI_windows_portable"))
COMFY_SALIDA = COMFY_DIR / "ComfyUI" / "output"

# Órdenes directas (sin cerebro, tu texto va tal cual): «imagen con qwen: …», «edita con flux: …», «video con ltx: …».
_ORDEN = re.compile(
    r"^\W*(?:(?:oye|ey|ok)\W+)?(?:(?:axi|aksi|axiom|axion)\W+)?(?:por\s+favor\W+)?"
    r"(?P<v>imagen|foto|dibuja(?:me)?|(?:crea|genera|haz)(?:me)?\s+una\s+(?:imagen|foto)|edita(?:la|lo|r|me)?|"
    r"modifica(?:la|lo)?|video|(?:crea|genera|haz)(?:me)?\s+un\s+video|anima(?:la|lo|r)?)"
    r"(?:\s+(?:con|en|usando)(?:\s+el(?:\s+(?:modelo|flujo))?)?)?(?P<s>[^:\n]*?)\s*:\s*(?P<p>.+)$", re.I | re.S)
_FLUJOS = re.compile(r"^\W*(?:(?:axi|axiom)\W+)?(?:/?flujos|que\s+flujos\s+(?:tienes|hay)|lista\s+de\s+flujos|"
                     r"(?:muestrame|dame)\s+(?:los\s+)?flujos)(?:\s+de\s+comfy(?:ui)?)?\W*$", re.I)


def orden_comfy(texto: str) -> dict | None:
    """«imagen con qwen: la torre de Pisa» -> {"tipo": "imagen", "flujo": "qwen", "prompt": "la torre de Pisa",
    "editar": False}. «edita» y «anima» trabajan sobre una foto (la que venía con el mensaje o la última que mandaste).
    «flujos» -> {"tipo": "flujos"}. Lo que no es una orden así -> None."""
    base = plano(texto or "")
    if _FLUJOS.match(base):
        return {"tipo": "flujos"}
    m = _ORDEN.match(base)
    if not m:
        return None
    verbo = m.group("v")
    return {"tipo": "video" if verbo.startswith(("video", "anima")) or verbo.endswith("video") else "imagen",
            "flujo": texto[m.start("s"):m.end("s")].strip(), "prompt": texto[m.start("p"):m.end("p")].strip(),
            "editar": verbo.startswith(("edita", "modifica", "anima"))}


_al_usar: list = []  # () -> list[str] de lo que se hizo (lo registra la app)
_al_cerrar: list = []
estado = {"abierto_por_axiom": False, "ultimo_trabajo": 0.0, "guardia": False}


def al_usar(funcion) -> None:
    _al_usar.append(funcion)


def al_cerrar(funcion) -> None:
    _al_cerrar.append(funcion)


def abierto(url: str = COMFY_URL, espera: float = 0.3) -> bool:
    """Si ComfyUI escucha en su puerto. Con un socket: cerrado responde al instante (un HTTP esperaría su timeout)."""
    partes = urllib.parse.urlsplit(url)
    try:
        with socket.create_connection((partes.hostname or "127.0.0.1", partes.port or 8188), timeout=espera):
            return True
    except OSError:
        return False


def antes_de_usar() -> list[str]:
    hechos = []
    for funcion in list(_al_usar):
        try:
            hechos += funcion() or []
        except Exception as e:  # liberar la GPU no puede impedir la imagen
            hechos.append(f"no pude soltar todo de la GPU ({e})")
    estado["ultimo_trabajo"] = time.time()
    return hechos


def cerrado() -> None:
    """ComfyUI ya no está: AXIOM vuelve a lo que usaba antes (modelo local, Gemma)."""
    estado["abierto_por_axiom"] = False
    for funcion in list(_al_cerrar):
        try:
            funcion()
        except Exception:
            pass


def _pedir(url: str, datos: dict | None = None, espera: float = 10) -> dict:
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    req = urllib.request.Request(url, data=cuerpo, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=espera) as r:
        crudo = r.read()
    return json.loads(crudo) if crudo.strip() else {}


def cola_vacia(url: str = COMFY_URL) -> bool:
    try:
        cola = _pedir(f"{url}/queue", espera=5)
    except Exception:
        return False
    return not cola.get("queue_running") and not cola.get("queue_pending")


def liberar(url: str = COMFY_URL) -> bool:
    """Que ComfyUI suelte los modelos de la VRAM y la RAM (/free), solo si no queda nada en la cola: si estás
    trabajando en ComfyUI desde el navegador, tu próximo render no tiene que volver a cargarlos."""
    estado["ultimo_trabajo"] = time.time()
    if not cola_vacia(url):
        return False
    try:
        _pedir(f"{url}/free", {"unload_models": True, "free_memory": True}, espera=15)
        return True
    except Exception:
        return False


def entorno_limpio(entorno: dict | None = None, venv: Path | None = None) -> dict:
    """El entorno para abrir ComfyUI SIN lo de AXIOM. Al cargar Whisper, AXIOM pone en el PATH el cuDNN de su venv
    (9.27); ComfyUI, que trae otro (9.20), mezclaba los dos y su sampler fallaba con «CUDNN_STATUS_SUBLIBRARY_VERSION_
    MISMATCH» cada vez que AXIOM lo abría después de que le hablaras (reproducido 2026-10-29). Fuera también
    VIRTUAL_ENV y las variables PYTHON*, que harían que su Python buscara cosas en el de AXIOM."""
    entorno = dict(os.environ if entorno is None else entorno)
    venv = Path(venv or sys.prefix).resolve()

    def de_axiom(ruta: str) -> bool:
        try:
            return Path(ruta).resolve().is_relative_to(venv)
        except (OSError, ValueError):
            return False

    limpio = {k: v for k, v in entorno.items() if not k.upper().startswith(("PYTHON", "VIRTUAL_ENV"))}
    ruta = next((k for k in entorno if k.upper() == "PATH"), "PATH")
    limpio[ruta] = os.pathsep.join(p for p in entorno.get(ruta, "").split(os.pathsep) if p and not de_axiom(p))
    return limpio


def procesos_comfyui() -> list:
    """El python de ComfyUI (main.py en su carpeta) y la consola que lo abrió."""
    import psutil

    encontrados = []
    for p in psutil.process_iter(["name", "cmdline"]):
        linea = " ".join(p.info["cmdline"] or []).lower()
        if "main.py" in linea and "comfyui" in linea:
            encontrados.append(p)
            try:
                padre = p.parent()
                if padre is not None and padre.name().lower() == "cmd.exe":
                    encontrados.append(padre)  # la ventana de run_nvidia_gpu.bat (si no, queda en «pause»)
            except psutil.Error:
                pass
    return encontrados


def cerrar_comfyui() -> bool:
    import psutil

    procesos = procesos_comfyui()
    for p in procesos:
        try:
            p.terminate()
        except psutil.Error:
            pass
    psutil.wait_procs(procesos, timeout=10)
    return bool(procesos)
