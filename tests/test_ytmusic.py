"""YouTube Music con Aeri: el cliente contra una Aeri falsa con el mismo control remoto (WebSocket, estado JSON y
órdenes {"cmd": ...} de src/remote.rs v0.5.0), el servidor MCP y las órdenes rápidas."""
import asyncio
import json
import threading
from pathlib import Path

import pytest

from axiom import ytmusic
from axiom.rapido import Especial, Llamada, orden_rapida

BUSQUEDA = {"contents": {"tabbedSearchResultsRenderer": {"tabs": [{"tabRenderer": {"content": {"sectionListRenderer": {
    "contents": [
        {"musicCardShelfRenderer": {"title": {"runs": [{"text": "Lemonade", "navigationEndpoint": {"watchEndpoint": {
            "videoId": "LEMON"}}}]}, "subtitle": {"runs": [{"text": "Canción"}, {"text": " • "}, {"text": "Don Toliver"}]}}},
        {"musicShelfRenderer": {"contents": [
            {"musicResponsiveListItemRenderer": {"playlistItemData": {"videoId": "LEMON"}, "flexColumns": []}},
            {"musicResponsiveListItemRenderer": {"playlistItemData": {"videoId": "BANDIT"}, "flexColumns": [
                {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Bandit"}]}}},
                {"musicResponsiveListItemFlexColumnRenderer": {"text": {"runs": [{"text": "Don Toliver"}, {"text": " • 3:12"}]}}}]}},
        ]}}]}}}}]}}}


class _Aeri:
    """El reproductor de la app falsa: una cola y la posición de la que suena."""

    def __init__(self):
        self.cola, self.actual, self.playing, self.volumen = ["UNO", "DOS"], 0, False, 0.5
        self.repetir, self.posicion, self.ordenes, self.cerrada_pausa_primero = "off", 10, [], True

    def estado(self, playing=None) -> dict:
        return {"id": self.cola[self.actual], "index": self.actual, "title": self.cola[self.actual].title(),
                "artist": "Artista", "album": None, "playing": self.playing if playing is None else playing,
                "liked": False, "disliked": False, "repeat": self.repetir, "shuffle": False, "volume": self.volumen,
                "position": self.posicion, "duration": 200,
                "up_next": [{"index": i, "id": v, "title": v.title(), "artist": "Artista"}
                            for i, v in enumerate(self.cola) if i > self.actual]}

    def aplicar(self, o: dict) -> list[dict]:
        """Los estados que manda tras la orden (como la app: al saltar, primero uno con playing=false)."""
        self.ordenes.append(o)
        cmd = o["cmd"]
        if cmd == "toggle":
            self.playing = not self.playing
        elif cmd == "set_volume":
            self.volumen = o["value"]
        elif cmd == "repeat":
            self.repetir = o["value"]
        elif cmd == "seek":
            self.posicion = o["value"]
        elif cmd == "enqueue":
            self.cola.insert(self.actual + 1 if o.get("next") else len(self.cola), o["value"])
        elif cmd in ("jump", "next"):
            self.actual = o["value"] if cmd == "jump" else self.actual + 1
            self.posicion, self.playing = 0, True
            return [self.estado(playing=False), self.estado()]
        elif cmd == "remove":
            del self.cola[o["value"]]
        return [self.estado()]


@pytest.fixture
def aeri(tmp_path):
    from websockets.sync.server import serve

    app = _Aeri()

    def manejar(ws):
        ws.send(json.dumps(app.estado()))
        for texto in ws:
            for e in app.aplicar(json.loads(texto)):
                ws.send(json.dumps(e))

    servidor = serve(manejar, "127.0.0.1", 0)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    puerto = servidor.socket.getsockname()[1]
    exe = tmp_path / "ytm-rs.exe"
    exe.write_text("")
    cliente = ytmusic.YouTubeMusic(url=f"ws://127.0.0.1:{puerto}", exe=exe, config=tmp_path / "app.ron",
                                   buscador=lambda texto, solo: BUSQUEDA)
    yield cliente, app
    servidor.shutdown()


def test_leer_la_busqueda_destacado_primero_y_sin_repetidos():
    temas = ytmusic.leer_busqueda(BUSQUEDA)
    assert [(t.video_id, t.titulo) for t in temas] == [("LEMON", "Lemonade"), ("BANDIT", "Bandit")]
    assert temas[0].detalle == "Canción • Don Toliver" and temas[1].detalle == "Don Toliver • 3:12"


def test_poner_una_cancion_la_agrega_salta_a_ella_y_no_la_pausa(aeri):
    cliente, app = aeri
    assert cliente.reproducir("lemonade don toliver") == "Sonando en YouTube Music: Lemonade — Canción • Don Toliver."
    assert app.cola[app.actual] == "LEMON" and app.playing  # el primer estado tras saltar dice playing=false: no se pausó
    assert [o["cmd"] for o in app.ordenes] == ["enqueue", "jump"]


def test_agregar_despues_o_al_final_no_cambia_lo_que_suena(aeri):
    cliente, app = aeri
    assert "para después de la actual" in cliente.reproducir("lemonade", "siguiente")
    assert "al final de la cola" in cliente.reproducir("lemonade", "al_final")
    assert app.cola == ["UNO", "LEMON", "DOS", "LEMON"] and app.actual == 0


def test_estado_volumen_tiempo_repetir_y_cola(aeri):
    cliente, app = aeri
    assert cliente.estado() == "En pausa: Uno — Artista · 0:10 de 3:20 · volumen 50 %."
    assert cliente.volumen(30) == "Volumen de YouTube Music: 30 %." and app.volumen == 0.3
    cliente.tiempo("adelantar", 30)
    assert app.posicion == 40
    cliente.tiempo("retroceder", 100)
    assert app.posicion == 0
    assert cliente.repetir("una") == "Repitiendo esta canción." and app.repetir == "one"
    assert cliente.cola() == "0. ▶ Uno — Artista\n1. Dos — Artista"
    cliente.control("play")
    cliente.control("play")  # ya suena: no la pausa
    assert app.playing and [o["cmd"] for o in app.ordenes].count("toggle") == 1


def test_sin_app_o_con_el_control_apagado_lo_dice_claro(tmp_path, monkeypatch):
    sin_exe = ytmusic.YouTubeMusic(url="ws://127.0.0.1:9", exe=tmp_path / "no.exe", config=tmp_path / "app.ron")
    with pytest.raises(ytmusic.NoDisponible, match="No encontré Aeri"):
        sin_exe.estado()
    exe = tmp_path / "ytm-rs.exe"
    exe.write_text("")
    monkeypatch.setattr(ytmusic, "_app_abierta", lambda: ["abierta"])
    abierta = ytmusic.YouTubeMusic(url="ws://127.0.0.1:9", exe=exe, config=tmp_path / "app.ron")
    with pytest.raises(ytmusic.NoDisponible, match="prepara YouTube Music"):
        abierta.estado()


def test_con_la_app_cerrada_enciende_el_control_y_la_abre(aeri, tmp_path, monkeypatch):
    cliente, app = aeri
    url = cliente.url
    cliente.url = "ws://127.0.0.1:9"  # cerrada: nadie escucha
    abiertas = []
    monkeypatch.setattr(ytmusic, "_app_abierta", lambda: [])
    monkeypatch.setattr(ytmusic.os, "startfile", lambda exe: (abiertas.append(exe), setattr(cliente, "url", url)))
    (tmp_path / "app.ron").write_text('{\n    "volume": "1.0",\n    "remote_enabled": "0",\n}\n', encoding="utf-8")
    assert cliente.estado().startswith("En pausa: Uno")
    assert abiertas and '"remote_enabled": "1"' in (tmp_path / "app.ron").read_text(encoding="utf-8")


def test_encender_control_sin_config_la_crea(tmp_path):
    ruta = tmp_path / "data" / "app.ron"
    ytmusic.encender_control(ruta)
    assert '"remote_enabled": "1"' in ruta.read_text(encoding="utf-8")
    ytmusic.encender_control(ruta)  # ya encendido: no lo toca
    assert ruta.read_text(encoding="utf-8").count("remote_enabled") == 1


def test_el_servidor_mcp_expone_sus_herramientas():
    import importlib.util

    spec = importlib.util.spec_from_file_location("mcp_ytm", Path(__file__).resolve().parents[1] / "servidores_mcp" / "youtube_music.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    herramientas = asyncio.run(modulo.servidor.list_tools())
    nombres = {h.name for h in herramientas}
    assert nombres == {"ytm_reproducir", "ytm_control", "ytm_estado", "ytm_volumen", "ytm_tiempo", "ytm_repetir",
                       "ytm_buscar", "ytm_cola", "ytm_preparar"}
    control = next(h for h in herramientas if h.name == "ytm_control")
    assert "me_gusta" in json.dumps(control.input_schema if hasattr(control, "input_schema") else control.inputSchema)


@pytest.mark.parametrize("texto, esperado", [
    ("ponme a Don Toliver", Especial("ytm_reproducir", "Don Toliver")),
    ("Axi, abre YouTube Music y pon a Don Toliver", Especial("ytm_reproducir", "Don Toliver")),
    ("abre youtube music y ponme Lemonade", Especial("ytm_reproducir", "Lemonade")),
    ("pone música de Don Toliver", Especial("ytm_reproducir", "Don Toliver")),
    ("ponte un tema de Michael Jackson", None),  # no es claro: al cerebro, que usa las herramientas de la app
    ("abre youtube music", Especial("abrir", "youtube music")),
    ("pon Thriller en youtube", Llamada("reproducir", {"busqueda": "Thriller", "donde": "youtube"})),
    ("agrega Bandit a la cola", Especial("ytm_al_final", "Bandit")),
    ("pon Lemonade después", Especial("ytm_siguiente", "Lemonade")),
    ("pon Lemonade al final de la cola", Especial("ytm_al_final", "Lemonade")),
    ("dale like a esta canción", Especial("ytm_control", "me_gusta")),
    ("me gusta esta canción", Especial("ytm_control", "me_gusta")),
    ("modo aleatorio", Especial("ytm_control", "aleatorio")),
    ("repite esta canción", Especial("ytm_repetir", "una")),
    ("deja de repetir", Especial("ytm_repetir", "no")),
    ("adelanta 30 segundos", Especial("ytm_tiempo", "adelantar:30")),
    ("retrocede un minuto", Especial("ytm_tiempo", "retroceder:60")),
    ("prepara YouTube Music", Especial("ytm_preparar")),
])
def test_ordenes_rapidas_de_youtube_music(texto, esperado):
    assert orden_rapida(texto) == esperado
