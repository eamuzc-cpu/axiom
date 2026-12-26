"""Sesión del 29/10 (20:04-20:35): «cierra la imagen / el audio» cerró una sesión de Claude Code y la consola de
ComfyUI (cerrar("AXIOM") tomaba la primera ventana que calzaba); el visor de AXIOM no se podía cerrar por voz; y
«pon la pestaña de Entre Broma y Broma y ponle play» abrió el mismo video en otra pestaña."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def sistema(monkeypatch):
    import win32gui

    spec = importlib.util.spec_from_file_location("prueba_sistema_2004", RAIZ / "plugins" / "sistema.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    titulos = {1: "✳ Envío de imágenes por Telegram con Axiom", 2: "ComfyUI (AXIOM) - run_nvidia_gpu.bat", 3: "AXIOM"}
    cerradas = []
    monkeypatch.setattr(win32gui, "EnumWindows", lambda cb, extra: [cb(h, extra) for h in titulos])
    monkeypatch.setattr(win32gui, "IsWindowVisible", lambda h: True)
    monkeypatch.setattr(win32gui, "PostMessage", lambda h, *a: cerradas.append(h))
    monkeypatch.setattr(modulo, "_titulo", lambda h: titulos[h])
    monkeypatch.setattr(modulo, "_de_axiom", lambda h: h == 3)  # el chat de AXIOM
    monkeypatch.setattr(modulo, "es_navegador", lambda t: False)
    return modulo, cerradas


def test_cerrar_no_adivina_entre_varias_ventanas(sistema):
    modulo, cerradas = sistema
    respuesta = modulo.cerrar("AXIOM")
    assert respuesta.startswith("Hay 2 ventanas con «AXIOM»") and "No cerré ninguna" in respuesta
    assert cerradas == []  # antes: cerraba la sesión de Claude Code (la primera que calzaba)
    assert modulo.cerrar("comfyui") == "Cerré la ventana «ComfyUI (AXIOM) - run_nvidia_gpu.bat»." and cerradas == [2]


def test_lo_que_muestra_axiom_se_cierra_con_el_visor():
    from axiom.ventanas import Ventanas

    eventos = []
    ventanas = Ventanas(SimpleNamespace(emitir=lambda tipo, **d: eventos.append((tipo, d))))
    assert ventanas.mostrar_en_pantalla(cerrar=True).startswith("No encontré")  # nada abierto: sigue al cerebro
    ventanas._mostrado = ["qwen_imagen_00002_.png"]  # lo que dejó mostrar_en_pantalla
    assert ventanas.mostrar_en_pantalla(cerrar=True) == "Cerré lo que te estaba mostrando."
    assert eventos[-1] == ("mostrar", {"archivos": [], "cerrar": True})
    assert ventanas.mostrar_en_pantalla(cerrar=True).startswith("No encontré")


@pytest.mark.parametrize("frase", ["Cierra la imagen que acabaste de abrir hace poco.",
                                   "Cierra lo que escuchamos, el audio.", "cierra la imagen", "quita el video"])
def test_cerrar_la_imagen_o_el_audio_va_al_visor_y_no_a_otras_ventanas(frase):
    from axiom.rapido import Llamada, orden_rapida

    assert orden_rapida(frase) == Llamada("mostrar_en_pantalla", {"cerrar": True})


def test_un_video_ya_abierto_no_se_abre_en_otra_pestana(monkeypatch):
    from axiom import musica, uia, ventanas_win32

    elegidas, al_frente = [], []
    monkeypatch.setattr(ventanas_win32, "navegadores", lambda: [(10, "Chrome")])
    monkeypatch.setattr(ventanas_win32, "al_frente", lambda h: al_frente.append(h) or True)
    monkeypatch.setattr(uia, "listar_pestanas", lambda navs: [(10, "Gmail"),
                                                               (10, "Entre Broma y Broma | Los Atletas de La Risa - YouTube")])
    monkeypatch.setattr(uia, "seleccionar_pestana", lambda navs, nombre: elegidas.append(nombre) or (10, nombre))

    async def controlar(accion, app="", donde=""):
        return f"{accion}:{donde}"
    monkeypatch.setattr(musica, "controlar", controlar)
    respuesta = musica.video_ya_abierto("Entre Broma y Broma | Los Atletas de La Risa")
    assert respuesta.startswith("«Entre Broma y Broma | Los Atletas de La Risa» ya estaba abierto")
    assert respuesta.endswith("seguir:video") and al_frente == [10]
    assert elegidas == ["Entre Broma y Broma | Los Atletas de La Risa - YouTube"]
    assert musica.video_ya_abierto("Otro video que no está") is None
