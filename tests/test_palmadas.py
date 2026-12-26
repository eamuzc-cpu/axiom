"""Señales sintéticas: palmada = ruido blanco con caída exponencial de ~12 ms."""
import numpy as np

from axiom.voz.palmadas import FRAME, SAMPLE_RATE, DetectorPalmadas

RNG = np.random.default_rng(0)


def fondo(segundos: float, nivel: float = 0.003) -> np.ndarray:
    return RNG.normal(0, nivel, int(segundos * SAMPLE_RATE)).astype(np.float32)


def palmada(amplitud: float = 0.6) -> np.ndarray:
    t = np.arange(int(0.12 * SAMPLE_RATE)) / SAMPLE_RATE
    return (RNG.normal(0, 1, t.size) * np.exp(-t / 0.012) * amplitud / 2.5).astype(np.float32)


def vocal(segundos: float = 0.4, amplitud: float = 0.5) -> np.ndarray:
    t = np.arange(int(segundos * SAMPLE_RATE)) / SAMPLE_RATE
    onda = sum(np.sin(2 * np.pi * 180 * k * t) / k for k in range(1, 5))
    envolvente = np.minimum(1, t / 0.005) * np.minimum(1, (segundos - t) / 0.05)
    return (onda * envolvente * amplitud / 2).astype(np.float32)


def golpe_grave(amplitud: float = 0.8) -> np.ndarray:
    seco = palmada(amplitud * 2)
    return np.convolve(seco, np.ones(24) / 24, mode="same").astype(np.float32)  # pasa-bajos ~600 Hz


def secuencia(*partes, en=None) -> np.ndarray:
    """partes: arrays, o (segundo, array) para colocar un sonido sobre el fondo."""
    audio = fondo(en or 3.0)
    for segundo, sonido in partes:
        i = int(segundo * SAMPLE_RATE)
        audio[i : i + sonido.size] += sonido[: audio.size - i]
    return audio


def disparos(audio: np.ndarray) -> list[float]:
    detector = DetectorPalmadas()
    tiempos = []
    for n in range(audio.size // FRAME):
        if detector.procesar(audio[n * FRAME : (n + 1) * FRAME]):
            tiempos.append(n * FRAME / SAMPLE_RATE)
    return tiempos


def test_doble_palmada_dispara_una_vez_poco_despues_de_la_segunda():
    tiempos = disparos(secuencia((1.0, palmada()), (1.3, palmada())))
    assert len(tiempos) == 1
    assert 1.6 <= tiempos[0] <= 1.8


def test_palmada_sola_no_dispara():
    assert disparos(secuencia((1.0, palmada()))) == []


def test_triple_palmada_no_dispara():
    assert disparos(secuencia((1.0, palmada()), (1.3, palmada()), (1.6, palmada()))) == []


def test_aplausos_no_disparan_ni_al_terminar():
    golpes = [(1.0 + 0.25 * k, palmada()) for k in range(6)]
    assert disparos(secuencia(*golpes, en=4.0)) == []


def test_palmadas_muy_separadas_no_disparan():
    assert disparos(secuencia((0.5, palmada()), (1.9, palmada()))) == []


def test_voz_no_dispara():
    assert disparos(secuencia((0.5, vocal()), (1.0, vocal()), (1.5, vocal()))) == []


def test_golpes_graves_no_disparan():
    assert disparos(secuencia((1.0, golpe_grave()), (1.3, golpe_grave()))) == []


def test_palmadas_debiles_no_disparan():
    assert disparos(secuencia((1.0, palmada(0.1)), (1.3, palmada(0.1)))) == []


def test_dos_dobles_palmadas_separadas_disparan_dos_veces():
    audio = secuencia((0.5, palmada()), (0.8, palmada()), (2.5, palmada()), (2.8, palmada()), en=4.0)
    assert len(disparos(audio)) == 2


def test_doble_palmada_con_fondo_ruidoso_dispara():
    audio = secuencia((1.0, palmada()), (1.3, palmada()))
    audio += fondo(3.0, 0.02)
    assert len(disparos(audio)) == 1
