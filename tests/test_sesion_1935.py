"""Sesión del 29/10 (19:35-20:04): «ponle play al video de YouTube que está acá» abría OTRA pestaña con el mismo video;
el volumen de YouTube Music no se movía (la app decía 45 %); Gemini respondió 400 y el pedido cayó al modelo local
(~70 s); y la palabra «AXIOM» se disparó sola con un video sonando (se guarda lo que oyó para aprender)."""
import asyncio
import json
from types import SimpleNamespace

import numpy as np
import pytest

from axiom import musica
from axiom.musica import EN_PAUSA, SONANDO, controlar, donde_de


class _Sesion:
    def __init__(self, app, estado, titulo):
        self.source_app_user_model_id, self.estado, self.hecho = app, estado, []
        self._datos = SimpleNamespace(title=titulo, artist="")

    def get_playback_info(self):
        return SimpleNamespace(playback_status=self.estado)

    async def try_get_media_properties_async(self):
        return self._datos

    async def try_play_async(self):
        self.hecho.append("play")
        self.estado = SONANDO

    async def try_pause_async(self):
        self.hecho.append("pausa")
        self.estado = EN_PAUSA


def _windows(monkeypatch, *sesiones):
    async def gestor():
        return SimpleNamespace(get_sessions=lambda: list(sesiones), get_current_session=lambda: sesiones[-1])
    monkeypatch.setattr(musica, "_gestor", gestor)


@pytest.mark.parametrize("texto, donde", [
    ("ponle play al video", "video"),
    ("Ponle pausa a la música y ponle play al video de YouTube que está acá", "video"),
    ("pausa la canción", "musica"),
    ("pon play en YouTube Music", "musica"),
    ("dale play", ""),
])
def test_sabe_si_hablas_del_video_o_de_la_musica(texto, donde):
    assert donde_de(texto) == donde


def test_play_al_video_abierto_en_su_pestana_sin_tocar_la_musica(monkeypatch):
    video = _Sesion("chrome.exe", EN_PAUSA, "Entre Broma y Broma | Los Atletas de La Risa")
    app = _Sesion("YouTube Music.exe", SONANDO, "Bala De Abacaxi")
    _windows(monkeypatch, video, app)
    assert asyncio.run(controlar("seguir", donde="video")) == "Sigue «Entre Broma y Broma | Los Atletas de La Risa»."
    assert video.hecho == ["play"] and app.hecho == []  # antes: «Ya está sonando» (miraba YouTube Music)
    assert asyncio.run(controlar("pausar", donde="musica")) == "Pausé «Bala De Abacaxi»." and app.hecho == ["pausa"]
    assert asyncio.run(controlar("pausar", donde="video")) == "Pausé «Entre Broma y Broma | Los Atletas de La Risa»."


def test_un_video_que_windows_no_conoce_se_toca_en_su_pestana(monkeypatch):
    _windows(monkeypatch, _Sesion("YouTube Music.exe", SONANDO, "Buchicho"))
    monkeypatch.setattr(musica, "_video_con_teclas", lambda: "Le di play a «Video» en su pestaña.")
    assert asyncio.run(controlar("seguir", donde="video")) == "Le di play a «Video» en su pestaña."
    assert asyncio.run(controlar("pausar", donde="video")) == "No hay ningún video del navegador sonando ni en pausa."


def test_la_herramienta_musica_acepta_donde(monkeypatch):
    llamados = []

    async def falso(accion, app="", donde=""):
        llamados.append((accion, donde))
        return "ok"
    monkeypatch.setattr(musica, "controlar", falso)
    m = musica.Musica()
    assert asyncio.run(m.musica("seguir", donde="video")) == "ok" and llamados == [("seguir", "video")]
    with pytest.raises(ValueError):
        asyncio.run(m.musica("seguir", donde="tele"))


def test_si_gemini_rechaza_el_pedido_reintenta_sin_la_conversacion(monkeypatch, tmp_path):
    import httpx
    from openai import BadRequestError

    from axiom.cerebros import openai_compat
    from axiom.cerebros.openai_compat import CerebroOpenAI

    monkeypatch.setattr(openai_compat, "RECHAZOS", tmp_path)
    vistos = []

    async def crear(model, messages, **_):
        vistos.append(len(messages))
        if len(messages) > 2:
            raise BadRequestError("Request contains an invalid argument.", body=None,
                                  response=httpx.Response(400, request=httpx.Request("POST", "http://x")))
        mensaje = SimpleNamespace(tool_calls=None, content="Le di play al video.")
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])

    cerebro = CerebroOpenAI("gemini", "http://x/v1", "gemini-3.1-flash-lite", "prompt",
                            SimpleNamespace(schemas_openai=lambda _p: []))
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    cerebro._historial = [[{"role": "user", "content": "cierra la ventana"}, {"role": "assistant", "content": "Listo."}]]
    assert asyncio.run(cerebro.responder("ponle play al video")) == "Le di play al video."
    assert vistos == [4, 2]  # con la conversación: 400; sin ella: responde (antes: al modelo local, ~70 s)
    guardado = json.loads(next(tmp_path.glob("*.json")).read_text(encoding="utf-8"))
    assert "invalid argument" in guardado["error"] and guardado["mensajes"][-1]["content"] == "ponle play al video"
    intentos = []

    async def rechaza(model, messages, **_):
        intentos.append(len(messages))
        raise BadRequestError("invalid", body=None, response=httpx.Response(400, request=httpx.Request("POST", "http://x")))
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=rechaza)))
    cerebro._historial = []
    with pytest.raises(BadRequestError):  # sin conversación que sacar: sigue al cerebro de respaldo, sin vueltas
        asyncio.run(cerebro.responder("hola"))
    assert intentos == [2]


def test_axiom_guarda_lo_que_oyo_al_dispararse_la_palabra(monkeypatch):
    import threading

    from axiom.voz import microfono
    from axiom.voz.microfono import AjustesGrabacion, Microfono
    from axiom.voz.palmadas import AjustesPalmadas

    cuadros = [np.full(160, i, np.int16) for i in range(260)]

    class _Entrada:
        device = 0

        def __init__(self, callback, **_k):
            self.callback = callback

        def __enter__(self):
            for c in cuadros:
                self.callback(c.reshape(-1, 1), None, None, None)
            return self

        def __exit__(self, *_a):
            return False

    monkeypatch.setattr(microfono, "sd", SimpleNamespace(
        InputStream=_Entrada, query_devices=lambda *a: {"name": "falso", "hostapi": 0},
        query_hostapis=lambda: [], default=SimpleNamespace(device=[0, 0])))
    palabra = SimpleNamespace(n=0, reiniciar=lambda: None)

    def procesar(frame):
        palabra.n += 1
        return palabra.n == 250
    palabra.procesar = procesar
    mic = Microfono(lambda: None, lambda a: None, lambda: None, AjustesPalmadas(), AjustesGrabacion(),
                    palabra=palabra, on_palabra=lambda: None, avisar=lambda t: None)
    mic._grabar_pedido = lambda frames, previo=None: mic._parar.set()
    hilo = threading.Thread(target=mic._escuchar, args=(False,))
    hilo.start()
    hilo.join(5)
    assert len(mic.ultimo_disparo) == 200 * 160  # los 2 s antes de «AXIOM»
    assert mic.ultimo_disparo[0] == 50 and mic.ultimo_disparo[-1] == 249
