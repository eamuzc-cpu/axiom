"""ComfyUI desde AXIOM: elegir flujo, ponerle el prompt a un flujo cualquiera (formato API), convertir los del usuario
con caché, encolar en segundo plano y que el Vigia entregue la imagen (sin ComfyUI real: todo con datos falsos)."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import vigia
from axiom.avisos import Avisos

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def comfy(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("comfy_prueba2", RAIZ / "plugins" / "comfyui" / "__init__.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    biblioteca = tmp_path / "workflows"
    (biblioteca / "VIDEO").mkdir(parents=True)
    (biblioteca / "Primer cuadro cyberpunk (Qwen 2.1).json").write_text('{"nodes": []}', encoding="utf-8")
    (biblioteca / "VIDEO" / "ltx_t2v.json").write_text('{"nodes": []}', encoding="utf-8")
    monkeypatch.setattr(modulo, "BIBLIOTECA", biblioteca)
    monkeypatch.setattr(modulo, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(vigia, "_EXTERNO", [])
    return modulo


def _zimage():
    """Como Z-Image: el negativo sale del mismo texto (ConditioningZeroOut) y el ancho de un PrimitiveInt."""
    return {"6": {"class_type": "CLIPTextEncode", "inputs": {"text": "viejo", "clip": ["4", 0]}},
            "7": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["6", 0]}},
            "31": {"class_type": "PrimitiveInt", "inputs": {"value": 512}},
            "13": {"class_type": "EmptySD3LatentImage", "inputs": {"width": ["31", 0], "height": 512, "batch_size": 1}},
            "3": {"class_type": "KSampler", "inputs": {"seed": 1, "positive": ["6", 0], "negative": ["7", 0],
                                                        "latent_image": ["13", 0], "model": ["2", 0]}},
            "9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "x"}}}


def test_el_prompt_va_al_texto_del_positive_y_no_toca_el_negativo_derivado(comfy):
    grafo = _zimage()
    cambios = comfy.ajustar(grafo, "a cat in the rain", "blurry", ancho=1088, alto=1360)
    assert grafo["6"]["inputs"]["text"] == "a cat in the rain"  # el negativo sale de ahí: no se pisa con «blurry»
    assert grafo["3"]["inputs"]["seed"] != 1 and grafo["31"]["inputs"]["value"] == 1088
    assert grafo["13"]["inputs"]["height"] == 1360 and any("semilla" in c for c in cambios)


def test_flux_con_guider_y_texto_en_un_nodo_string(comfy):
    grafo = {"10": {"class_type": "PrimitiveStringMultiline", "inputs": {"value": "viejo"}},
             "6": {"class_type": "CLIPTextEncode", "inputs": {"text": ["10", 0], "clip": ["4", 0]}},
             "26": {"class_type": "FluxGuidance", "inputs": {"conditioning": ["6", 0], "guidance": 3.5}},
             "22": {"class_type": "BasicGuider", "inputs": {"conditioning": ["26", 0], "model": ["2", 0]}},
             "25": {"class_type": "RandomNoise", "inputs": {"noise_seed": 5}}}
    comfy.ajustar(grafo, "a lighthouse")
    assert grafo["10"]["inputs"]["value"] == "a lighthouse" and grafo["25"]["inputs"]["noise_seed"] != 5


def test_sin_donde_poner_el_prompt_se_dice(comfy):
    with pytest.raises(ValueError, match="dónde va el prompt"):
        comfy.ajustar({"1": {"class_type": "LoadImage", "inputs": {"image": "a.png"}}}, "algo")


def test_buscar_flujo_por_nombre_o_pedazo(comfy):
    assert comfy.buscar_flujo("z_image_turbo")[0] == "z_image_turbo"  # el de AXIOM
    assert comfy.buscar_flujo("cyberpunk")[0] == "Primer cuadro cyberpunk (Qwen 2.1)"
    assert comfy.buscar_flujo("video/LTX_T2V")[0] == "VIDEO/ltx_t2v"
    with pytest.raises(ValueError, match="No existe"):
        comfy.buscar_flujo("marte")
    assert "cyberpunk" in comfy.flujos_comfyui() and "Crear imagen desde tu texto:" in comfy.flujos_comfyui()


def test_el_grafo_sale_de_la_respuesta_del_convertidor(comfy):
    grafo = _zimage()
    texto = f"Conversion warnings: none\nNode types: KSampler x1\n{json.dumps({'graph': grafo})}\n(12 nodes)"
    assert comfy.extraer_grafo(texto) == grafo
    with pytest.raises(ValueError):
        comfy.extraer_grafo("sin json")


def test_los_flujos_del_usuario_se_convierten_una_vez(comfy):
    llamadas = []

    async def convertir(ruta):
        llamadas.append(ruta)
        return json.dumps(_zimage())
    ruta = comfy.BIBLIOTECA / "Primer cuadro cyberpunk (Qwen 2.1).json"
    assert comfy.a_api(ruta, convertir) == _zimage()
    assert comfy.a_api(ruta, convertir) == _zimage() and len(llamadas) == 1  # la segunda sale de data/comfy_api


def test_generar_encola_en_segundo_plano_y_el_vigia_lo_sigue(comfy, monkeypatch):
    pedidos = []

    def pedir(ruta, datos=None, espera=10):
        pedidos.append((ruta, datos))
        return {"prompt_id": "p-123"} if ruta == "/prompt" else {}
    monkeypatch.setattr(comfy, "_pedir", pedir)
    monkeypatch.setattr(comfy, "_vram_libre_mb", lambda: 9000)
    monkeypatch.setattr(comfy, "arrancar_comfyui", lambda: False)
    nombre, ruta = comfy.buscar_flujo("z_image_turbo")
    comfy._trabajar(nombre, ruta, "a red fox", "", 768, 0)
    grafo = pedidos[-1][1]["prompt"]
    assert grafo["27"]["inputs"]["text"] == "a red fox" and grafo["13"]["inputs"]["width"] == 768
    trabajo = vigia._EXTERNO[-1]
    assert isinstance(trabajo, vigia.TrabajoComfy) and trabajo.prompt_id == "p-123" and comfy._ULTIMO["id"] == "p-123"
    monkeypatch.setattr(comfy, "arrancar_comfyui", lambda: (_ for _ in ()).throw(RuntimeError("no abrió")))
    comfy._trabajar(nombre, ruta, "otra", "", 0, 0)
    assert vigia._EXTERNO[-1].texto == "❌ No pude generar con «z_image_turbo»: no abrió"


# ---------- el Vigia entrega ----------

def test_el_trabajo_avisa_con_la_imagen_y_el_prompt_aunque_el_centinela_este_apagado(tmp_path, monkeypatch):
    monkeypatch.setattr(vigia, "_EXTERNO", [])
    historia = {}

    def pedir(url, espera=3):
        if "/history/" in url:
            return json.dumps(historia).encode()
        assert "filename=fox.png" in url and "type=output" in url
        return b"PNG"
    avisos = []
    v = vigia.Vigia(tmp_path / "vigia.json", lambda: {}, None, None,
                    lambda texto, botones=None, frase="", ventana=None, extra=None: avisos.append((texto, frase, extra)),
                    lambda: None, lambda categoria, **d: f"[{categoria}]", fuentes=lambda: [])
    vigia.seguir(vigia.TrabajoComfy("p-1", "z_image_turbo", "a red fox", "http://comfy", pedir, desde=100))
    assert v.tick(110) == [] and len(v._a_pedido) == 1  # todavía no sale
    assert json.loads((tmp_path / "vigia.json").read_text(encoding="utf-8"))["vigilancias"][0]["tipo"] == "comfy"
    historia["p-1"] = {"status": {"status_str": "success"},
                       "outputs": {"9": {"images": [{"filename": "fox.png", "subfolder": "", "type": "output"}]}}}
    v.tick(130)
    assert avisos == [("🎨 z_image_turbo terminó (30 s) · 1 imagen.\n📁 D:\\ComfyUI_windows_portable\\ComfyUI\\output\\fox.png"
                       "\n📝 a red fox", "[aviso_imagen]", b"PNG")]
    assert v._a_pedido == [] and "p-1" in vigia._SEGUIDOS  # la fuente general de ComfyUI no lo repite


def test_la_imagen_del_aviso_reemplaza_a_la_captura():
    enviados = []

    class Tg:
        activo = True

        def foto(self, datos, pie="", botones=None):
            enviados.append((datos, pie))
            return 1

        def avisar(self, texto, botones=None, silencioso=False):
            enviados.append(("texto", texto))
            return 2
    Avisos(lambda: Tg(), lambda: {}, capturar=lambda v: b"CAPTURA").mandar("🎨 listo", frase="¡Mira!", extra=b"PNG")
    assert enviados == [(b"PNG", "¡Mira!\n\n🎨 listo")]


# ---------- perfiles, elegir por modelo y fotos de entrada ----------

def _ui(*nodos):
    return json.dumps({"nodes": [dict(n) for n in nodos], "links": []})


def test_el_perfil_sale_del_archivo(comfy, tmp_path):
    crear = tmp_path / "crear.json"
    crear.write_text(_ui({"type": "CLIPTextEncode"}, {"type": "SaveImage"},
                         {"type": "LoadImage", "mode": 4, "outputs": [{"links": [1]}]},  # desactivado: no cuenta
                         {"type": "LoadImage", "outputs": [{"links": None}]}), encoding="utf-8")  # suelto: no cuenta
    editar = tmp_path / "editar.json"
    editar.write_text(_ui({"type": "LoadImage", "outputs": [{"links": [3]}]}, {"type": "SaveImage"}), encoding="utf-8")
    video = tmp_path / "video.json"
    video.write_text(_ui({"type": "LoadImage", "outputs": [{"links": [3]}]}, {"type": "LoadImage", "outputs": [{"links": [4]}]},
                         {"type": "SaveVideo"}), encoding="utf-8")
    entrada_video = tmp_path / "upscale.json"
    entrada_video.write_text(_ui({"type": "VHS_LoadVideo"}, {"type": "SaveImage"}), encoding="utf-8")
    assert comfy.perfil(crear) == {"entradas": 0, "salida": "imagen", "clase": "crear"}
    assert comfy.perfil(editar)["clase"] == "editar"
    assert comfy.perfil(video) == {"entradas": 2, "salida": "video", "clase": "video_imagen"}
    assert comfy.perfil(entrada_video)["clase"] == "otro"


def test_un_flujo_que_pide_foto_no_corre_sin_ella(comfy, monkeypatch):
    lanzados = []
    monkeypatch.setattr(comfy.threading, "Thread", lambda **k: SimpleNamespace(start=lambda: lanzados.append(k)))
    detalle = comfy.BIBLIOTECA / "detalle_qwen21_medio.json"
    detalle.write_text(_ui({"type": "LoadImage", "outputs": [{"links": [1]}]}, {"type": "SaveImage"}), encoding="utf-8")
    (comfy.BIBLIOTECA / "generacion qween.json").write_text(_ui({"type": "SaveImage"}), encoding="utf-8")
    respuesta = comfy.encargar("la torre de Pisa", "detalle_qwen21_medio")
    assert "no me pasaste ninguna" in respuesta and "generacion qween" in respuesta and lanzados == []


def test_elegir_por_modelo_numero_o_nombre(comfy, monkeypatch, tmp_path):
    monkeypatch.setattr(comfy, "FLUJOS", tmp_path / "sin_flujos_de_axiom")  # solo la biblioteca de la prueba
    for nombre, nodos in {"generacion qween": [{"type": "SaveImage"}],
                          "flux kontext": [{"type": "LoadImage", "outputs": [{"links": [1]}]}, {"type": "SaveImage"}],
                          "flux detalle prueba": [{"type": "LoadImage", "outputs": [{"links": [1]}]}, {"type": "SaveImage"}],
                          "LTX t2v": [{"type": "SaveVideo"}]}.items():
        (comfy.BIBLIOTECA / f"{nombre}.json").write_text(_ui(*nodos), encoding="utf-8")
    monkeypatch.setattr(comfy.config, "cargar", lambda raiz: {"comfyui": {"por_defecto": {"editar": {"flux": "flux kontext"}}}})
    assert comfy.elegir_flujo("qwen", "imagen", 0)[0] == "generacion qween"  # «qween» también es qwen
    assert comfy.elegir_flujo("flux", "imagen", 1)[0] == "flux kontext"  # el de por defecto
    assert comfy.elegir_flujo("flux detalle", "imagen", 1)[0] == "flux detalle prueba"  # por nombre
    assert comfy.elegir_flujo("ltx", "video", 0)[0] == "LTX t2v"
    numero = [n for n, _r, _p in comfy.catalogo()].index("LTX t2v") + 1
    assert comfy.elegir_flujo(str(numero))[0] == "LTX t2v"
    with pytest.raises(ValueError, match="No tengo un flujo de «qwen» para video.*Para eso hay: ltx"):
        comfy.elegir_flujo("qwen", "video", 0)


def test_las_fotos_van_en_orden_y_se_repite_la_ultima(comfy):
    grafo = {"137": {"class_type": "LoadImage", "inputs": {"image": "vieja1.jpg"}},
             "139": {"class_type": "LoadImage", "inputs": {"image": "vieja2.jpg"}},
             "50": {"class_type": "LoadImage", "inputs": {"image": "suelta.jpg"}},  # no la usa nadie
             "136": {"class_type": "MiniMaxH3ReferenceToVideo",
                     "inputs": {"ref_images.ref_image_1": ["137", 0], "ref_images.ref_image_0": ["139", 0]}}}
    assert comfy.poner_imagenes(grafo, ["axiom/yo.jpg"]) == 2
    assert grafo["139"]["inputs"]["image"] == "axiom/yo.jpg" and grafo["137"]["inputs"]["image"] == "axiom/yo.jpg"
    comfy.poner_imagenes(grafo, ["a.jpg", "b.jpg"])
    assert grafo["139"]["inputs"]["image"] == "a.jpg" and grafo["137"]["inputs"]["image"] == "b.jpg"  # ref_image_0 primero
    assert grafo["50"]["inputs"]["image"] == "suelta.jpg"


def test_ltx_el_prompt_no_cae_en_el_negativo(comfy):
    """LTXVConditioning recibe positive y negative: se sigue solo la rama del rol (antes el prompt caía en los dos)."""
    grafo = {"5": {"class_type": "CLIPTextEncode", "inputs": {"text": "viejo", "clip": ["2", 0]}},
             "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["2", 0]}},
             "7": {"class_type": "LTXVConditioning", "inputs": {"positive": ["5", 0], "negative": ["6", 0], "frame_rate": 24}},
             "14": {"class_type": "CFGGuider", "inputs": {"positive": ["7", 0], "negative": ["7", 1], "cfg": 1}},
             "11": {"class_type": "RandomNoise", "inputs": {"noise_seed": 3}}}
    comfy.ajustar(grafo, "una ola", "borroso")
    assert grafo["5"]["inputs"]["text"] == "una ola" and grafo["6"]["inputs"]["text"] == "borroso"


def test_los_flujos_de_axiom_salen_primero_con_estrella(comfy):
    listado = comfy.flujos_comfyui()
    crear = listado.split("Crear imagen desde tu texto:")[1].split("\n\n")[0].strip().splitlines()
    assert crear[0].split(". ", 1)[1].startswith("★ ") and "Qwen es siempre el uncensored" in listado
