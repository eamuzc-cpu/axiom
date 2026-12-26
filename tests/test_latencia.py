"""Optimizaciones de tiempo de respuesta (Plan Maestro de Optimización, 2026-10-29): carrera de modelos cuando uno no
habla, respuesta directa de herramientas sin segunda vuelta a la nube, lecturas en paralelo, y la corrección con Gemma
que ya no espera 2 s cuando el modelo local está apagado."""
import asyncio
import socket
import time
from types import SimpleNamespace

import pytest

from axiom.cerebros.openai_compat import CerebroOpenAI, pedido_simple
from axiom.voz import correccion


def _trozo(texto=None, llamadas=None, fin=None):
    delta = SimpleNamespace(model_dump=lambda **_: {k: v for k, v in (("content", texto), ("tool_calls", llamadas))
                                                    if v is not None} | {"role": "assistant"})
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=fin)], model_extra={})


def _llamada(i, nombre, args="{}"):
    return {"index": i, "id": f"l{i}", "type": "function", "function": {"name": nombre, "arguments": args}}


def _cerebro(crear, registro, **kw):
    cerebro = CerebroOpenAI("gemini", "http://x/v1", "lento", "prompt", registro, **kw)
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    return cerebro


def test_si_el_modelo_no_habla_gana_el_de_respaldo():
    cancelados = []

    async def crear(model, stream=False, **_):
        async def flujo():
            try:
                if model == "lento":
                    await asyncio.sleep(10)
                yield _trozo(f"Hola desde {model}.")
                yield _trozo(fin="stop")
            except asyncio.CancelledError:
                cancelados.append(model)
                raise
        return flujo()

    registro = SimpleNamespace(schemas_openai=lambda _p: [])
    cerebro = _cerebro(crear, registro, modelo_respaldo=["rapido"], primer_token_s=0.2)
    inicio = time.monotonic()
    respuesta = asyncio.run(cerebro.responder("hola", en_vivo=lambda _t: None))
    assert respuesta == "Hola desde rapido." and time.monotonic() - inicio < 2
    assert cerebro.ultimo_modelo == "rapido" and cancelados == ["lento"]  # el que perdió no sigue gastando cuota


def test_sin_tope_espera_al_modelo_elegido():
    async def crear(model, stream=False, **_):
        async def flujo():
            await asyncio.sleep(0.3)
            yield _trozo(f"Soy {model}.")
        return flujo()

    cerebro = _cerebro(crear, SimpleNamespace(schemas_openai=lambda _p: []), modelo_respaldo=["rapido"])
    assert asyncio.run(cerebro.responder("hola", en_vivo=lambda _t: None)) == "Soy lento."


def test_herramienta_directa_responde_sin_volver_a_la_nube():
    vueltas = []

    async def crear(model, stream=False, **_):
        vueltas.append(1)

        async def flujo():
            yield _trozo(llamadas=[_llamada(0, "volumen", '{"porcentaje": 40}')])
            yield _trozo(fin="tool_calls")
        return flujo()

    async def ejecutar(nombre, args):
        return "Volumen en 40%."

    dicho = []
    cerebro = _cerebro(crear, SimpleNamespace(schemas_openai=lambda _p: [{}], ejecutar=ejecutar))
    assert asyncio.run(cerebro.responder("[Ahora: …]\n\npon el volumen al 40", en_vivo=dicho.append)) == "Volumen en 40%."
    assert len(vueltas) == 1 and dicho == ["Volumen en 40%."]
    assert [m["role"] for m in cerebro._historial[-1]] == ["user", "assistant", "tool", "assistant"]


def test_pedido_con_mas_de_una_cosa_sigue_con_el_modelo():
    assert pedido_simple("[Personalidad: y algo más]\n\nmándame las fotos seleccionadas")
    assert not pedido_simple("sube el volumen y abre Steam")
    assert not pedido_simple("ábrelo, después cierra Chrome")


def test_lecturas_en_paralelo_y_acciones_en_orden():
    async def crear(model, stream=False, **_):
        async def flujo():
            if not hasattr(crear, "hecho"):
                crear.hecho = True
                yield _trozo(llamadas=[_llamada(0, "clima"), _llamada(1, "agenda"), _llamada(2, "no_leidos_gmail")])
            else:
                yield _trozo("Listo el resumen.")
        return flujo()

    async def ejecutar(nombre, args):
        await asyncio.sleep(0.3)
        return f"datos de {nombre}"

    seguras = {n: SimpleNamespace(riesgo="seguro") for n in ("clima", "agenda", "no_leidos_gmail")}
    registro = SimpleNamespace(schemas_openai=lambda _p: [{}], ejecutar=ejecutar, herramientas=seguras)
    inicio = time.monotonic()
    assert asyncio.run(_cerebro(crear, registro).responder("resumen", en_vivo=lambda _t: None)) == "Listo el resumen."
    assert time.monotonic() - inicio < 0.8  # 3 x 0,3 s a la vez, no 0,9 s


def test_correccion_no_espera_si_el_modelo_local_esta_apagado(monkeypatch):
    with socket.socket() as s:  # un puerto que nadie escucha
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    monkeypatch.setattr(correccion, "URL_LOCAL", f"http://127.0.0.1:{puerto}/v1")
    inicio = time.monotonic()
    with pytest.raises(ConnectionError):
        correccion.corregir("abre el confi ui", "gemma-4-12b")
    assert time.monotonic() - inicio < 0.5  # antes: 2,75 s en cada frase dicha
