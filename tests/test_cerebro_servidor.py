"""Apagar y volver a levantar llama-server sin perder el chat (historial en AXIOM) y liberar la GPU antes de arrancar."""
from axiom.cerebros import openai_compat as oc
from axiom.cerebros.openai_compat import CerebroOpenAI


class _Proceso:
    pid = 4242


def _cerebro(**kw):
    return CerebroOpenAI("local", "http://127.0.0.1:8090/v1", "gemma-4-12b", "prompt", None, arranque=["x.exe"], **kw)


def test_detener_servidor_conserva_historial_y_cliente(monkeypatch):
    llamadas = []
    monkeypatch.setattr(oc.subprocess, "run", lambda *a, **k: llamadas.append(a[0]))
    c = _cerebro()
    historial = [[{"role": "user", "content": "hola"}, {"role": "assistant", "content": "hola, ¿qué tal?"}]]
    c._historial = historial
    cliente = c._cliente
    c._proceso = _Proceso()
    c._servidor_listo = True

    c.detener_servidor()

    assert llamadas == [["taskkill", "/PID", "4242", "/T", "/F"]]
    assert c._historial == historial  # el chat sigue
    assert c._cliente is cliente  # el cliente no se cierra
    assert c._servidor_listo is False and c._proceso is None  # el próximo pedido lo vuelve a levantar


def test_detener_sin_proceso_propio_no_mata_nada(monkeypatch):
    llamadas = []
    monkeypatch.setattr(oc.subprocess, "run", lambda *a, **k: llamadas.append(a))
    _cerebro().detener_servidor()
    assert llamadas == []


def _con_servidor_ocioso(monkeypatch, segundos_sin_uso, en_vuelo=0, apagar_tras=60):
    llamadas = []
    monkeypatch.setattr(oc.subprocess, "run", lambda *a, **k: llamadas.append(a[0]))
    c = _cerebro(apagar_tras_s=apagar_tras)
    c._proceso = _Proceso()
    c._servidor_listo = True
    c._en_vuelo = en_vuelo
    c._ultimo_uso = oc.time.monotonic() - segundos_sin_uso
    return c, llamadas


def test_apaga_tras_el_tiempo_sin_uso(monkeypatch):
    c, llamadas = _con_servidor_ocioso(monkeypatch, segundos_sin_uso=61)
    assert c._apagar_si_ocioso() is True  # hubo servidor que vigilar
    assert llamadas == [["taskkill", "/PID", "4242", "/T", "/F"]]
    assert c._servidor_listo is False and c._proceso is None
    assert c._apagar_si_ocioso() is False  # ya no hay nada que vigilar


def test_no_apaga_con_un_pedido_en_curso(monkeypatch):
    c, llamadas = _con_servidor_ocioso(monkeypatch, segundos_sin_uso=500, en_vuelo=1)
    c._apagar_si_ocioso()
    assert llamadas == [] and c._proceso is not None


def test_no_apaga_si_se_uso_hace_poco(monkeypatch):
    c, llamadas = _con_servidor_ocioso(monkeypatch, segundos_sin_uso=10)
    c._apagar_si_ocioso()
    assert llamadas == [] and c._proceso is not None


def test_sin_apagado_automatico_no_hay_vigilante(monkeypatch):
    monkeypatch.setattr(oc, "_responde", lambda url: True)  # ya estaba encendido
    c = _cerebro(apagar_tras_s=None)
    c._levantar()
    assert c._vigilante is None


def test_levantar_libera_la_gpu_antes_de_arrancar(monkeypatch):
    orden = []
    respuestas = iter([False, True])  # no responde al principio; luego sí
    monkeypatch.setattr(oc, "_responde", lambda url: next(respuestas))
    monkeypatch.setattr(oc, "_atar_a_axiom", lambda pid: None)

    class Popen:
        def __init__(self, *a, **k):
            orden.append("popen")
            self.pid = 1

    monkeypatch.setattr(oc.subprocess, "Popen", Popen)
    c = _cerebro(antes_de_arrancar=lambda: orden.append("soltar gpu"))

    c._levantar()

    assert orden == ["soltar gpu", "popen"]
    assert c._servidor_listo is True
