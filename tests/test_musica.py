"""Música: órdenes cortas sin el cerebro y el control de Windows (pausar no reanuda). Sin sonar nada de verdad."""
import asyncio
from types import SimpleNamespace

import pytest

from axiom import musica
from axiom.musica import EN_PAUSA, SONANDO, controlar, pedido_de_musica


@pytest.mark.parametrize("texto, accion", [
    ("Para la música, por favor, acción.", "pausar"),  # la frase del registro del 27/10
    ("Axi, para la música", "pausar"),
    ("pausa", "pausar"),
    ("ponle pausa a la canción", "pausar"),
    ("detén el video", "pausar"),
    ("apaga la música un rato", "pausar"),
    ("páralo un rato, por favor", "pausar"),
    ("sigue la música", "seguir"),
    ("reanuda", "seguir"),
    ("dale play", "seguir"),
    ("siguiente canción", "siguiente"),
    ("pasa la canción", "siguiente"),
    ("pon la anterior", "anterior"),
    ("¿qué está sonando?", "que_suena"),
    ("qué canción es", "que_suena"),
    ("pon música", "poner"),
    ("Axi, ponme algo de música por favor", "poner"),
])
def test_ordenes_de_musica(texto, accion):
    assert pedido_de_musica(texto) == accion


@pytest.mark.parametrize("texto", [
    "busca un video para aprender inglés",  # «para» como preposición: va al cerebro
    "pon música de Don Toliver",  # una búsqueda: va al cerebro (reproducir)
    "pon la música para estudiar",
    "sigue contando la historia",
    "abre YouTube",
    "quiero que me expliques por qué para la lluvia se usa paraguas y no otra cosa",
    "Apaga el PC",  # 31/10 por Telegram: pausaba la música en vez de apagar
    "apaga el computador",
    "para el pomodoro",
])
def test_lo_que_no_es_una_orden_de_musica_va_al_cerebro(texto):
    assert pedido_de_musica(texto) is None


class _Sesion:
    def __init__(self, estado, titulo="Dreamin'", artista="Ava Max", app="YouTube Music.exe"):
        self.estado, self.hecho, self.source_app_user_model_id = estado, [], app
        self._datos = SimpleNamespace(title=titulo, artist=artista)

    def get_playback_info(self):
        return SimpleNamespace(playback_status=self.estado)

    async def try_get_media_properties_async(self):
        return self._datos

    async def try_pause_async(self):
        self.hecho.append("pausa")
        self.estado = EN_PAUSA

    async def try_play_async(self):
        self.hecho.append("play")
        self.estado = SONANDO

    async def try_skip_next_async(self):
        self.hecho.append("siguiente")


def _con(monkeypatch, sesion):
    async def _sesion(nombre_app="", donde=""):
        return sesion

    monkeypatch.setattr(musica, "_sesion", _sesion)
    dormir = asyncio.sleep  # el original: musica.asyncio ES el módulo asyncio
    monkeypatch.setattr(musica.asyncio, "sleep", lambda s: dormir(0))


def test_pausar_solo_pausa_lo_que_suena(monkeypatch):
    s = _Sesion(SONANDO)
    _con(monkeypatch, s)
    assert asyncio.run(controlar("pausar")) == "Pausé «Dreamin'» de Ava Max."
    assert asyncio.run(controlar("pausar")) == "La música ya estaba en pausa."  # la tecla multimedia la habría vuelto a poner
    assert s.hecho == ["pausa"]


def test_seguir_solo_reanuda_lo_que_esta_en_pausa(monkeypatch):
    s = _Sesion(EN_PAUSA)
    _con(monkeypatch, s)
    assert asyncio.run(controlar("seguir")) == "Sigue «Dreamin'» de Ava Max."
    assert asyncio.run(controlar("seguir")).startswith("Ya está sonando")
    assert s.hecho == ["play"]


def test_que_suena_y_siguiente(monkeypatch):
    s = _Sesion(EN_PAUSA)
    _con(monkeypatch, s)
    assert asyncio.run(controlar("que_suena")) == "Está en pausa «Dreamin'» de Ava Max."
    assert asyncio.run(controlar("siguiente")).startswith("Ahora suena") and s.hecho == ["siguiente"]


def test_sin_nada_sonando(monkeypatch):
    _con(monkeypatch, None)
    assert asyncio.run(controlar("pausar")) == "No hay nada sonando ni en pausa."


def test_poner_musica_reanuda_lo_pausado_o_abre_la_app_y_le_da_play(monkeypatch, tmp_path):
    s = _Sesion(EN_PAUSA)
    _con(monkeypatch, s)
    assert asyncio.run(controlar("poner")).startswith("Sigue «Dreamin'»") and s.hecho == ["play"]

    app = tmp_path / "YouTube Music.exe"
    app.write_text("")
    abiertas, nueva = [], _Sesion(EN_PAUSA)
    monkeypatch.setattr(musica.subprocess, "Popen", lambda args, **kw: abiertas.append(args))

    async def _sesion(nombre_app=""):  # sin música hasta que la app se abre
        return nueva if abiertas and nombre_app else None

    monkeypatch.setattr(musica, "_sesion", _sesion)
    assert asyncio.run(controlar("poner", str(app))) == "Abrí YouTube Music y puse play: «Dreamin'» de Ava Max."
    assert abiertas == [[str(app)]] and nueva.hecho == ["play"]
