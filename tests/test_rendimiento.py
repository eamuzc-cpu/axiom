"""Rendimiento: un solo hilo para las fuentes de las tarjetas, caché en disco, pausa en modo ahorro, costo por fuente
y Whisper que carga al usar el micrófono y se suelta sin uso."""
import json
import threading
import time
import urllib.error
from types import SimpleNamespace

import pytest

from axiom.hud import clima_datos, datos
from axiom.hud.datos import CACHE_MAX_S, Fuentes
from axiom.rendimiento import Estadisticas, resumen
from axiom.voz.stt import Transcriptor
from tests.test_correo_clima import _wttr


class Reloj:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def _fuentes(tmp_path=None, ahorro=lambda: False, **kw):
    reloj, leidas, publicadas = Reloj(), [], []

    def fuente(nombre, falla=False):
        def leer():
            leidas.append(nombre)
            if falla:
                raise OSError("sin red")
            return {"dato": nombre}
        return leer

    f = Fuentes(lambda n, v: publicadas.append((n, v)), cache=tmp_path / "cache.json" if tmp_path else None,
                ahorro=ahorro, reloj=reloj, costos=Estadisticas(), **kw)
    f.fuentes = {"pc": (fuente("pc"), 3), "musica": (fuente("musica"), 3), "clima": (fuente("clima"), 900),
                 "noticias": (fuente("noticias", falla=True), 1800)}
    f._proxima = dict.fromkeys(f.fuentes, 0.0)
    return f, reloj, leidas, publicadas


def test_las_rapidas_solo_se_leen_con_las_tarjetas_a_la_vista():
    f, reloj, leidas, _ = _fuentes()
    espera = f.paso()
    assert leidas == ["clima", "noticias"]  # PC y música no: nadie las mira
    assert espera == 60  # noticias falló: reintenta en 60 s; clima en 900
    leidas.clear()
    f.poner_visibles(True)
    assert f.paso() == 3 and leidas == ["pc", "musica"]
    reloj.t += 3
    leidas.clear()
    f.paso()
    assert leidas == ["pc", "musica"]


def test_preguntar_lee_ya_aunque_esten_ocultas_pero_no_repite_lo_lento_que_esta_fresco():
    f, reloj, leidas, _ = _fuentes()
    f.paso()
    leidas.clear()
    reloj.t += 10
    f.refrescar({"pc", "clima", "hora"})  # "hora" no es una fuente: se ignora
    f.paso()
    assert leidas == ["pc"]  # el clima de hace 10 s sirve


def test_en_modo_ahorro_nada_se_lee_solo_pero_lo_que_preguntas_si():
    f, reloj, leidas, _ = _fuentes(ahorro=lambda: True)
    f.poner_visibles(True)
    assert f.paso() == 60 and leidas == []
    f.refrescar({"pc", "clima"})
    f.paso()
    assert leidas == ["pc", "clima"]


def test_las_apagadas_nunca_se_leen():
    f, _, leidas, _ = _fuentes(apagadas={"clima", "pc"})
    f.poner_visibles(True)
    f.refrescar({"pc"})
    f.paso()
    assert "clima" not in leidas and "pc" not in leidas and "musica" in leidas


def test_lo_lento_queda_en_disco_y_al_arrancar_se_publica_sin_pedirlo_de_nuevo(tmp_path):
    f, reloj, leidas, _ = _fuentes(tmp_path)
    f.paso()
    guardado = json.loads((tmp_path / "cache.json").read_text(encoding="utf-8"))
    assert set(guardado) == {"clima"} and guardado["clima"]["valor"] == {"dato": "clima"}  # noticias falló: no se guarda

    otra, reloj2, leidas2, publicadas2 = _fuentes(tmp_path)
    reloj2.t = reloj.t + 600  # 10 min después, sin red
    otra.desde_cache()
    assert publicadas2 == [("clima", {"dato": "clima"})]
    otra.paso()
    assert "clima" not in leidas2  # vence a los 15 min de haberlo traído
    reloj2.t += 301
    otra.paso()
    assert "clima" in leidas2


def test_un_cache_viejo_o_roto_no_se_usa(tmp_path):
    (tmp_path / "cache.json").write_text(json.dumps({"clima": {"valor": 1, "t": 1_000_000.0 - CACHE_MAX_S - 1},
                                                     "noticias": {"t": "basura"}}), encoding="utf-8")
    f, _, _, publicadas = _fuentes(tmp_path)
    f.desde_cache()
    assert publicadas == []
    (tmp_path / "cache.json").write_text("{roto", encoding="utf-8")
    f.desde_cache()
    assert publicadas == []


def test_el_hilo_unico_lee_y_se_detiene():
    f, _, leidas, _ = _fuentes()
    f.iniciar()
    for _ in range(100):
        if "clima" in leidas:
            break
        time.sleep(0.01)
    f.detener()
    assert "clima" in leidas


def test_estadisticas_cuentan_tiempo_cpu_y_fallas():
    e = Estadisticas()
    assert e.medir("a", lambda: sum(range(20000))) > 0
    with pytest.raises(ValueError):
        e.medir("b", lambda: int("x"))
    foto = e.foto()
    assert foto["a"].veces == 1 and foto["a"].errores == 0 and foto["a"].ms_total >= 0
    assert foto["b"].errores == 1
    foto["a"].cpu_ms_total, foto["b"].cpu_ms_total = 5, 50
    filas = resumen(foto, 120)
    assert [n for n, _ in filas] == ["b", "a"] and "25.0 ms/min" in filas[0][1] and "1 fallas" in filas[0][1]


def test_la_ventana_del_clima_sin_red_muestra_lo_ultimo_guardado(tmp_path, monkeypatch):
    cache = tmp_path / "clima.json"
    monkeypatch.setattr(datos, "_pedir", lambda url, segundos=10: _wttr().encode())
    assert clima_datos.traer_pronostico("Santiago", cache).guardado is None and cache.exists()

    def sin_red(url, segundos=10):
        raise urllib.error.URLError("sin red")

    monkeypatch.setattr(datos, "_pedir", sin_red)
    sin_conexion = clima_datos.traer_pronostico("Santiago", cache)
    assert sin_conexion.guardado is not None and sin_conexion.temp == 18
    with pytest.raises(urllib.error.URLError):
        clima_datos.traer_pronostico("Valparaíso", cache)  # lo guardado es de otra ciudad


@pytest.mark.parametrize("motor, carga", [("local", True), ("local-corregido", True), ("gemma-audio", False)])
def test_whisper_carga_al_usar_el_microfono_y_solo_si_transcribe_el(motor, carga, monkeypatch):
    t = Transcriptor(motor=motor)
    cargas = []
    monkeypatch.setattr(t, "_cargar", lambda: cargas.append(1))
    monkeypatch.setattr(t, "precargar_gemma", lambda: None)
    t.precargar()
    assert cargas == []  # al arrancar no ocupa VRAM
    t.preparar()
    if t._hilo:
        t._hilo.join(2)
    assert cargas == ([1] if carga else [])


def test_gemini_sin_clave_usa_whisper(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert Transcriptor(motor="gemini").usa_whisper()
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert not Transcriptor(motor="gemini").usa_whisper()


def test_regla_de_la_vram_whisper_y_gemma_se_sueltan_tras_el_plazo(monkeypatch):
    from axiom import vram

    monkeypatch.setattr(vram, "PLAZO_S", 0.15)
    t = Transcriptor(motor="local")
    t._modelo = object()
    t._liberar_whisper.usar()
    time.sleep(0.08)
    t._liberar_whisper.usar()  # se volvió a usar: el plazo corre de nuevo
    time.sleep(0.1)
    assert t._modelo is not None
    time.sleep(0.15)
    assert t._modelo is None and not t.soltar_whisper()  # suelto, y soltarlo otra vez no hace nada
    t._gemma = SimpleNamespace(_pipe=object(), _lock=threading.Lock())
    t._liberar_gemma.usar()
    time.sleep(0.3)
    assert t._gemma is None
