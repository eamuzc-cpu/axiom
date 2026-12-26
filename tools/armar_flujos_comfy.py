"""Arma los flujos de AXIOM para Telegram (plugins/comfyui/flujos/*.json, formato API) a partir de los del usuario en
ComfyUI. Pedido del usuario (2026-10-28): Z-Image con prompt; Qwen UNCENSORED con prompt y con foto + prompt; Flux
con prompt y con foto + prompt; LTX con prompt y con foto + prompt; MiniMax con prompt y con foto + prompt.

Correr de nuevo si cambias los flujos de origen (con ComfyUI abierto: el convertidor le pregunta sus nodos):
  .venv\\Scripts\\python.exe tools\\armar_flujos_comfy.py"""
import copy
import importlib.util
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
_spec = importlib.util.spec_from_file_location("comfy_armar", RAIZ / "plugins" / "comfyui" / "__init__.py")
comfy = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(comfy)

QWEN_UC = "qwen-image-2.1-UC-Q4_K_M.gguf"  # «el modelo de qwen siempre es el uncensored»
PREFIJO_QWEN = ("Edit the photo <image1>. Keep the same subject, identity, composition, lighting, style and everything "
                "that is not mentioned exactly as it is. Change ONLY the following: ")
NEGATIVO = "deformed, distorted, bad anatomy, extra limbs, extra fingers, blurry, low quality, text, watermark"


def _fuente(nombre: str) -> dict:
    return copy.deepcopy(comfy.a_api(comfy.buscar_flujo(nombre)[1]))


def _quitar(grafo: dict, *nodos: str) -> dict:
    for nid in nodos:
        grafo.pop(nid, None)
    return grafo


def _reparar_modelos(grafo: dict) -> list[str]:
    """Cada archivo de modelo, con el nombre que ComfyUI realmente tiene: el Kontext del usuario está en disco como
    «flux1-kontext-dev-Q4_K_S .gguf» (con un espacio) y su flujo lo pedía sin él -> 400 «Value not in list» (visto)."""
    reparados = []
    for nodo in grafo.values():
        try:
            definicion = comfy._pedir(f"/object_info/{nodo['class_type']}")[nodo["class_type"]]["input"]
        except Exception:
            continue
        opciones = {k: v[0] for parte in ("required", "optional") for k, v in definicion.get(parte, {}).items()
                    if isinstance(v, list) and v and isinstance(v[0], list)}
        for entrada, lista in opciones.items():
            valor = nodo["inputs"].get(entrada)
            if isinstance(valor, str) and valor not in lista:
                real = next((o for o in lista if isinstance(o, str) and comfy._clave(o) == comfy._clave(valor)), None)
                if real:
                    nodo["inputs"][entrada] = real
                    reparados.append(f"{valor!r} -> {real!r}")
    return reparados


def _guardar_como(grafo: dict, nombre: str) -> dict:
    """Las salidas van a output/axiom/<nombre> para encontrarlas juntas."""
    for nodo in grafo.values():
        if nodo["class_type"].startswith(("SaveImage", "SaveVideo")) and "filename_prefix" in nodo["inputs"]:
            nodo["inputs"]["filename_prefix"] = f"axiom/{nombre}"
    return grafo


def _tipo(grafo: dict, clase: str) -> dict:
    return next(n for n in grafo.values() if n["class_type"] == clase)


def qwen_imagen() -> dict:
    g = _fuente("generacion_de_imagen_Local_ qween_uncensored")  # su estructura, pero con el modelo UC
    _tipo(g, "UnetLoaderGGUF")["inputs"]["unet_name"] = QWEN_UC
    latente = next(n for n in g.values() if "width" in n["inputs"] and "Latent" in n["class_type"])
    latente["inputs"].update(width=1024, height=1024)
    return g


def qwen_editar() -> dict:
    g = _quitar(_fuente("workflow_qwen_uc_cambiar_ropa_escenario"), "13")  # sin el comparador antes/después
    _tipo(g, "StringConcatenate")["inputs"]["string_a"] = PREFIJO_QWEN
    _tipo(g, "PrimitiveStringMultiline")["inputs"]["value"] = ""
    _tipo(g, "TextEncodeQwenImage21")["inputs"]["negative_prompt"] = NEGATIVO
    assert _tipo(g, "UnetLoaderGGUF")["inputs"]["unet_name"] == QWEN_UC
    return g


def flux_imagen() -> dict:
    g = _fuente("generacion local con flux")
    _tipo(g, "VAELoader")["inputs"]["vae_name"] = "ae.safetensors"  # traía el VAE de Qwen: Flux usa el suyo
    _tipo(g, "EmptyLatentImage")["inputs"].update(width=1024, height=1024)
    return g


def flux_editar() -> dict:
    """Kontext de edición: tu texto va directo al CLIPTextEncode (el de origen lo armaba ERCameraAngle: solo ángulos)."""
    g = _quitar(_fuente("workflow_camara_flux_kontext"), "3", "14", "16")
    _tipo(g, "CLIPTextEncode")["inputs"]["text"] = ""
    return g


def minimax_video() -> dict:
    """MiniMax H3 sin fotos de referencia (las referencias son opcionales en MiniMaxH3ReferenceToVideo)."""
    g = _fuente("MiniMax_H3_R2V_NVFP4_16GB")
    for nid in [k for k, n in g.items() if n["class_type"] == "LoadImage"]:
        g.pop(nid)
    nodo = _tipo(g, "MiniMaxH3ReferenceToVideo")["inputs"]
    for entrada in [e for e in nodo if e.startswith("ref_images.")]:
        nodo.pop(entrada)
    return g


FLUJOS = {
    "qwen_imagen": qwen_imagen,
    "qwen_editar": qwen_editar,
    "flux_imagen": flux_imagen,
    "flux_editar": flux_editar,
    "ltx_video": lambda: _fuente("LTX-2.5 t2v distilled prueba 01"),
    "ltx_video_imagen": lambda: _fuente("LTX-2.5 i2v defenitivo"),
    "minimax_video": minimax_video,
    "minimax_video_imagen": lambda: _fuente("MiniMax_H3_R2V_NVFP4_16GB"),
}


if __name__ == "__main__":
    for nombre, armar in FLUJOS.items():
        grafo = _guardar_como(armar(), nombre)
        reparados = _reparar_modelos(grafo)
        comfy.ajustar(copy.deepcopy(grafo), "prueba")  # que se sepa dónde va el prompt (si no, ValueError aquí)
        (comfy.FLUJOS / f"{nombre}.json").write_text(json.dumps(grafo, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{nombre}: {len(grafo)} nodos, {comfy.perfil(comfy.FLUJOS / f'{nombre}.json')}"
              + (f" · modelos corregidos: {', '.join(reparados)}" if reparados else ""))
