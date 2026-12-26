"""Imágenes con tu ComfyUI local (portado de comfy_bridge de v1, que asumía
checkpoints SD que este PC no tiene).

Flujos que corre generar_imagen (ver flujos_comfyui):
- Los de AXIOM, en flujos/: JSON en formato API ("Export (API)" en ComfyUI) con marcadores que AXIOM rellena:
  "{{prompt}}"  "{{negativo}}"  "{{ancho}}"  "{{alto}}"  "{{seed}}"
- Los tuyos de ComfyUI (menú Workflows = ComfyUI/user/default/workflows), tal como los guardas. Vienen en formato de
  pantalla: los pasa a formato API el convertidor de comfyui-mcp (`npx comfyui-mcp`, get_workflow «strip»: resuelve
  subgrafos, Get/Set, reroutes y nodos desactivados) y queda guardado en data/comfy_api hasta que cambies el flujo.
  El prompt va al nodo de texto que llega al «positive» del sampler; la semilla sale nueva.

Imágenes de entrada (fotos que mandas por Telegram): se suben a ComfyUI (/upload/image, carpeta input/axiom) y van a
los LoadImage del flujo en orden (ref_image_0, ref_image_1…); si hay más ranuras que fotos, se repite la última. Un
flujo que pide imagen nunca corre sin ella: así salió una imagen en blanco (un «detalle_qwen21» sin su foto).

Cada flujo tiene su clase (perfil): crear (texto -> imagen), editar (imagen -> imagen), video (texto -> video),
video_imagen (imagen -> video). Elegir: por nombre, por número de flujos_comfyui o por modelo («qwen», «flux», «ltx»,
«minimax»): comfyui.por_defecto en config/axiom.yaml dice cuál de cada modelo y clase.

Si ComfyUI está cerrado, lo abre (run_nvidia_gpu.bat, por `start`: no se cierra con AXIOM). Antes, AXIOM suelta la
GPU y deja el modelo local (axiom/gpu_comfy.py). Todo corre en segundo plano: lo que sale llega solo por Telegram y
al HUD (axiom/vigia.py, TrabajoComfy), y después ComfyUI suelta la VRAM y la RAM."""
import asyncio
import hashlib
import json
import os
import random
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Annotated

from axiom import config, gpu_comfy, vigia
from axiom.gpu_comfy import COMFY_DIR, COMFY_SALIDA, COMFY_URL
from axiom.herramientas import herramienta
from axiom.rapido import plano

RAIZ = Path(__file__).resolve().parents[2]
BIBLIOTECA = COMFY_DIR / "ComfyUI" / "user" / "default" / "workflows"
FLUJOS = Path(__file__).parent / "flujos"
CACHE = RAIZ / "data" / "comfy_api"
VRAM_MINIMA_MB = 2000
ARRANQUE_S = 240  # lo que puede tardar ComfyUI en abrir (carga sus nodos propios)
_TEXTO = ("text", "prompt", "text_g", "text_l", "clip_l", "t5xxl", "value", "string", "instruction",
          "tags")  # donde va el prompt (tags: el estilo en ACE-Step; la letra se queda como esté en tu flujo)
_ULTIMO: dict = {}  # el último trabajo de generar_imagen, para resultado_imagen sin id
# Cómo se llama cada modelo en los nombres de los flujos (el usuario escribió «qween» en uno).
MODELOS = {"qwen": ("qwen", "qween", "uncensored", "sin censura"), "flux": ("flux", "kontext"),
           "zimage": ("zimage", "z_image", "z-image", "z image"),
           "ltx": ("ltx",), "minimax": ("minimax", "h3"), "ace": ("ace", "acestep", "ace-step", "ace step")}
_SALIDA_VIDEO = {"SaveVideo", "VHS_VideoCombine", "SaveAnimatedWEBP", "SaveWEBM", "SaveAnimatedPNG"}
_PEOR = ("prueba", "test", "copy", "comparativ", "referencia", "lote", "entrenar", "hoja", "caption", "upscal", "pose")
CLASES = {"crear": "Crear imagen desde tu texto", "editar": "Editar una imagen (mándame la foto)",
          "video": "Video desde tu texto", "video_imagen": "Video desde una imagen (mándame la foto)",
          "audio": "Música o audio desde tu texto"}
IDIOMAS_ACE = ("es", "en", "pt", "fr", "it", "de", "ja", "ko", "zh", "unknown")  # los que más se usan (ACE acepta 51)
TONALIDADES = tuple(f"{nota} {modo}" for modo in ("major", "minor")
                    for nota in ("C", "C#", "Db", "D", "D#", "Eb", "E", "F", "F#", "Gb", "G", "G#", "Ab", "A", "A#", "Bb", "B"))


def _pedir(ruta: str, datos: dict | None = None, espera: float = 10) -> dict:
    cuerpo = json.dumps(datos).encode() if datos is not None else None
    req = urllib.request.Request(COMFY_URL + ruta, data=cuerpo, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=espera) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:  # /prompt responde 400 con el detalle de lo que no le gustó del flujo
        detalle = e.read().decode("utf-8", "replace")[:800]
        raise RuntimeError(f"ComfyUI rechazó el pedido ({e.code}): {detalle}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"ComfyUI no responde en {COMFY_URL}; ábrelo primero ({e.reason})") from None


def _vram_libre_mb() -> int | None:
    try:
        salida = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=5, check=True).stdout
        return int(salida.split()[0])
    except Exception:
        return None  # sin nvidia-smi no se bloquea el render


def rellenar(nodo, valores: dict):
    """Reemplaza los valores que son exactamente "{{clave}}" (conserva el tipo: int sigue siendo int)."""
    if isinstance(nodo, dict):
        return {k: rellenar(v, valores) for k, v in nodo.items()}
    if isinstance(nodo, list):
        return [rellenar(v, valores) for v in nodo]
    if isinstance(nodo, str) and nodo.startswith("{{") and nodo.endswith("}}"):
        return valores.get(nodo[2:-2], nodo)
    return nodo


# ---------- los flujos ----------

def biblioteca() -> dict[str, Path]:
    """{nombre: archivo}: primero los de AXIOM; después los tuyos de ComfyUI (con su carpeta si están en una)."""
    flujos = {p.stem: p for p in sorted(FLUJOS.glob("*.json"))}
    if BIBLIOTECA.is_dir():
        for p in sorted(BIBLIOTECA.rglob("*.json")):
            if not p.name.startswith("."):
                flujos.setdefault(p.relative_to(BIBLIOTECA).with_suffix("").as_posix(), p)
    return flujos


def buscar_flujo(nombre: str) -> tuple[str, Path]:
    """Por nombre exacto, sin tildes ni mayúsculas, o por un pedazo que calce con uno solo («cyberpunk»)."""
    flujos = biblioteca()
    buscado = _clave(nombre.strip().removesuffix(".json"))
    for clave, ruta in flujos.items():
        if _clave(clave) == buscado:
            return clave, ruta
    parecidos = [(c, r) for c, r in flujos.items() if buscado and buscado in _clave(c)]
    if len(parecidos) == 1:
        return parecidos[0]
    if parecidos:
        raise ValueError(f"Hay varios flujos que calzan con «{nombre}»: " + ", ".join(c for c, _ in parecidos[:8]))
    raise ValueError(f"No existe el flujo «{nombre}». Mira cuáles hay con flujos_comfyui.")


def es_api(datos) -> bool:
    return isinstance(datos, dict) and bool(datos) and all(isinstance(v, dict) and "class_type" in v for v in datos.values())


_PERFILES: dict[tuple[str, float], dict] = {}


def perfil(ruta: Path) -> dict:
    """{"entradas": fotos que pide, "salida": imagen|video|audio, "clase": crear|editar|video|video_imagen|otro}.
    Del archivo, sin ComfyUI: los LoadImage conectados de los nodos activos (los desactivados no cuentan)."""
    clave = (str(ruta), ruta.stat().st_mtime)
    if clave in _PERFILES:
        return _PERFILES[clave]
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    if es_api(datos):
        tipos = [n["class_type"] for n in datos.values()]
        entradas = sum("LoadImage" in t for t in tipos)
    else:
        nodos = list(datos.get("nodes", []))
        for subgrafo in (datos.get("definitions") or {}).get("subgraphs", []):
            nodos += subgrafo.get("nodes", [])
        vivos = [n for n in nodos if n.get("mode", 0) not in (2, 4)]
        tipos = [n.get("type", "") for n in vivos]
        entradas = sum("LoadImage" in n.get("type", "") and any(s.get("links") for s in n.get("outputs") or [])
                       for n in vivos)
    salida = ("video" if any(t in _SALIDA_VIDEO for t in tipos) else "audio" if any("SaveAudio" in t for t in tipos)
              else "imagen" if any("SaveImage" in t or "PreviewImage" in t for t in tipos) else "otro")
    clase = {"imagen": "editar" if entradas else "crear", "video": "video_imagen" if entradas else "video",
             "audio": "otro" if entradas else "audio"}.get(salida, "otro")
    if any("LoadVideo" in t or "LoadAudio" in t for t in tipos):  # pide un video o audio de entrada: no llega por aquí
        clase = "otro"
    _PERFILES[clave] = {"entradas": entradas, "salida": salida, "clase": clase}
    return _PERFILES[clave]


def catalogo() -> list[tuple[str, Path, dict]]:
    """Todos los flujos con su perfil, en el orden en que los numera flujos_comfyui (por clase, después nombre)."""
    salida = []
    for nombre, ruta in biblioteca().items():
        try:
            salida.append((nombre, ruta, perfil(ruta)))
        except (OSError, ValueError):
            continue
    orden = list(CLASES) + ["otro"]  # en cada grupo, primero los de AXIOM (★): los que se piden por modelo
    return sorted(salida, key=lambda f: (orden.index(f[2]["clase"]), f[1].parent != FLUJOS, plano(f[0])))


def modelo_del_flujo(ruta: Path) -> str:
    """El modelo principal que carga el flujo («qwen-image-2.1-UC-Q4_K_M.gguf»), del archivo: en formato API o de
    pantalla (el primer valor del cargador). «» si no se sabe."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if es_api(datos):
        return " + ".join(vigia.modelos(datos))
    nodos = list(datos.get("nodes", []))
    for subgrafo in (datos.get("definitions") or {}).get("subgraphs", []):
        nodos += subgrafo.get("nodes", [])
    nombres = [n["widgets_values"][0] for n in nodos if n.get("mode", 0) not in (2, 4)
               and any(c in n.get("type", "") for c in ("UNETLoader", "UnetLoaderGGUF", "CheckpointLoader"))
               and isinstance(n.get("widgets_values"), list) and n["widgets_values"] and isinstance(n["widgets_values"][0], str)]
    return " + ".join(dict.fromkeys(nombres))


def _clave(texto: str) -> str:
    """Para comparar nombres sin tildes, mayúsculas, espacios ni guiones: «detalle qwen» calza con «detalle_qwen21»."""
    return re.sub(r"[^a-z0-9]", "", plano(texto))


def _modelo_de(texto: str) -> str | None:
    t = plano(texto)
    return next((m for m, alias in MODELOS.items() if any(a in t for a in alias)), None)


def _puntaje(nombre: str) -> tuple:
    """Entre varios del mismo modelo: primero los «definitivos», al final las pruebas y los especializados."""
    n = plano(nombre)
    return (-any(b in n for b in ("defenitivo", "definitivo", "maxcalidad", "_ok")), sum(p in n for p in _PEOR), len(n))


def elegir_flujo(selector: str = "", tipo: str = "imagen", n_imagenes: int = 0) -> tuple[str, Path, dict]:
    """El flujo para un pedido: por número de flujos_comfyui, por nombre o pedazo de nombre, o por modelo («qwen»).
    tipo imagen|video y si trae fotos deciden la clase (crear / editar / video / video_imagen)."""
    clase = "audio" if tipo == "audio" else {("imagen", False): "crear", ("imagen", True): "editar", ("video", False): "video",
             ("video", True): "video_imagen"}[(tipo if tipo in ("imagen", "video") else "imagen", n_imagenes > 0)]
    todos = catalogo()
    selector = (selector or "").strip()
    if selector.isdigit():
        if not 1 <= int(selector) <= len(todos):
            raise ValueError(f"No hay flujo {selector}: son del 1 al {len(todos)} (mira /flujos).")
        return todos[int(selector) - 1]
    candidatos = [f for f in todos if f[2]["clase"] == clase]
    es_modelo = any(_clave(selector) == _clave(a) for alias in MODELOS.values() for a in alias)
    if selector and not es_modelo:  # un nombre o un pedazo («cyberpunk», «detalle qwen medio»)
        exacto = next((f for f in todos if _clave(f[0]) == _clave(selector.removesuffix(".json"))), None)
        if exacto:
            return exacto
        palabras = [_clave(p) for p in selector.split() if _clave(p)]  # todas tus palabras: «detalle qwen medio»
        por_nombre = [f for f in candidatos if all(p in _clave(f[0]) for p in palabras)]
        if por_nombre:
            return sorted(por_nombre, key=lambda f: _puntaje(f[0]))[0]
    modelo = _modelo_de(selector) if selector else ""
    defectos = (config.cargar(RAIZ).get("comfyui") or {}).get("por_defecto", {}).get(clase, {}) or {}
    preferido = defectos.get(modelo or "")
    if preferido:
        elegido = next((f for f in candidatos if _clave(f[0]) == _clave(preferido)), None)
        if elegido:
            return elegido
    if modelo:
        candidatos = [f for f in candidatos if _modelo_de(f[0]) == modelo]
    elif selector:
        candidatos = []
    if candidatos:
        return sorted(candidatos, key=lambda f: _puntaje(f[0]))[0]
    que = CLASES[clase].split(" (")[0].lower()
    otros = sorted({_modelo_de(f[0]) for f in todos if f[2]["clase"] == clase} - {None})
    if selector:
        raise ValueError(f"No tengo un flujo de «{selector}» para {que}." + (f" Para eso hay: {', '.join(otros)}." if otros else "")
                         + " Mira /flujos.")
    raise ValueError(f"No tengo ningún flujo para {que}. Mira /flujos.")


def _enlace(valor) -> str | None:
    """["12", 0] -> "12": la entrada viene de otro nodo."""
    return str(valor[0]) if isinstance(valor, list) and len(valor) == 2 and isinstance(valor[1], int) else None


def _textos_arriba(grafo: dict, desde: str, rol: str = "positive", profundidad: int = 6) -> list[tuple[str, str]]:
    """(nodo, entrada) de texto escrito que alimentan a `desde`, buscando hacia arriba por sus conexiones: el
    CLIPTextEncode del positive, o el «String (Multiline)» que le llega al CLIPTextEncode. Un nodo que recibe
    positive y negative a la vez (LTXVConditioning) solo se sigue por la rama del rol: si no, el prompt caía también
    en el «Prompt negativo» de LTX (visto)."""
    contrario = "negative" if rol == "positive" else "positive"
    encontrados, vistos, frontera = [], set(), [desde]
    for _ in range(profundidad):
        siguiente = []
        for nid in frontera:
            if nid in vistos or nid not in grafo:
                continue
            vistos.add(nid)
            entradas = grafo[nid].get("inputs", {})
            for nombre, valor in entradas.items():
                if nombre == contrario and rol in entradas:
                    continue
                if nombre in _TEXTO and isinstance(valor, str):
                    encontrados.append((nid, nombre))
                elif _enlace(valor):
                    siguiente.append(_enlace(valor))
        if encontrados:
            return encontrados
        frontera = siguiente
    return encontrados


def ajustar(grafo: dict, prompt: str = "", negativo: str = "", ancho: int = 0, alto: int = 0) -> list[str]:
    """Pone el prompt (y el negativo, ancho y alto si vienen) en un flujo en formato API y le da semilla nueva.
    Devuelve lo que cambió; ValueError si había que poner un prompt y no se encontró dónde."""
    cambios, positivos = [], []
    for rol, texto in (("positive", prompt), ("negative", negativo)):
        if not texto:
            continue
        destinos = []
        for nodo in grafo.values():
            for nombre, valor in nodo.get("inputs", {}).items():
                arranque = _enlace(valor)
                if arranque and (nombre == rol or rol == "positive" and nombre == "conditioning"
                                 and "guider" in nodo.get("class_type", "").lower()):
                    destinos += [d for d in _textos_arriba(grafo, arranque, rol) if d not in destinos]
        if rol == "negative":  # Z-Image y Flux sacan el negativo del mismo texto (ConditioningZeroOut): no se toca
            destinos = [d for d in destinos if d not in positivos]
        if not destinos and rol == "positive":
            codificadores = [(nid, n) for nid, nodo in grafo.items() if "textencode" in nodo.get("class_type", "").lower()
                             for n in _TEXTO if isinstance(nodo.get("inputs", {}).get(n), str)]
            destinos = codificadores if len({nid for nid, _ in codificadores}) == 1 else []
        if not destinos:
            if rol == "positive":
                raise ValueError("no encontré en ese flujo dónde va el prompt (un nodo de texto conectado al sampler)")
            continue
        for nid, nombre in destinos:
            grafo[nid]["inputs"][nombre] = texto
            cambios.append(f"{rol} -> nodo {nid} ({grafo[nid].get('class_type')}.{nombre})")
        if rol == "positive":
            positivos = destinos
    for nid, nodo in grafo.items():
        entradas = nodo.get("inputs", {})
        for nombre in ("seed", "noise_seed"):
            if isinstance(entradas.get(nombre), int):
                entradas[nombre] = random.randint(0, 2**48)
                cambios.append(f"semilla nueva en nodo {nid}")
        for nombre, valor in (("width", ancho), ("height", alto)):
            if valor and nombre in entradas and "latent" in nodo.get("class_type", "").lower():
                origen = _enlace(entradas[nombre])
                if origen is None:
                    entradas[nombre] = int(valor)
                elif isinstance(grafo.get(origen, {}).get("inputs", {}).get("value"), int):  # un PrimitiveInt «Ancho»
                    grafo[origen]["inputs"]["value"] = int(valor)
                cambios.append(f"{nombre} {valor}")
    return cambios


# ---------- ComfyUI abierto y el convertidor ----------

def en_linea() -> bool:
    if not gpu_comfy.abierto():  # el puerto cerrado responde al instante; el HTTP esperaría su timeout
        return False
    try:
        _pedir("/system_stats", espera=3)
        return True
    except RuntimeError:
        return False


_ARRANQUE = threading.Lock()  # dos pedidos a la vez (uno nuevo y un reintento) abren UN solo ComfyUI


def arrancar_comfyui(espera: float = ARRANQUE_S) -> bool:
    """True si hubo que abrirlo. Por `start`: si fuera hijo de AXIOM, salir de AXIOM lo cerraría (es_de_axiom)."""
    with _ARRANQUE:
        return _arrancar(espera)


def _arrancar(espera: float) -> bool:
    if en_linea():
        return False
    bat = COMFY_DIR / "run_nvidia_gpu.bat"
    if not bat.exists():
        raise RuntimeError(f"ComfyUI está cerrado y no encontré {bat} para abrirlo.")
    # El título lleva un espacio a propósito: `start` toma el primer argumento CON COMILLAS como título y Python solo
    # las pone si hay espacios; con «ComfyUI» a secas, start buscaba un programa llamado así y no abría nada (visto).
    subprocess.Popen(["cmd", "/c", "start", "ComfyUI (AXIOM)", "/D", str(COMFY_DIR), str(bat)],
                     creationflags=subprocess.CREATE_NO_WINDOW, env=gpu_comfy.entorno_limpio())
    gpu_comfy.estado["abierto_por_axiom"] = True  # lo abrió AXIOM: lo cierra él cuando quede sin trabajo
    limite = time.time() + espera
    while time.time() < limite:
        time.sleep(3)
        if en_linea():
            return True
    raise RuntimeError(f"abrí ComfyUI pero no respondió en {espera / 60:.0f} min; revisa su ventana.")


def extraer_grafo(texto: str) -> dict:
    """El grafo en formato API dentro de la respuesta del convertidor (trae avisos y un resumen alrededor)."""
    decodificador = json.JSONDecoder()
    candidatos, i = [], texto.find("{")
    while i != -1:
        try:
            objeto, fin = decodificador.raw_decode(texto, i)
        except ValueError:
            i = texto.find("{", i + 1)
            continue
        candidatos.append(objeto)
        i = texto.find("{", fin)
    pendientes = list(candidatos)
    while pendientes:  # el grafo puede venir solo o dentro de {"graph": …} / {"workflow": …}
        objeto = pendientes.pop(0)
        if es_api(objeto):
            return objeto
        if isinstance(objeto, dict):
            pendientes += [v for v in objeto.values() if isinstance(v, dict)]
    raise ValueError("el convertidor no devolvió un flujo en formato API")


async def _convertidor(ruta: Path) -> str:
    """Una llamada a get_workflow «strip» de comfyui-mcp (el mismo servidor MCP que usa Claude Code)."""
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(command="cmd", args=["/c", "npx", "-y", "comfyui-mcp"],
                                   env={**os.environ, "COMFYUI_URL": COMFY_URL})
    argumentos = {"action": "strip", "path": str(ruta)}
    async with stdio_client(params) as (lectura, escritura), ClientSession(lectura, escritura) as sesion:
        await sesion.initialize()
        nombres = {h.name for h in (await sesion.list_tools()).tools}
        if "get_workflow" in nombres:
            r = await sesion.call_tool("get_workflow", argumentos)
        else:  # modo «descubrimiento»: solo expone list_tools / describe_tool / call_tool
            r = await sesion.call_tool("call_tool", {"name": "get_workflow", "args": argumentos})
    texto = "\n".join(getattr(c, "text", "") for c in r.content)
    if getattr(r, "isError", False):
        raise RuntimeError(f"el convertidor falló: {texto[:400]}")
    return texto


def a_api(ruta: Path, convertir=_convertidor) -> dict:
    """El flujo en formato API: tal cual si ya lo está; si no, convertido (y guardado hasta que cambies el archivo)."""
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    if es_api(datos):
        return datos
    guardado = CACHE / f"{hashlib.sha1(str(ruta).lower().encode()).hexdigest()[:12]}-{int(ruta.stat().st_mtime)}.json"
    if guardado.exists():
        return json.loads(guardado.read_text(encoding="utf-8"))
    grafo = extraer_grafo(asyncio.run(convertir(ruta)))
    CACHE.mkdir(parents=True, exist_ok=True)
    guardado.write_text(json.dumps(grafo, ensure_ascii=False), encoding="utf-8")
    return grafo


def subir_imagen(ruta: Path) -> str:
    """Sube una foto a ComfyUI (input/axiom) y devuelve el nombre que va en un LoadImage («axiom/foto.jpg»)."""
    import requests

    with open(ruta, "rb") as datos:
        r = requests.post(f"{COMFY_URL}/upload/image", files={"image": (ruta.name, datos)},
                          data={"subfolder": "axiom", "type": "input", "overwrite": "true"}, timeout=60)
    r.raise_for_status()
    hecho = r.json()
    return f"{hecho['subfolder']}/{hecho['name']}" if hecho.get("subfolder") else hecho["name"]


def _natural(texto: str) -> list:
    return [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", texto)]


def poner_imagenes(grafo: dict, nombres: list[str]) -> int:
    """Las fotos van a los LoadImage en el orden de la entrada que alimentan (ref_image_0, ref_image_1, image1…); si
    hay más ranuras que fotos se repite la última (MiniMax con una sola referencia). Devuelve cuántas ranuras llenó."""
    if not nombres:
        return 0
    consumidores: dict[str, list[str]] = {}
    for nodo in grafo.values():
        for entrada, valor in nodo.get("inputs", {}).items():
            origen = _enlace(valor)
            if origen:
                consumidores.setdefault(origen, []).append(entrada)
    ranuras = [nid for nid, nodo in grafo.items() if "LoadImage" in nodo.get("class_type", "")
               and isinstance(nodo.get("inputs", {}).get("image"), str) and nid in consumidores]
    ranuras.sort(key=lambda nid: (_natural(min(consumidores[nid])), _natural(nid)))
    for i, nid in enumerate(ranuras):
        grafo[nid]["inputs"]["image"] = nombres[min(i, len(nombres) - 1)]
    return len(ranuras)


def preparar(ruta: Path, prompt: str, negativo: str = "", ancho: int = 0, alto: int = 0,
             imagenes: list[str] | None = None, extra: dict | None = None) -> dict:
    """El grafo listo para /prompt. Los flujos de AXIOM usan sus marcadores; los demás, ajustar(). imagenes: los
    nombres ya subidos a ComfyUI. extra: más marcadores (el audio: letra, segundos, idioma, bpm, tonalidad)."""
    texto = ruta.read_text(encoding="utf-8")
    if "{{prompt}}" in texto:
        grafo = rellenar(json.loads(texto), {"prompt": prompt, "negativo": negativo, "ancho": ancho or 1024,
                                             "alto": alto or 1024, "seed": random.randint(0, 2**48), **(extra or {})})
    else:
        grafo = a_api(ruta)
        ajustar(grafo, prompt, negativo, ancho, alto)
    poner_imagenes(grafo, imagenes or [])
    return grafo


def _memoria_libre() -> None:
    """Antes de encolar: si a la GPU le queda poco, ComfyUI suelta modelos, VRAM y RAM (/free) y se vuelve a medir.
    Antes con poca VRAM el pedido simplemente fallaba («¿quedó algo cargado?»). Con ComfyUI trabajando no se mide: la
    VRAM ocupada es la de ComfyUI y el pedido espera su turno en la cola (el 29/10 rechazó un z_image por eso)."""
    if not gpu_comfy.cola_vacia(COMFY_URL):
        return
    libre = _vram_libre_mb()
    if libre is None or libre >= VRAM_MINIMA_MB:
        return
    try:
        _pedir("/free", {"unload_models": True, "free_memory": True}, espera=30)
    except Exception:
        pass
    time.sleep(3)
    libre = _vram_libre_mb()
    if libre is not None and libre < VRAM_MINIMA_MB:
        raise RuntimeError(f"solo hay {libre} MB de VRAM libre aun después de limpiarla (mínimo {VRAM_MINIMA_MB}); "
                           "otro programa la está usando (un juego, otra IA)")


def _encolar(grafo: dict) -> str:
    respuesta = _pedir("/prompt", {"prompt": grafo, "client_id": "axiom"}, espera=30)
    if respuesta.get("node_errors"):
        raise RuntimeError(f"ComfyUI rechazó el flujo: {json.dumps(respuesta['node_errors'], ensure_ascii=False)[:600]}")
    return respuesta["prompt_id"]


def relanzar(grafo: dict, reiniciar: bool = False) -> str:
    """Otra vez el mismo trabajo después de un fallo, con la memoria limpia: AXIOM suelta lo suyo de la GPU; si el
    error es de CUDA/cuDNN o ComfyUI se cayó, se cierra y se abre limpio (solo si no tiene otros trabajos en la cola);
    si no, ComfyUI suelta modelos, VRAM y RAM (/free). Devuelve el prompt_id nuevo (lo llama vigia.TrabajoComfy)."""
    gpu_comfy.antes_de_usar()
    if reiniciar and en_linea() and gpu_comfy.cola_vacia(COMFY_URL):
        gpu_comfy.cerrar_comfyui()
        for _ in range(20):  # que suelte el puerto antes de abrirlo de nuevo
            if not en_linea():
                break
            time.sleep(1)
    if not arrancar_comfyui() and gpu_comfy.cola_vacia(COMFY_URL):  # abierto, sano y sin trabajo: que suelte todo
        try:
            _pedir("/free", {"unload_models": True, "free_memory": True}, espera=30)
        except Exception:
            pass
        time.sleep(3)
    _memoria_libre()
    return _encolar(grafo)


vigia.relanzar_comfy = relanzar  # los trabajos retomados tras reiniciar AXIOM también se relanzan


def _trabajar(nombre: str, ruta: Path, prompt: str, negativo: str, ancho: int, alto: int,
              fotos: list[Path] | None = None, extra: dict | None = None, que: str = "la imagen") -> None:
    """En segundo plano: soltar la GPU de AXIOM, abrir ComfyUI si hace falta, subir las fotos, preparar, encolar y
    dejarlo en manos del Vigia (que lo entrega, o si falla lo relanza con la memoria limpia, y te avisa)."""
    try:
        gpu_comfy.antes_de_usar()  # regla 1: el modelo local, Gemma y Whisper sueltan la GPU; el cerebro pasa a online
        if arrancar_comfyui():
            vigia.reportar(vigia.Novedad("🎨 Abrí ComfyUI para tu pedido; ya está listo.", categoria="aviso_imagen"))
        nombres = [subir_imagen(Path(f)) for f in fotos or []]
        grafo = preparar(ruta, prompt, negativo, ancho, alto, nombres, extra)
        _memoria_libre()
        prompt_id = _encolar(grafo)
        _ULTIMO.update(id=prompt_id, flujo=nombre, prompt=prompt)
        vigia.seguir(vigia.TrabajoComfy(prompt_id, nombre, prompt, COMFY_URL, grafo=grafo, relanzar=relanzar, que=que))
    except Exception as e:
        vigia.reportar(vigia.Novedad(f"❌ No pude generar con «{nombre}»: {e}", categoria="aviso_imagen",
                                     voz=f"No pude generar con {nombre}: {str(e)[:120]}"))


def _fotos(imagenes: str) -> list[Path]:
    rutas = [Path(p.strip().strip('"')).expanduser() for p in re.split(r"[;\n]", imagenes or "") if p.strip()]
    faltan = [str(r) for r in rutas if not r.is_file()]
    if faltan:
        raise ValueError(f"No encontré estas imágenes: {', '.join(faltan)}")
    return rutas


def encargar(prompt: str, flujo: str = "", tipo: str = "imagen", imagenes: str = "", ancho: int = 0, alto: int = 0,
             negativo: str = "", extra: dict | None = None) -> str:
    """Elige el flujo, revisa que traiga las fotos que pide y lo larga en segundo plano. Lo usan las herramientas y
    las órdenes directas («imagen con qwen: …» por Telegram, en axiom/nucleo/conversacion.py)."""
    try:
        fotos = _fotos(imagenes)
        nombre, ruta, datos = elegir_flujo(flujo, tipo, len(fotos))
    except ValueError as e:
        return str(e)
    if datos["salida"] == "audio" and tipo != "audio":
        return f"«{nombre}» hace audio, no {tipo}: pídelo como canción o audio (generar_audio)."
    if datos["entradas"] and not fotos:  # nunca sin su foto: así salió una imagen en blanco (visto)
        crear = "video" if datos["salida"] == "video" else "crear"
        parecidos = [n for n, _r, p in catalogo() if p["clase"] == crear and _modelo_de(n) == _modelo_de(nombre)][:3]
        return (f"«{nombre}» trabaja sobre {datos['entradas']} imagen(es) tuya(s) y no me pasaste ninguna. Mándame "
                "la foto por Telegram con el pedido en el texto (o primero la foto y después «edita con …: …»)."
                + (f" Para crear desde cero sirve: {', '.join(parecidos)}." if parecidos else ""))
    if datos["clase"] == "otro":
        return f"«{nombre}» no genera imágenes, videos ni música desde un texto (sale {datos['salida']}): no lo corro desde aquí."
    que = {"video": "el video", "audio": "el audio"}.get(datos["salida"], "la imagen")
    threading.Thread(target=_trabajar, args=(nombre, ruta, prompt, negativo, ancho, alto, fotos, extra, que), daemon=True,
                     name="comfyui").start()
    abrir = "" if en_linea() else " ComfyUI está cerrado: lo abro primero (1-2 min)."
    tarda = " Los videos tardan varios minutos." if datos["salida"] == "video" else ""
    con = f" con {len(fotos)} foto{'s' if len(fotos) != 1 else ''} de entrada" if fotos else ""
    modelo = modelo_del_flujo(ruta)
    modelo = f" (modelo {modelo})" if modelo else ""
    return (f"Listo, estoy haciendo {que} con «{nombre}»{modelo}{con}.{abrir}{tarda} Apenas salga te lo muestro en el "
            "chat y te lo mando por Telegram.")


# ---------- herramientas ----------

@herramienta(riesgo="seguro")
def flujos_comfyui() -> str:
    """Lista numerada de los flujos de ComfyUI (los de AXIOM y los del usuario), agrupados por lo que hacen: crear
    imagen, editar imagen, video desde texto, video desde imagen. El usuario puede elegir por número o por nombre."""
    todos = catalogo()
    if not todos:
        return "No hay flujos (ni en plugins/comfyui/flujos ni en la biblioteca de ComfyUI)."
    partes, actual = [], None
    for i, (nombre, ruta, datos) in enumerate(todos, 1):
        if datos["clase"] != actual:
            actual = datos["clase"]
            partes.append(f"\n{CLASES.get(actual, 'Otros (no generan imagen ni video)')}:")
        fotos = f" · {datos['entradas']} foto{'s' if datos['entradas'] != 1 else ''}" if datos["entradas"] else ""
        modelo = modelo_del_flujo(ruta)
        partes.append(f"{i}. {'★ ' if ruta.parent == FLUJOS else ''}{nombre}{fotos}" + (f" · {modelo}" if modelo else ""))
    return ("Pídelo así (tu texto va tal cual):\n"
            "• imagen con zimage | qwen | flux: …\n• foto + edita con qwen | flux: …\n"
            "• video con ltx | minimax: …  (con foto: el video sale desde tu foto)\n"
            "• o por número: imagen con 3: …   (★ = los que usan esos nombres; Qwen es siempre el uncensored)\n"
            "Después de cada flujo va el modelo que carga (el archivo de verdad: no inventes otro).\n"
            + "\n".join(partes))


@herramienta(riesgo="vigilar")
def generar_imagen(prompt: Annotated[str, "El texto de la imagen. Si el usuario dio su prompt, va TAL CUAL, sin traducir ni reescribir"],
                   flujo: Annotated[str, "Modelo (qwen, flux, zimage; «uncensored» o «sin censura» = qwen), número de flujos_comfyui o nombre del flujo; vacío = el de por defecto"] = "",
                   imagenes: Annotated[str, "Rutas de las fotos de entrada, separadas por «;» (las que mandó el usuario: salen en [Imagen adjunta …]). Con fotos el flujo es de editar"] = "",
                   ancho: Annotated[int, "0 = lo que traiga el flujo (1024 en los de AXIOM)"] = 0,
                   alto: Annotated[int, "0 = lo que traiga el flujo (1024 en los de AXIOM)"] = 0,
                   negativo: Annotated[str, "Qué evitar (si el flujo lo usa)"] = "") -> str:
    """Crea una imagen NUEVA (o edita las fotos que mandó el usuario) con ComfyUI, con el modelo o flujo que pida. Si
    ComfyUI está cerrado lo abre. Corre en segundo plano: cuando sale, llega sola al Telegram del usuario y al chat;
    no hace falta esperarla ni llamar a resultado_imagen. Un flujo que pide foto no corre sin ella. Para VER una que
    ya salió («muéstramela», «en grande», «en pantalla») no es esta: es mostrar_en_pantalla."""
    return encargar(prompt, flujo, "imagen", imagenes, ancho, alto, negativo)


@herramienta(riesgo="vigilar")
def generar_video(prompt: Annotated[str, "El texto del video. Si el usuario dio su prompt, va TAL CUAL, sin traducir ni reescribir"],
                  flujo: Annotated[str, "Modelo (ltx, minimax), número de flujos_comfyui o nombre del flujo; vacío = el de por defecto"] = "",
                  imagenes: Annotated[str, "Rutas de las fotos de entrada separadas por «;» (video desde imagen o referencias de MiniMax)"] = "") -> str:
    """Crea un video con ComfyUI (LTX, MiniMax H3…) desde un texto o desde las fotos que mandó el usuario. Corre en
    segundo plano (varios minutos) y el video llega solo al Telegram del usuario."""
    return encargar(prompt, flujo, "video", imagenes)


@herramienta(riesgo="vigilar")
def generar_audio(prompt: Annotated[str, "El estilo de la música: género, instrumentos, voz, ánimo (ej. «cumbia chilena alegre, güira, voz masculina»). Si el usuario lo dio, va TAL CUAL"],
                  letra: Annotated[str, "La letra con secciones [Verse], [Chorus]…; vacío = instrumental"] = "",
                  segundos: Annotated[int, "Duración en segundos (5 a 600)"] = 60,
                  idioma: Annotated[str, "Idioma de la letra: es, en, pt, fr, it, de, ja, ko, zh"] = "es",
                  bpm: Annotated[int, "Tempo (60-200): balada ~70, pop ~110, reggaetón ~95, cumbia ~100, electrónica ~125"] = 110,
                  tonalidad: Annotated[str, "Tonalidad en inglés: «A minor», «C major»…"] = "A minor",
                  flujo: Annotated[str, "Modelo («ace»), número de flujos_comfyui o nombre; vacío = ACE-Step 1.5"] = "") -> str:
    """Crea música o audio con ComfyUI (ACE-Step 1.5): una canción con letra o una pista instrumental, desde un texto.
    Corre en segundo plano (~1-2 min para un minuto de audio); el audio llega solo al chat (con play) y a Telegram."""
    if not 5 <= int(segundos) <= 600:
        return "La duración va de 5 a 600 segundos."
    if tonalidad not in TONALIDADES:
        return f"Tonalidad «{tonalidad}» no válida: usa nota y modo en inglés, como «A minor» o «C major»."
    if idioma not in IDIOMAS_ACE:
        return f"Idioma «{idioma}» no válido: usa {', '.join(IDIOMAS_ACE)}."
    extra = {"letra": letra.strip() or "[Instrumental]", "segundos": float(segundos), "idioma": idioma,
             "bpm": max(60, min(int(bpm), 200)), "tonalidad": tonalidad}
    return encargar(prompt, flujo, "audio", extra=extra)


@herramienta(riesgo="seguro")
def resultado_imagen(id: Annotated[str, "El prompt_id de ComfyUI; vacío = la última que pediste"] = "") -> str:
    """Cómo va la última imagen o video (o el prompt_id que digas): generando, falló y AXIOM lo está relanzando solo,
    falló del todo (con el motivo), o la ruta del archivo. Úsala cuando pregunten «¿cómo va la imagen?»."""
    id = id or _ULTIMO.get("id", "")
    if not id:
        return "Todavía no hay nada encolado (si recién lo pediste, ComfyUI puede estar abriéndose)."
    seguido = vigia.TRABAJOS_COMFY.get(id)
    if seguido and seguido["estado"] in ("reintentando", "fallo", "listo"):
        return seguido["detalle"]
    id = (seguido or {}).get("id", id)  # tras un reintento, el trabajo en ComfyUI tiene otro id
    try:
        historia = _pedir(f"/history/{id}").get(id)
    except Exception:
        return "ComfyUI no responde ahora (¿se está abriendo o se cayó?). Si se cayó, AXIOM relanza el trabajo solo."
    if historia and historia.get("status", {}).get("status_str") == "error":
        detalle = next((m[1] for m in historia["status"].get("messages", []) if m and m[0] == "execution_error"), {})
        return (f"Falló en {detalle.get('node_type', '?')}: {str(detalle.get('exception_message', '')).strip()[:300]}"
                + (" AXIOM lo está relanzando solo." if seguido else ""))
    if not historia:
        cola = _pedir("/queue")
        return f"Todavía en proceso ({len(cola.get('queue_running', []))} corriendo, {len(cola.get('queue_pending', []))} en espera)."
    rutas = [str(COMFY_SALIDA / img.get("subfolder", "") / img["filename"])
             for salida in historia.get("outputs", {}).values() for img in salida.get("images", [])
             if img.get("type", "output") == "output"]
    return "Lista: " + ", ".join(rutas) if rutas else "Terminó sin archivos guardados (revisa el flujo en ComfyUI)."