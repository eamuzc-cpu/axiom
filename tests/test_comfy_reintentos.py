"""ComfyUI que falla (2026-10-29): AXIOM lo abre con el entorno limpio (sin el cuDNN de su venv en el PATH), se entera
de cada fallo (error en un nodo, ComfyUI que se cae o pierde el trabajo), lo relanza solo con la memoria limpia y te
lo dice (voz, chat y Telegram), hasta 3 intentos. Sin ComfyUI real: todo con respuestas falsas."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import gpu_comfy, vigia


def test_comfyui_se_abre_sin_el_cudnn_de_axiom(tmp_path):
    venv = tmp_path / ".venv"
    (venv / "nvidia" / "cudnn" / "bin").mkdir(parents=True)
    entorno = {"Path": os.pathsep.join([str(venv / "nvidia" / "cudnn" / "bin"), r"C:\Windows\system32",
                                        str(venv / "Scripts")]),
               "VIRTUAL_ENV": str(venv), "PYTHONPATH": "x", "PYTHONHOME": "y", "USERPROFILE": r"C:\Users\usuario"}
    limpio = gpu_comfy.entorno_limpio(entorno, venv)
    assert limpio["Path"] == r"C:\Windows\system32"  # el cuDNN 9.27 de AXIOM ya no le llega a ComfyUI (9.20)
    assert "VIRTUAL_ENV" not in limpio and "PYTHONPATH" not in limpio and "PYTHONHOME" not in limpio
    assert limpio["USERPROFILE"] == r"C:\Users\usuario"


class _Comfy:
    """Un ComfyUI de mentira: historia y cola por prompt_id, y si responde o no."""

    def __init__(self):
        self.historia, self.cola, self.vivo = {}, set(), True

    def pedir(self, url, espera=3):
        if not self.vivo:
            raise ConnectionRefusedError("no responde")
        if "/history/" in url:
            pid = url.rsplit("/", 1)[1]
            return json.dumps({pid: self.historia[pid]} if pid in self.historia else {}).encode()
        if url.endswith("/queue"):
            return json.dumps({"queue_running": [[0, p] for p in self.cola], "queue_pending": []}).encode()
        return b"PNG"


def _error(mensaje, nodo="KSampler"):
    return {"status": {"status_str": "error", "messages": [["execution_error", {"node_type": nodo,
                                                                                "exception_message": mensaje}]]},
            "outputs": {}}


_BIEN = {"status": {"status_str": "success"},
         "outputs": {"9": {"images": [{"filename": "santiago.png", "subfolder": "", "type": "output"}]}}}


def _trabajo(comfy, relanzados, **kw):
    def relanzar(grafo, reiniciar):
        relanzados.append(reiniciar)
        nuevo = f"p-{len(relanzados) + 1}"
        comfy.cola.add(nuevo)
        return nuevo
    return vigia.TrabajoComfy("p-1", "qwen_imagen", "Santiago con la cordillera", "http://comfy", comfy.pedir,
                              desde=100, liberar=None, grafo={"3": {}}, relanzar=relanzar,
                              abierto=lambda url: comfy.vivo, **kw)


def _esperar(t):
    if t._hilo is not None:
        t._hilo.join(5)


def test_un_error_de_cudnn_se_relanza_solo_reabriendo_comfyui_y_avisa(monkeypatch):
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    comfy, relanzados = _Comfy(), []
    comfy.historia["p-1"] = _error("cuDNN Frontend error: ... CUDNN_STATUS_SUBLIBRARY_VERSION_MISMATCH")
    t = _trabajo(comfy, relanzados)
    aviso = t.revisar(200)
    assert len(aviso) == 1 and aviso[0].texto.startswith("⚠️ ComfyUI · qwen_imagen falló en KSampler: cuDNN")
    assert "cierro ComfyUI, lo abro limpio" in aviso[0].texto and "intento 2 de 3" in aviso[0].texto
    assert aviso[0].voz.startswith("La imagen con qwen_imagen falló") and not t.terminada
    _esperar(t)
    assert relanzados == [True] and t.prompt_id == "p-2"  # error de cuDNN: reabrir ComfyUI limpio
    assert vigia.TRABAJOS_COMFY["p-1"]["estado"] == "generando" and vigia.TRABAJOS_COMFY["p-1"]["id"] == "p-2"
    assert t.revisar(210) == [] and "intento 2" in t.lineas()[0]  # sigue generando
    comfy.historia["p-2"] = _BIEN
    listo = t.revisar(260)
    assert t.terminada and "terminó al intento 2" in listo[0].texto and listo[0].imagen == b"PNG"
    assert listo[0].voz == "Listo, terminó la imagen con qwen_imagen (al intento 2)."
    assert vigia.TRABAJOS_COMFY["p-1"]["estado"] == "listo" and "p-2" in vigia._SEGUIDOS


def test_si_comfyui_se_cae_con_el_trabajo_lo_reabre_y_relanza(monkeypatch):
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    comfy, relanzados = _Comfy(), []
    t = _trabajo(comfy, relanzados)
    comfy.vivo = False
    assert t.revisar(200) == [] and t.revisar(230) == []  # un rato sin responder puede ser que esté ocupado
    aviso = t.revisar(200 + vigia.CAIDO_S)
    assert "se cayó" in aviso[0].texto
    comfy.vivo = True
    _esperar(t)
    assert relanzados == [True]


def test_un_trabajo_perdido_se_relanza_liberando_la_memoria(monkeypatch):
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    comfy, relanzados = _Comfy(), []
    t = _trabajo(comfy, relanzados)
    comfy.cola.add("p-1")
    assert t.revisar(200) == []  # está en la cola: todo bien
    comfy.cola.clear()  # ComfyUI se reinició: ni en la cola ni en el historial
    assert t.revisar(230) == []  # una mirada no basta
    aviso = t.revisar(260)
    assert "se perdió" in aviso[0].texto and "libero la RAM y la VRAM" in aviso[0].texto
    _esperar(t)
    assert relanzados == [False]


def test_un_error_que_relanzar_no_arregla_se_avisa_sin_reintentar(monkeypatch):
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    comfy, relanzados = _Comfy(), []
    comfy.historia["p-1"] = _error("Value not in list: unet_name: 'qwen_uc.gguf' not in []", "UnetLoaderGGUF")
    t = _trabajo(comfy, relanzados)
    aviso = t.revisar(200)
    assert relanzados == [] and t.terminada and aviso[0].texto.startswith("❌ qwen_imagen falló")
    assert "no se arregla relanzándola" in aviso[0].voz and vigia.TRABAJOS_COMFY["p-1"]["estado"] == "fallo"


def test_tras_tres_intentos_no_insiste_mas(monkeypatch):
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    comfy, relanzados = _Comfy(), []
    t = _trabajo(comfy, relanzados)
    for intento, pid in enumerate(("p-1", "p-2", "p-3")):
        comfy.historia[pid] = _error("CUDA error: out of memory")
        aviso = t.revisar(200 + intento * 10)
        _esperar(t)
    assert relanzados == [True, True] and t.terminada
    assert aviso[0].texto.startswith("❌ ComfyUI · qwen_imagen falló en KSampler: CUDA error: out of memory "
                                     "(lo intenté 3 veces). No lo intento más.")
    assert "otra vez" in aviso[0].voz and "¿Lo lanzo de nuevo" in vigia.TRABAJOS_COMFY["p-1"]["detalle"]


def test_sin_como_relanzar_solo_avisa(monkeypatch):
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    comfy = _Comfy()
    comfy.historia["p-9"] = _error("cuDNN error")
    t = vigia.TrabajoComfy("p-9", "flux_imagen", "", "http://comfy", comfy.pedir, desde=100, liberar=None)
    assert t.revisar(200)[0].texto.startswith("❌ ComfyUI · flux_imagen falló en KSampler: cuDNN error")


def test_relanzar_reabre_comfyui_limpio_o_libera_la_memoria(monkeypatch):
    import importlib.util

    raiz = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("prueba_comfyui", raiz / "plugins" / "comfyui" / "__init__.py",
                                                  submodule_search_locations=[str(raiz / "plugins" / "comfyui")])
    comfy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(comfy)
    hechos, estado = [], {"vivo": True}
    monkeypatch.setattr(gpu_comfy, "antes_de_usar", lambda: hechos.append("axiom suelta la GPU") or [])
    monkeypatch.setattr(gpu_comfy, "cola_vacia", lambda url: True)
    monkeypatch.setattr(gpu_comfy, "cerrar_comfyui", lambda: hechos.append("cierra") or estado.update(vivo=False))
    monkeypatch.setattr(comfy, "en_linea", lambda: estado["vivo"])
    def arrancar():
        if estado["vivo"]:
            return False
        hechos.append("abre limpio")
        estado["vivo"] = True
        return True
    monkeypatch.setattr(comfy, "arrancar_comfyui", arrancar)
    monkeypatch.setattr(comfy, "_vram_libre_mb", lambda: 9000)
    monkeypatch.setattr(comfy.time, "sleep", lambda s: None)

    def pedir(ruta, datos=None, espera=10):
        hechos.append(ruta)
        return {"prompt_id": "p-nuevo"} if ruta == "/prompt" else {}
    monkeypatch.setattr(comfy, "_pedir", pedir)
    assert comfy.relanzar({"3": {}}, reiniciar=True) == "p-nuevo"
    assert hechos == ["axiom suelta la GPU", "cierra", "abre limpio", "/prompt"]
    hechos.clear()
    assert comfy.relanzar({"3": {}}, reiniciar=False) == "p-nuevo"
    assert hechos == ["axiom suelta la GPU", "/free", "/prompt"]  # sin reabrir: que suelte modelos, VRAM y RAM


def test_el_aviso_se_dice_queda_en_el_chat_y_lo_sabe_el_cerebro(monkeypatch):
    from axiom.app import Axiom
    from axiom.nucleo.conversacion import ConversacionMixin

    encolados = []
    yo = SimpleNamespace(_novedades=[], bucle=object())
    monkeypatch.setattr("axiom.bienestar.segundos_inactivo", lambda: 5)  # estás frente al PC
    monkeypatch.setattr("asyncio.run_coroutine_threadsafe", lambda corrutina, bucle: encolados.append(corrutina.close()))
    yo.encolar = lambda texto, origen: _Corrutina(texto, origen, encolados)
    Axiom._aviso_comfy(yo, {"tipo": "centinela", "evento": "novedad", "texto": "⚠️ ComfyUI · qwen falló…\n📝 prompt",
                            "voz": "La imagen con qwen falló. Libero la RAM y la VRAM y lo lanzo de nuevo, intento 2."})
    assert encolados == [("La imagen con qwen falló. Libero la RAM y la VRAM y lo lanzo de nuevo, intento 2.", "aviso"),
                         None]
    assert yo._novedades == ["⚠️ ComfyUI · qwen falló…"]
    contexto = SimpleNamespace(_novedades=yo._novedades, _sesion=[], _visto={},
                               habilidades=SimpleNamespace(coincidencia=lambda t: None),
                               _contexto_personalidad=lambda: "")
    texto = ConversacionMixin._con_contexto(contexto, "gemini", "¿cómo va la imagen?")
    assert "qwen falló" in texto and "los reintentos los hace AXIOM solo" in texto and contexto._novedades == []


class _Corrutina:
    def __init__(self, texto, origen, destino):
        self.datos, self.destino = (texto, origen), destino

    def close(self):
        self.destino.append(self.datos)


@pytest.fixture(autouse=True)
def _sin_externos(monkeypatch):
    monkeypatch.setattr(vigia, "_EXTERNO", [])
