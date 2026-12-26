import asyncio
import importlib.util
import json
from pathlib import Path

from axiom.centinela import Centinela
from axiom.herramientas import Registro

RAIZ = Path(__file__).resolve().parents[1]


def _registro():
    r = Registro(Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml"))
    return r, r.cargar_carpeta(RAIZ / "plugins")


def test_todos_los_plugins_cargan_sin_errores():
    errores = []
    r = Registro(Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml"))
    r.bus = type("B", (), {"emitir": lambda self, tipo, **d: errores.append(d)})()
    cargados = r.cargar_carpeta(RAIZ / "plugins")
    assert errores == []
    assert set(cargados) == {"agent_desktop", "archivos", "audio", "calendario", "comfyui", "correo", "escritorio", "github",
                             "gmail", "ocr", "office", "pantalla", "sistema", "telegram_salida", "web", "calculo"}
    for h in r.herramientas.values():  # cada herramienta tiene descripción para el modelo
        assert h.descripcion and h.descripcion != h.nombre


def test_flujo_comfyui_se_rellena_conservando_tipos():
    spec = importlib.util.spec_from_file_location("comfy_prueba", RAIZ / "plugins" / "comfyui" / "__init__.py")
    comfy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(comfy)
    flujo = json.loads((comfy.FLUJOS / "z_image_turbo.json").read_text(encoding="utf-8"))
    grafo = comfy.rellenar(flujo, {"prompt": "un gato", "ancho": 768, "alto": 512, "seed": 7, "negativo": ""})
    assert grafo["27"]["inputs"]["text"] == "un gato"
    assert grafo["13"]["inputs"]["width"] == 768 and grafo["13"]["inputs"]["height"] == 512
    assert grafo["3"]["inputs"]["seed"] == 7
    assert "{{" not in json.dumps(grafo)


def _plugin(nombre: str):
    spec = importlib.util.spec_from_file_location(f"prueba_{nombre}", RAIZ / "plugins" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_web_decodifica_enlaces_de_bing_y_limpia_html():
    web = _plugin("web")
    href = "https://www.bing.com/ck/a?!&amp;&amp;p=abc&amp;u=a1aHR0cHM6Ly9sbGFtYS5hcHAv&amp;ntb=1"
    assert web.destino_bing(href) == "https://llama.app/"
    assert web.destino_bing("https://directo.cl/x") == "https://directo.cl/x"
    pagina = "<html><head><title>T</title><script>robar()</script></head><body><h1>Hola</h1><p>Mundo &amp; más</p></body></html>"
    assert web.texto_de_html(pagina) == "Hola\nMundo & más"  # sin <script> ni <title>


def test_sistema_musica_navegadores_y_sitios():
    sistema = _plugin("sistema")
    html = '..."adSlotRenderer":{"videoId":"ANUNCIO0000"}..."videoRenderer":{"videoId":"dQw4w9WgXcQ","thumbnail"...'
    assert sistema.primer_video(html) == "dQw4w9WgXcQ"  # el primer video, no el anuncio
    assert sistema.primer_video("<html>nada</html>") is None
    assert sistema.es_navegador("Netflix - Google Chrome") and sistema.es_navegador("Inicio - Microsoft Edge")
    assert not sistema.es_navegador("axiom.py - Visual Studio Code")  # Ctrl+W ahí cerraría un archivo
    assert sistema._DOMINIO.fullmatch("music.youtube.com") and sistema._DOMINIO.fullmatch("www.netflix.com/browse")
    assert not sistema._DOMINIO.fullmatch("calc.exe") and not sistema._DOMINIO.fullmatch("youtube music")


def test_abrir_encuentra_programas_del_menu_inicio():
    sistema = _plugin("sistema")
    apps = [{"Name": "Steam Support Center", "AppID": "a"}, {"Name": "Steam", "AppID": "b"},
            {"Name": "Antigravity", "AppID": "c"}, {"Name": "Configuración", "AppID": "d"}, {"Name": "Discord", "AppID": "e"}]
    assert sistema.elegir_app(apps, "steam")["AppID"] == "b"  # el nombre exacto, no el más largo
    assert sistema.elegir_app(apps, "la app antigravity")["AppID"] == "c"
    assert sistema.elegir_app(apps, "configuracion")["AppID"] == "d"  # sin tilde también
    assert sistema.elegir_app(apps, "disc")["AppID"] == "e"
    assert sistema.elegir_app(apps, "photoshop") is None


def test_crear_word_confirma_solo_si_reemplaza(tmp_path):
    r, _ = _registro()
    riesgo = r.herramientas["crear_word"].riesgo
    nuevo, existente = tmp_path / "nuevo.docx", tmp_path / "viejo.docx"
    existente.write_bytes(b"x")
    assert riesgo({"ruta": str(nuevo)}, r.centinela) == "vigilar"
    assert riesgo({"ruta": str(existente)}, r.centinela) == "preguntar"


def test_enviar_correo_sin_confirmacion_no_sale():
    r, _ = _registro()
    salida = asyncio.run(r.ejecutar("enviar_correo", {"para": "a@b.cl", "asunto": "x", "cuerpo": "y"}))
    assert "Acción no ejecutada" in salida
