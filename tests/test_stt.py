from types import SimpleNamespace

import numpy as np
import webrtcvad

from axiom.voz import stt
from axiom.voz.microfono import AjustesGrabacion, Frase
from axiom.voz.stt import Transcriptor, guardar_wav, limpiar, normalizar

SR = 16000


def _vocal(segundos: float, nivel: float) -> np.ndarray:
    """Algo con forma de voz para webrtcvad: armónicos de 140 Hz con formantes."""
    t = np.arange(int(segundos * SR)) / SR
    x = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 25)) * (1 + 0.5 * np.sin(2 * np.pi * 4 * t))
    return (x / np.abs(x).max() * nivel * 32767).astype(np.int16)


def _ruido(segundos: float, rms: float, rng) -> np.ndarray:
    return (rng.standard_normal(int(segundos * SR)) * rms * 32767).astype(np.int16)


def _pasar(frase: Frase, senal: np.ndarray):
    for n in range(0, len(senal) - 160, 160):
        estado = frase.agregar(senal[n:n + 160].copy())
        if estado:
            return estado, n / SR
    return None, len(senal) / SR


def test_fin_de_frase_no_se_confunde_con_el_ruido_del_bluetooth():
    rng = np.random.default_rng(0)
    g = AjustesGrabacion(ignorar_inicio=0.25, silencio_fin=0.9, espera_max=5)
    senal = np.concatenate([_ruido(0.6, 0.0008, rng), _vocal(1.5, 0.3), _ruido(4, 0.0008, rng)])
    frase = Frase(g, ruido=0.0008, vad=webrtcvad.Vad(2))
    estado, cuando = _pasar(frase, senal)
    assert estado == "listo" and 2.9 < cuando < 3.3  # termina ~0,9 s después de la voz (antes seguía hasta 20 s)
    solo_ruido = Frase(g, ruido=0.0008, vad=webrtcvad.Vad(2))
    assert _pasar(solo_ruido, _ruido(7, 0.0008, rng))[0] == "nada"  # el ruido solo no cuenta como hablar


def test_no_corta_al_que_habla_lento_y_piensa_entre_palabras():
    rng = np.random.default_rng(1)
    senal = np.concatenate([_ruido(0.5, 0.005, rng), _vocal(1.0, 0.12), _vocal(1.5, 0.05), _ruido(1.1, 0.005, rng),
                            _vocal(0.8, 0.12), _ruido(4, 0.005, rng)])  # baja la voz, piensa 1,1 s y sigue
    estado, cuando = _pasar(Frase(AjustesGrabacion(ignorar_inicio=0.25, espera_max=5), ruido=0.005,
                                  vad=webrtcvad.Vad(2)), senal)
    assert estado == "listo" and 6.2 < cuando < 6.6  # el pedido entero; cierra 1,5 s después de la última palabra
    antes = Frase(AjustesGrabacion(ignorar_inicio=0.25, espera_max=5, silencio_fin=0.9), ruido=0.005, vad=webrtcvad.Vad(2))
    assert _pasar(antes, senal)[1] < 4.0  # con 0,9 s se cortaba en la pausa (lo que le pasaba al usuario)


def test_descarta_lo_que_whisper_inventa_sobre_ruido():
    assert limpiar("Gracias. Gracias.") == "" and limpiar("¡Gracias!") == "" and limpiar("Mmm.") == ""
    assert limpiar("Subtítulos realizados por la comunidad de Amara.org") == ""
    assert limpiar("gracias, abre YouTube") == "gracias, abre YouTube"  # con un pedido de verdad, se queda


def test_sube_el_volumen_del_bluetooth_con_tope():
    assert abs(normalizar(np.full(100, 0.02, np.float32)).max() - 0.2) < 1e-6  # x10 como máximo
    assert abs(np.abs(normalizar(np.array([0.3, -0.5], np.float32))).max() - 0.9) < 1e-6
    assert normalizar(np.zeros(10, np.float32)).max() == 0  # silencio puro: no se toca


def test_si_gemini_falla_transcribe_whisper(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")

    def sin_internet(*_a, **_k):
        raise OSError("sin internet")

    monkeypatch.setattr(stt, "transcribir_gemini", sin_internet)
    t = Transcriptor(motor="gemini")
    t.avisar = lambda _texto: None
    t._modelo = SimpleNamespace(transcribe=lambda *_a, **_k: ([SimpleNamespace(text="abre youtube")], None))
    assert t.transcribir(np.zeros(SR, np.float32)) == "abre youtube" and t.uso.startswith("whisper")
    monkeypatch.setattr(stt, "transcribir_gemini", lambda *_a, **_k: "Abre YouTube.")
    assert t.transcribir(np.zeros(SR, np.float32)) == "Abre YouTube." and t.uso == "gemini-3.1-flash-lite"


def test_si_el_gemini_elegido_esta_saturado_prueba_otro(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    intentos = []

    def gemini(_audio, _clave, modelo):
        intentos.append(modelo)
        if modelo == "gemini-3.8-flash":
            raise OSError("HTTP Error 503: high demand")
        return "Cierra la pestaña de YouTube."

    monkeypatch.setattr(stt, "transcribir_gemini", gemini)
    t = Transcriptor(motor="gemini", modelo_gemini="gemini-3.8-flash")
    assert t.transcribir(np.zeros(SR, np.float32)) == "Cierra la pestaña de YouTube."
    assert intentos == ["gemini-3.8-flash", stt.RESPALDO_GEMINI[0]] and t.uso == stt.RESPALDO_GEMINI[0]


def test_con_audio_de_telefono_y_google_caido_no_inventa_con_whisper(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")

    def caido(*_a, **_k):
        raise OSError("HTTP Error 503")

    monkeypatch.setattr(stt, "transcribir_gemini", caido)
    t = Transcriptor(motor="gemini")
    t.avisar = lambda _texto: None
    t._modelo = SimpleNamespace(transcribe=lambda *_a, **_k: ([SimpleNamespace(text="Crea unilasso y unilasso")], None))
    rng = np.random.default_rng(0)
    ancha = rng.standard_normal(SR).astype(np.float32) * 0.1  # ruido blanco: tiene agudos
    espectro = np.fft.rfft(ancha)
    espectro[np.fft.rfftfreq(SR, 1 / SR) > 3400] = 0
    telefono = np.fft.irfft(espectro, SR).astype(np.float32)  # lo mismo cortado como el Bluetooth
    assert stt.banda_angosta(telefono) and not stt.banda_angosta(ancha)
    assert t.transcribir(telefono) == ""  # mejor "repite" que ejecutar lo que inventó Whisper
    assert t.transcribir(ancha) == "Crea unilasso y unilasso"  # con buen micrófono, Whisper sí sirve de respaldo


def test_empieza_por_el_gemini_que_funciono_la_ultima_vez(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    intentos = []

    def gemini(_audio, _clave, modelo):
        intentos.append(modelo)
        if modelo == "gemini-3.8-flash":
            raise OSError("HTTP Error 503")
        return "hola"

    monkeypatch.setattr(stt, "transcribir_gemini", gemini)
    t = Transcriptor(motor="gemini", modelo_gemini="gemini-3.8-flash")
    t.transcribir(np.zeros(SR, np.float32))
    intentos.clear()
    t.transcribir(np.zeros(SR, np.float32))
    assert intentos == [stt.RESPALDO_GEMINI[0]]  # ya no pierde tiempo en el saturado


def test_si_un_gemini_oye_vacio_con_audio_claro_prueba_el_siguiente(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(stt, "transcribir_gemini", lambda _a, _c, m: "" if m == "gemini-3.1-flash-lite" else "Axi, abre Steam")
    t = Transcriptor(motor="gemini", modelo_gemini="gemini-3.1-flash-lite")
    voz = np.full(SR, 0.2, np.float32)
    assert t.transcribir(voz) == "Axi, abre Steam" and t.uso == stt.RESPALDO_GEMINI[0]


def test_guarda_solo_las_ultimas_grabaciones(tmp_path):
    for _ in range(5):
        guardar_wav(np.zeros(1600, np.float32), tmp_path, maximo=3)
    assert len(list(tmp_path.glob("*.wav"))) == 3
