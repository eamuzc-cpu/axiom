"""Gemini insiste antes de rendirse (pedido 2026-10-30): reintenta cada modelo, después prueba los demás de la API y
solo cuando ninguno pudo el pedido pasa al cerebro de respaldo (el local)."""
import asyncio
from types import SimpleNamespace

import httpx
import pytest
from openai import AuthenticationError, BadRequestError, InternalServerError, RateLimitError

from axiom.cerebros import openai_compat
from axiom.cerebros.openai_compat import CerebroOpenAI

_PEDIDO = httpx.Request("POST", "http://x")


def _error(clase, codigo):
    return clase("falló", body=None, response=httpx.Response(codigo, request=_PEDIDO))


def _cerebro(crear, **kw):
    cerebro = CerebroOpenAI("gemini", "http://x/v1", "gemini-3.1-flash-lite", "prompt",
                            SimpleNamespace(schemas_openai=lambda _p: []), **kw)
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    return cerebro


@pytest.fixture(autouse=True)
def _rapido(monkeypatch, tmp_path):
    monkeypatch.setattr(openai_compat, "ESPERA_REINTENTO", 0)
    monkeypatch.setattr(openai_compat, "RECHAZOS", tmp_path)


def _trozo(texto=None, fin=None):
    delta = SimpleNamespace(model_dump=lambda **_: {"content": texto, "role": "assistant"} if texto else {"role": "assistant"})
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=fin)], model_extra={})


def test_reintenta_cada_modelo_y_despues_prueba_los_demas_de_la_api():
    pedidos = []
    fallas = {"gemini-3.1-flash-lite": _error(BadRequestError, 400), "gemini-3-flash-preview": _error(RateLimitError, 429)}

    async def crear(model, stream=False, **_):
        pedidos.append(model)
        if model in fallas:
            raise fallas[model]

        async def flujo():
            yield _trozo(f"Hola desde {model}.")
            yield _trozo(fin="stop")
        return flujo()

    cerebro = _cerebro(crear, modelo_respaldo=["gemini-3-flash-preview"], intentos_por_modelo=2,
                       mas_modelos=lambda: ["gemini-3.1-flash-lite", "gemini-3.8-flash"])
    assert asyncio.run(cerebro.responder("hola", en_vivo=lambda _t: None)) == "Hola desde gemini-3.8-flash."
    # el 400 se reintenta (a veces pasa al segundo intento); sin cuota (429) se pasa directo al siguiente
    assert pedidos == ["gemini-3.1-flash-lite", "gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-3.8-flash"]


def test_sin_streaming_tambien_insiste_y_al_final_se_rinde():
    pedidos = []

    async def crear(model, **_):
        pedidos.append(model)
        raise _error(InternalServerError, 503)

    cerebro = _cerebro(crear, intentos_por_modelo=2, mas_modelos=lambda: ["gemini-3.8-flash"])
    with pytest.raises(InternalServerError):  # ninguno pudo: el pedido sigue al cerebro de respaldo
        asyncio.run(cerebro.responder("hola"))
    assert pedidos == ["gemini-3.1-flash-lite"] * 2 + ["gemini-3.8-flash"] * 2


def test_una_clave_mala_no_prueba_todos_los_modelos():
    pedidos = []

    async def crear(model, stream=False, **_):
        pedidos.append(model)
        raise _error(AuthenticationError, 401)

    cerebro = _cerebro(crear, intentos_por_modelo=3, mas_modelos=lambda: ["gemini-3.8-flash", "gemini-pro-latest"])
    with pytest.raises(AuthenticationError):
        asyncio.run(cerebro.responder("hola", en_vivo=lambda _t: None))
    assert pedidos == ["gemini-3.1-flash-lite"]


def test_la_lista_de_la_api_sale_del_archivo_de_configuracion(tmp_path):
    import json

    from axiom.nucleo.cerebros import CerebrosMixin

    (tmp_path / "data").mkdir()
    lista = [{"id": i, "metodos": ["generateContent", "createCachedContent"]} for i in
             ("gemini-3.1-pro-preview", "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-2.5-flash")]
    lista.append({"id": "gemini-3.1-flash-tts", "metodos": ["generateContent", "createCachedContent"]})
    (tmp_path / "data" / "modelos_gemini.json").write_text(json.dumps(lista), encoding="utf-8")
    app = SimpleNamespace(raiz=tmp_path)
    modelos = CerebrosMixin._modelos_gemini(app, clave="")
    assert modelos == ["gemini-3.1-flash-lite", "gemini-3.8-flash", "gemini-3.1-pro-preview"]  # sin 2.5 ni la voz
