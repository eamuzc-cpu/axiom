"""AXIOM y ComfyUI comparten la GPU (axiom/gpu_comfy.py): soltar el modelo local antes, nunca el local con ComfyUI
abierto, liberar VRAM/RAM después, cerrar lo que abrió AXIOM; y las órdenes directas «imagen con qwen: …»."""
import asyncio
import io
import json
import time
from types import SimpleNamespace

import pytest

from axiom import gpu_comfy, vigia
from axiom.avisos import Avisos
from axiom.gpu_comfy import orden_comfy


@pytest.mark.parametrize("frase, esperado", [
    ("imagen con qwen: la torre de Pisa en estilo 3D", {"tipo": "imagen", "flujo": "qwen", "prompt": "la torre de Pisa en estilo 3D", "editar": False}),
    ("Edita con Flux: ponle un sombrero", {"tipo": "imagen", "flujo": "Flux", "prompt": "ponle un sombrero", "editar": True}),
    ("video con ltx: olas al atardecer", {"tipo": "video", "flujo": "ltx", "prompt": "olas al atardecer", "editar": False}),
    ("anímala con minimax: <Picture 1> saluda", {"tipo": "video", "flujo": "minimax", "prompt": "<Picture 1> saluda", "editar": True}),
    ("imagen: un faro", {"tipo": "imagen", "flujo": "", "prompt": "un faro", "editar": False}),
    ("¿qué flujos tienes?", {"tipo": "flujos"}),
    ("imagen de un gato", None), ("dime: hola", None),
])
def test_ordenes_directas(frase, esperado):
    assert orden_comfy(frase) == esperado


def test_liberar_solo_con_la_cola_vacia(monkeypatch):
    pedidos = []

    def pedir(url, datos=None, espera=10):
        pedidos.append((url, datos))
        return cola if url.endswith("/queue") else {}
    monkeypatch.setattr(gpu_comfy, "_pedir", pedir)
    cola = {"queue_running": [[1, "x"]], "queue_pending": []}
    assert gpu_comfy.liberar("http://c") is False and not any(u.endswith("/free") for u, _ in pedidos)
    cola = {"queue_running": [], "queue_pending": []}
    assert gpu_comfy.liberar("http://c") is True
    assert pedidos[-1] == ("http://c/free", {"unload_models": True, "free_memory": True})


def test_el_guardia_cierra_lo_que_abrio_axiom_y_al_cerrarse_axiom_vuelve(monkeypatch):
    abierto, cerrados, vueltas = [True], [], []
    gpu_comfy.al_cerrar(lambda: vueltas.append(1))
    monkeypatch.setitem(gpu_comfy.estado, "abierto_por_axiom", True)
    monkeypatch.setitem(gpu_comfy.estado, "ultimo_trabajo", 1000.0)
    g = vigia.GuardiaComfy(lambda: 5, abierto=lambda: abierto[0], cola_vacia=lambda: True,
                           cerrar=lambda: cerrados.append(1) or abierto.__setitem__(0, False))
    assert gpu_comfy.estado["guardia"] is True
    g.revisar(1000 + 60)  # 1 min sin trabajo: sigue abierto
    assert cerrados == [] and "5 min" in g.lineas()[0]
    g.revisar(1000 + 301)
    assert cerrados == [1]
    g.revisar(1000 + 320)  # ya cerrado: AXIOM vuelve a lo de antes
    assert g.terminada and vueltas == [1] and gpu_comfy.estado["guardia"] is False


def test_si_lo_abriste_tu_no_lo_cierra(monkeypatch):
    cerrados = []
    g = vigia.GuardiaComfy(lambda: 5, abierto=lambda: True, cola_vacia=lambda: True, cerrar=lambda: cerrados.append(1))
    g.revisar(time.time() + 3600)
    assert cerrados == [] and g.lineas() == []


# ---------- lo que sale: imagen lisa, video ----------

def _png(color=None) -> bytes:
    from PIL import Image

    imagen = Image.new("RGB", (64, 64), color or "white")
    if color is None:
        for x in range(64):
            imagen.putpixel((x, x), (0, 0, 0))
            imagen.putpixel((x, 63 - x), (255, 0, 0))
    salida = io.BytesIO()
    imagen.save(salida, "PNG")
    return salida.getvalue()


def _entrada(*archivos):
    return {"status": {"status_str": "success"},
            "outputs": {"9": {"images": [{"filename": f, "subfolder": "", "type": "output"} for f in archivos]}}}


def test_una_imagen_en_blanco_no_se_manda_como_si_estuviera_bien():
    blanca = vigia.terminado_comfy("http://c", lambda url, espera=3: _png("white"), _entrada("x.png"), "detalle_qwen21", 30)
    assert blanca.imagen is None and "salió lisa" in blanca.texto
    buena = vigia.terminado_comfy("http://c", lambda url, espera=3: _png(), _entrada("x.png"), "z_image_turbo", 30)
    assert buena.imagen and buena.texto.startswith("🎨 z_image_turbo terminó (30 s) · 1 imagen.")


def test_un_video_va_como_video(monkeypatch):
    n = vigia.terminado_comfy("http://c", lambda url, espera=3: b"MP4" if "mp4" in url else _png(),
                              _entrada("ltx_00001_.mp4"), "LTX-2.5 i2v defenitivo", 200, categoria="aviso_imagen")
    assert n.video == b"MP4" and n.imagen is None and "1 video" in n.texto and n.texto.endswith("ltx_00001_.mp4")
    enviados = []
    tg = SimpleNamespace(activo=True, video=lambda d, pie="", botones=None: enviados.append(("video", d, pie)) or 1,
                         foto=lambda *a, **k: enviados.append(("foto",)) or 2, avisar=lambda *a, **k: 3)
    assert Avisos(lambda: tg, lambda: {}, capturar=lambda v: b"CAPTURA").mandar(n.texto, frase="¡Mira!", video=n.video) == [1]
    assert enviados == [("video", b"MP4", f"¡Mira!\n\n{n.texto}")]  # sin captura: va el video


def test_un_video_de_mas_de_50_mb_se_achica(monkeypatch):
    monkeypatch.setattr(vigia, "achicar_video", lambda datos: b"chico")
    grande = b"x" * (vigia.LIMITE_VIDEO + 1)
    n = vigia.terminado_comfy("http://c", lambda url, espera=3: grande, _entrada("v.mp4"), "MiniMax", 300)
    assert n.video == b"chico"


# ---------- reglas de cerebro (núcleo) ----------

class _Nucleo:
    """Lo mínimo del núcleo para las reglas: cerebros, STT y bus falsos."""

    def __init__(self):
        from axiom.nucleo.cerebros import CerebrosMixin

        class N(CerebrosMixin):
            pass
        self.n = n = N()
        n.cfg = {"cerebros": {"local": {"tipo": "openai", "arranque": ["llama.exe"]},
                              "gemini": {"tipo": "openai", "clave_env": "GEMINI_API_KEY"}, "claude": {"tipo": "claude"}},
                 "respaldo": ["gemini", "local"]}
        n.activo, n.bucle, n.stt, n._antes_de_comfy = "local", None, None, {}
        n.eventos = []
        n.bus = SimpleNamespace(emitir=lambda tipo, **d: n.eventos.append((tipo, d)))
        n.disponibles = lambda: {"local": True, "gemini": True, "claude": True}
        n.detenido = []
        n._cerebros = {"local": SimpleNamespace(detener_servidor=lambda: n.detenido.append(1))}
        n.stt = SimpleNamespace(motor="gemma-audio", soltar_gemma=lambda: n.eventos.append(("gemma", {})),
                                soltar_whisper=lambda: n.eventos.append(("whisper", {})))


def test_antes_de_usar_comfyui_suelta_la_gpu_y_pasa_a_gemini(monkeypatch):
    monkeypatch.setattr(vigia, "_EXTERNO", [])
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    n = _Nucleo().n
    hechos = asyncio.run(n._soltar_para_comfy())
    assert n.activo == "gemini" and n.detenido == [1] and n.stt.motor == "gemini"
    assert ("gemma", {}) in n.eventos and ("whisper", {}) in n.eventos and len(hechos) == 3
    assert n._antes_de_comfy == {"cerebro": "local", "stt": "gemma-audio"}
    assert any(isinstance(f, vigia.GuardiaComfy) for f in vigia._EXTERNO)  # alguien mira cuándo se cierra
    asyncio.run(n._volver_de_comfy())
    assert n.stt.motor == "gemma-audio" and n.activo == "local" and n._antes_de_comfy == {}


def test_con_comfyui_abierto_el_local_no_se_activa(monkeypatch):
    monkeypatch.setattr(vigia, "_EXTERNO", [])
    monkeypatch.setattr(gpu_comfy, "abierto", lambda *a, **k: True)
    n = _Nucleo().n
    n.activo = "gemini"
    assert n.activar("local") is False and n.activo == "gemini"
    assert n._antes_de_comfy["cerebro"] == "local"  # lo querías: vuelve cuando se cierre ComfyUI
    assert ("cerebro", {"nombre": "gemini"}) in n.eventos  # la bandeja vuelve a marcar Gemini
    monkeypatch.setattr(gpu_comfy, "abierto", lambda *a, **k: False)
    n._precalentar = lambda nombre: None
    assert n.activar("local") is True


def test_la_orden_directa_usa_las_fotos_del_mensaje(tmp_path):
    from axiom.nucleo.conversacion import ConversacionMixin

    foto = tmp_path / "yo.jpg"
    foto.write_bytes(b"jpg")

    class N(ConversacionMixin):
        pass
    n = N()
    llamadas = []

    async def ejecutar(nombre, args, origen=None, via=""):
        llamadas.append((nombre, args))
        return "ok"
    n.registro = SimpleNamespace(ejecutar=ejecutar, origen="local")
    n.adjuntos = SimpleNamespace(pendientes=[SimpleNamespace(ruta=foto, es_imagen=True)], recibidos=[])
    asyncio.run(n._orden_comfy(orden_comfy("edita con flux: ponle un sombrero"), "telegram"))
    assert llamadas == [("generar_imagen", {"prompt": "ponle un sombrero", "flujo": "flux", "imagenes": str(foto)})]
    assert n.adjuntos.pendientes == []  # ya se usaron: no van pegadas al próximo pedido
    n.adjuntos.recibidos = [foto]  # «edita» sin foto en el mensaje: la última que mandaste
    asyncio.run(n._orden_comfy(orden_comfy("edita: más luz"), "telegram"))
    assert llamadas[-1][1]["imagenes"] == str(foto)
    asyncio.run(n._orden_comfy(orden_comfy("imagen: un faro"), "telegram"))  # «imagen» crea: no usa fotos viejas
    assert llamadas[-1][1]["imagenes"] == ""
    json.dumps(llamadas)
