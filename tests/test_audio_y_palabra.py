"""29/10 noche: música con ACE-Step 1.5 desde AXIOM (flujo ace_audio) y la palabra de activación «AXIOM»
(openWakeWord + un clasificador propio en numpy, entrenado con tools/palabra_activacion.py)."""
import importlib.util
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from axiom import vigia

RAIZ = Path(__file__).resolve().parents[1]
FLUJOS = RAIZ / "plugins" / "comfyui" / "flujos"


def _cargar(nombre: str, ruta: Path, paquete: bool = False):
    spec = importlib.util.spec_from_file_location(nombre, ruta, submodule_search_locations=[str(ruta.parent)]
                                                  if paquete else None)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def comfy():
    return _cargar("prueba_comfyui_audio", RAIZ / "plugins" / "comfyui" / "__init__.py", paquete=True)


@pytest.fixture(autouse=True)
def _limpio(monkeypatch):
    monkeypatch.setattr(vigia, "_EXTERNO", [])
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    monkeypatch.setattr(vigia, "GENERADOS", [])
    monkeypatch.setattr(vigia, "_MOSTRADOS", set())


# ---------- ACE-Step: música desde AXIOM ----------

def test_ace_audio_es_un_flujo_de_audio_y_el_de_por_defecto(comfy, tmp_path):
    assert comfy.perfil(FLUJOS / "ace_audio.json") == {"entradas": 0, "salida": "audio", "clase": "audio"}
    assert comfy.elegir_flujo("", "audio")[0] == "ace_audio" and comfy.elegir_flujo("ace", "audio")[0] == "ace_audio"
    assert comfy.modelo_del_flujo(FLUJOS / "ace_audio.json") == "acestep_v1.5_turbo.safetensors"
    con_audio = tmp_path / "remezcla.json"  # pide un audio de entrada: eso no se corre desde aquí
    con_audio.write_text(json.dumps({"1": {"class_type": "LoadAudio", "inputs": {}},
                                     "2": {"class_type": "SaveAudioMP3", "inputs": {}}}), encoding="utf-8")
    assert comfy.perfil(con_audio)["clase"] == "otro"


def test_el_flujo_recibe_estilo_letra_duracion_y_una_sola_semilla(comfy):
    grafo = comfy.preparar(FLUJOS / "ace_audio.json", "cumbia chilena, güira", extra={
        "letra": "[Chorus]\nY dale", "segundos": 45.0, "idioma": "es", "bpm": 100, "tonalidad": "A minor"})
    texto = grafo["94"]["inputs"]
    assert (texto["tags"], texto["lyrics"], texto["duration"], texto["language"], texto["bpm"], texto["keyscale"]) == \
        ("cumbia chilena, güira", "[Chorus]\nY dale", 45.0, "es", 100, "A minor")
    assert grafo["98"]["inputs"]["seconds"] == 45.0 and isinstance(grafo["3"]["inputs"]["seed"], int)
    assert grafo["3"]["inputs"]["seed"] == texto["seed"]
    assert "{{" not in json.dumps(grafo)


def test_generar_audio_valida_y_sin_letra_es_instrumental(comfy, monkeypatch):
    pedidos = []
    monkeypatch.setattr(comfy, "encargar", lambda prompt, flujo, tipo, **k: pedidos.append((prompt, tipo, k)) or "ok")
    assert comfy.generar_audio("lofi tranquilo") == "ok"
    assert pedidos[0][1] == "audio" and pedidos[0][2]["extra"]["letra"] == "[Instrumental]"
    assert pedidos[0][2]["extra"]["segundos"] == 60.0
    assert "5 a 600" in comfy.generar_audio("x", segundos=900)
    assert "Tonalidad" in comfy.generar_audio("x", tonalidad="La menor")
    assert "Idioma" in comfy.generar_audio("x", idioma="klingon")


def test_un_flujo_de_audio_no_se_corre_como_imagen(comfy):
    assert "hace audio" in comfy.encargar("un faro", "ace_audio", "imagen")


def test_el_audio_llega_al_chat_y_a_telegram_con_su_nombre(monkeypatch):
    entrada = {"status": {"status_str": "success"},
               "outputs": {"107": {"audio": [{"filename": "ace_audio_00001.mp3", "subfolder": "axiom", "type": "output"}]}}}
    t = vigia.TrabajoComfy("p-1", "ace_audio", "cumbia", "http://comfy", lambda url, espera=3: (
        json.dumps({"p-1": entrada}).encode() if "/history/" in url else b"MP3"), desde=100, liberar=None, que="el audio")
    aviso = t.revisar(160)[0]
    assert aviso.audio == b"MP3" and aviso.voz == "Listo, terminó el audio con ace_audio."
    assert aviso.archivos == [str(vigia.COMFY_SALIDA / "axiom" / "ace_audio_00001.mp3")] and "1 audio" in aviso.texto
    enviados = []
    v = vigia.Vigia(Path("no_existe.json"), fuentes=lambda: [], avisar=lambda *a, **k: enviados.append(k))
    v._contar(aviso)
    assert enviados[0]["audio"] == b"MP3" and enviados[0]["nombre_audio"] == "ace_audio_00001.mp3"


def test_si_falla_dice_el_audio_y_no_la_imagen():
    t = vigia.TrabajoComfy("p-1", "ace_audio", "", "http://comfy", lambda *a, **k: b"{}", desde=100, liberar=None,
                           que="el audio")
    assert t._final(200, "se cayó").voz.startswith("El audio con ace_audio falló")
    assert t.clave["que"] == "el audio"  # se guarda: un trabajo retomado tras reiniciar lo dice igual


def test_telegram_recibe_el_audio_para_escucharlo():
    from axiom.avisos import Avisos

    enviados = []
    tg = SimpleNamespace(activo=True, audio=lambda datos, pie, nombre, botones: enviados.append((datos, pie, nombre)) or 7)
    avisos = Avisos.__new__(Avisos)
    avisos._telegram = lambda: tg
    assert avisos.mandar("🎨 ace_audio terminó", audio=b"MP3", nombre_audio="tema.mp3") == [7]
    assert enviados == [(b"MP3", "🎨 ace_audio terminó", "tema.mp3")]


# ---------- palabra de activación ----------

def test_numpy_calcula_lo_mismo_que_la_red_entrenada():
    torch = pytest.importorskip("torch")
    from axiom.voz.palabra import puntajes

    herramienta = _cargar("prueba_palabra_activacion", RAIZ / "tools" / "palabra_activacion.py")
    red = herramienta._Red(torch, oculta=8)
    x = np.random.default_rng(1).standard_normal((5, 16, 96)).astype(np.float32)
    with torch.no_grad():
        esperado = torch.sigmoid(red.modelo(torch.from_numpy(x)))[:, 0].numpy()
    assert np.allclose(puntajes(red.pesos(), x), esperado, atol=1e-5)  # el detector de AXIOM y el de torch coinciden


def _pesos(salida: float) -> dict:
    azar = np.random.default_rng(0)
    return {"w1": azar.standard_normal((1536, 4)).astype(np.float32) * 0.01, "b1": np.zeros(4, np.float32),
            "g1": np.ones(4, np.float32), "n1": np.zeros(4, np.float32),
            "w2": np.zeros((4, 4), np.float32), "b2": np.zeros(4, np.float32), "g2": np.ones(4, np.float32),
            "n2": np.zeros(4, np.float32), "w3": np.zeros((4, 1), np.float32), "b3": np.array([salida], np.float32),
            "umbral": np.float32(0.6)}


def test_el_detector_se_dispara_con_dos_trozos_seguidos_y_descansa(tmp_path):
    pytest.importorskip("openwakeword")
    from axiom.voz.palabra import DetectorPalabra, crear

    modelo = tmp_path / "axiom.npz"
    np.savez(modelo, **_pesos(10.0))  # siempre «oye AXIOM»
    detector = DetectorPalabra(modelo, sobre_ambiente=0)  # audio en silencio: aquí el filtro de fondo no cuenta
    assert detector.umbral == pytest.approx(0.6)
    frame = np.zeros(160, np.int16)
    disparos = [i for i in range(16 * 30) if detector.procesar(frame)]
    assert disparos[0] == 15  # 2 trozos de 80 ms (16 frames de 10 ms) sobre el umbral
    assert disparos[1] - disparos[0] == 8 * 27  # después descansa 2 s (25 trozos) y vuelve a juntar 2
    detector.reiniciar()
    assert [i for i in range(16) if detector.procesar(frame)] == [15]
    np.savez(modelo, **_pesos(-10.0))  # nunca
    nunca = DetectorPalabra(modelo)
    assert not any(nunca.procesar(frame) for _ in range(400))
    assert crear({"activa": False}, tmp_path) is None
    assert crear({"modelo": "no_existe.npz"}, tmp_path) is None  # sin entrenar: solo palmadas
    (tmp_path / "roto.npz").write_bytes(b"no es un modelo")
    avisos = []
    assert crear({"modelo": "roto.npz"}, tmp_path, avisos.append) is None and "no cargó" in avisos[0]
    assert crear({"modelo": "axiom.npz", "umbral": 0.9}, tmp_path, avisos.append).umbral == 0.9


def test_el_filtro_de_fondo_frena_la_palabra_que_viene_de_la_musica(tmp_path):
    """29/10: 14 disparos en 25 min con música sonando. Tu «AXIOM» suena más fuerte que el fondo; la canción, no."""
    pytest.importorskip("openwakeword")
    from axiom.voz.palabra import DetectorPalabra

    modelo = tmp_path / "axiom.npz"
    np.savez(modelo, **_pesos(10.0))  # el modelo siempre «oye» AXIOM: solo decide el filtro
    detector = DetectorPalabra(modelo)
    azar = np.random.default_rng(3)
    musica = lambda: (azar.standard_normal(160) * 1500).astype(np.int16)  # noqa: E731
    for _ in range(8 * 40):  # los primeros segundos no hay fondo con qué comparar
        detector.procesar(musica())
    assert not any(detector.procesar(musica()) for _ in range(8 * 60)) and detector.descartadas > 0
    voz = lambda: (azar.standard_normal(160) * 8000).astype(np.int16)  # noqa: E731
    assert any(detector.procesar(voz()) for _ in range(8 * 4))  # tú, más fuerte que la música


def test_axiom_despierta_con_la_palabra_sin_pitido_y_con_lo_dicho_justo_antes(monkeypatch):
    from axiom.voz import microfono
    from axiom.voz.microfono import AjustesGrabacion, Microfono
    from axiom.voz.palmadas import AjustesPalmadas

    class _Palabra:
        def __init__(self):
            self.n, self.reiniciada = 0, False

        def procesar(self, frame):
            self.n += 1
            return self.n == 30

        def reiniciar(self):
            self.reiniciada = True

    cuadros = [np.full(160, i, np.int16) for i in range(60)]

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
    eventos, palabra = [], _Palabra()
    mic = Microfono(lambda: eventos.append("palmadas"), lambda audio: None, lambda: eventos.append("nada"),
                    AjustesPalmadas(), AjustesGrabacion(), palabra=palabra, on_palabra=lambda: eventos.append("palabra"),
                    avisar=lambda t: None)
    previos = []

    def grabar(frames, previo=None):
        previos.append(previo)
        mic._parar.set()
        return None
    mic._grabar_pedido = grabar
    hilo = threading.Thread(target=mic._escuchar, args=(False,))
    hilo.start()
    hilo.join(5)
    assert eventos == ["palabra", "nada"] and palabra.reiniciada
    assert [int(c[0]) for c in previos[0]] == list(range(0, 30))[-int(0.3 * 100):]  # los 0,3 s antes de «AXIOM»


def test_tras_la_palabra_no_se_salta_el_comienzo_del_pedido():
    import webrtcvad

    from axiom.voz.microfono import AjustesGrabacion, Frase

    g = AjustesGrabacion()
    previo = [np.zeros(160, np.int16)] * 5
    con_palabra, con_palmadas = Frase(g, 0.001, webrtcvad.Vad(2), previo), Frase(g, 0.001, webrtcvad.Vad(2))
    assert con_palabra._ignorar == 0 and len(con_palabra._previo) == 5
    assert con_palmadas._ignorar == g.ignorar_inicio  # con palmadas suena el pitido: ese se salta
