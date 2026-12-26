"""Perfiles de rendimiento y modo gamer, sin tocar el PC real: powercfg, nvidia-smi, el registro y los procesos son
falsos; se revisa qué se pediría y que al salir del modo gamer todo vuelva como estaba."""
import asyncio
from types import SimpleNamespace

import pytest

from axiom import perfil_pc, rendimiento
from axiom.perfil_pc import ALTO, ECONOMIZADOR, EQUILIBRADO, MAXIMO, PerfilPC, leer_planes, plan_para, watts_para
from axiom.rapido import Llamada, orden_rapida

POWERCFG = f"""Combinaciones de energía existentes (* activas)
------------------------------------------------
GUID de plan de energía: {EQUILIBRADO}  (Equilibrado)
GUID de plan de energía: {ALTO}  (Alto rendimiento)
GUID de plan de energía: {ECONOMIZADOR}  (Economizador)
GUID de plan de energía: {MAXIMO}  (Máximo rendimiento) *
"""


def test_leer_planes_y_elegir():
    planes, activo = leer_planes(POWERCFG)
    assert len(planes) == 4 and activo == MAXIMO and planes[ECONOMIZADOR] == "Economizador"
    assert plan_para("gamer", planes) == MAXIMO and plan_para("silencioso", planes) == ECONOMIZADOR
    sin_maximo = {k: v for k, v in planes.items() if k != MAXIMO}
    assert plan_para("maximo", sin_maximo) == ALTO  # Windows suele esconder «Máximo rendimiento»
    assert [watts_para(p, 150, 180, 198) for p in ("silencioso", "equilibrado", "maximo", "gamer")] == [150, 180, 198, 198]


class _Stt:
    def __init__(self):
        self.motor, self.soltado, self.precargado = "gemma-audio", [], False

    def soltar_gemma(self):
        self.soltado.append("gemma")

    def soltar_whisper(self, solo_si_inactivo=False):
        self.soltado.append("whisper")

    def precargar_gemma(self):
        self.precargado = True


@pytest.fixture
def pc_falso(tmp_path, monkeypatch):
    llamadas = {"powercfg": [], "gpu": [], "globos": [], "terminados": [], "abiertos": []}
    globos = {"valor": 1}

    def ocultos(args, segundos=15):
        if args[:2] == ["powercfg", "/list"]:
            return SimpleNamespace(stdout=POWERCFG, returncode=0)
        llamadas["powercfg"].append(args)
        return SimpleNamespace(stdout="", returncode=0)

    def globos_de_windows(activos=None):
        antes = globos["valor"]
        if activos is not None:
            globos["valor"] = activos
            llamadas["globos"].append(activos)
        return antes

    class Proceso:
        def __init__(self, nombre, exe):
            self.info = {"name": nombre, "exe": exe}

        def terminate(self):
            llamadas["terminados"].append(self.info["name"])

    monkeypatch.setattr(perfil_pc, "_ocultos", ocultos)
    monkeypatch.setattr(perfil_pc, "_limites_gpu", lambda: (150.0, 180.0, 198.0))
    monkeypatch.setattr(perfil_pc, "poner_limite_gpu", lambda w: llamadas["gpu"].append(w) or f"GPU a {w} W")
    monkeypatch.setattr(perfil_pc, "_globos_de_windows", globos_de_windows)
    monkeypatch.setattr("psutil.process_iter", lambda campos: [Proceso("OneDrive.exe", "C:/OneDrive/OneDrive.exe"),
                                                               Proceso("chrome.exe", "C:/chrome.exe")])
    monkeypatch.setattr(perfil_pc.os, "startfile", lambda ruta: llamadas["abiertos"].append(ruta), raising=False)
    local = SimpleNamespace(detenido=False)
    local.detener_servidor = lambda: setattr(local, "detenido", True)
    eventos = []
    app = SimpleNamespace(stt=_Stt(), _cerebros={"local": local}, cfg={"hud": {"cerrar_en_juego": ["OneDrive.exe"]}},
                          bus=SimpleNamespace(emitir=lambda tipo, **d: eventos.append((tipo, d))),
                          _gpu_para_gemma=lambda: None, raiz=tmp_path)
    monkeypatch.setattr(rendimiento, "modo_juego", False)
    return PerfilPC(app), app, llamadas, eventos, local, globos


def test_modo_gamer_libera_todo_y_equilibrado_lo_devuelve(pc_falso, monkeypatch):
    perfil, app, llamadas, eventos, local, globos = pc_falso
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    respuesta = asyncio.run(perfil.perfil_rendimiento("gamer"))
    assert respuesta.startswith("Modo gamer: plan «Máximo rendimiento»; GPU a 198 W; apagué el modelo local")
    assert llamadas["powercfg"] == []  # ya estaba en Máximo rendimiento: no se toca
    assert local.detenido and app.stt.soltado == ["gemma", "whisper"] and app.stt.motor == "gemini"
    assert llamadas["terminados"] == ["OneDrive.exe"] and globos["valor"] == 0 and rendimiento.modo_juego
    assert ("modo_juego", {"activo": True}) in eventos and perfil.en_juego

    respuesta = asyncio.run(perfil.perfil_rendimiento("equilibrado"))
    assert "plan «Equilibrado»" in respuesta and "GPU a 180 W" in respuesta
    assert llamadas["powercfg"] == [["powercfg", "/setactive", EQUILIBRADO]]
    assert app.stt.motor == "gemma-audio" and app.stt.precargado  # la voz vuelve a Gemma
    assert llamadas["abiertos"] == ["C:/OneDrive/OneDrive.exe"] and globos["valor"] == 1 and not rendimiento.modo_juego
    assert ("modo_juego", {"activo": False}) in eventos and not perfil.en_juego


def test_silencioso_y_maximo_no_tocan_el_orbe_ni_la_voz(pc_falso):
    perfil, app, llamadas, eventos, local, globos = pc_falso
    assert "GPU a 150 W" in asyncio.run(perfil.perfil_rendimiento("silencioso"))
    assert "GPU a 198 W" in asyncio.run(perfil.perfil_rendimiento("maximo"))
    assert llamadas["powercfg"][0] == ["powercfg", "/setactive", ECONOMIZADOR]
    assert eventos == [] and app.stt.motor == "gemma-audio" and not local.detenido and llamadas["terminados"] == []


def test_mientras_juegas_nada_se_lee_solo(monkeypatch):
    monkeypatch.setattr(rendimiento, "modo_juego", True)
    monkeypatch.setattr(rendimiento, "en_ahorro", lambda: False)
    assert rendimiento.pausado()
    monkeypatch.setattr(rendimiento, "modo_juego", False)
    assert not rendimiento.pausado()


@pytest.mark.parametrize("texto, perfil", [
    ("Axi, voy a jugar", "gamer"), ("activa el modo gamer", "gamer"), ("modo videojuegos", "gamer"),
    ("pon el modo silencioso", "silencioso"), ("modo para dormir", "silencioso"),
    ("activa el perfil máximo rendimiento", "maximo"), ("voy a renderizar un video", "maximo"),
    ("terminé de jugar", "equilibrado"), ("sal del modo gamer", "equilibrado"), ("modo equilibrado", "equilibrado"),
])
def test_ordenes_del_perfil(texto, perfil):
    assert orden_rapida(texto) == Llamada("perfil_rendimiento", {"perfil": perfil})


def test_los_modos_de_apps_siguen_siendo_modos():
    assert orden_rapida("activa el modo trabajo") == Llamada("modo", {"nombre": "trabajo"})
