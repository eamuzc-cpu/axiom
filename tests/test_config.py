import asyncio
from types import SimpleNamespace

import yaml

from axiom import config
from axiom.cerebros.openai_compat import CerebroOpenAI
from axiom.voz.microfono import resolver


def test_ajustes_mandan_y_guardan_solo_lo_distinto(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "axiom.yaml").write_text(
        "cerebro: claude\nvoz:\n  microfono: null\n  stt: {modelo: small, dispositivo: cpu}\n", encoding="utf-8")
    config.guardar_ajustes(tmp_path, {"voz.microfono": "SLEVE", "voz.stt.modelo": "small", "cerebro": "claude"})
    guardado = yaml.safe_load((tmp_path / "config" / "ajustes.yaml").read_text(encoding="utf-8"))
    assert guardado == {"voz": {"microfono": "SLEVE"}}  # lo igual a axiom.yaml no se guarda
    cfg = config.cargar(tmp_path)
    assert cfg["voz"]["microfono"] == "SLEVE" and cfg["voz"]["stt"] == {"modelo": "small", "dispositivo": "cpu"}
    config.guardar_ajustes(tmp_path, {"voz.microfono": None})  # volver al valor por defecto lo borra
    assert yaml.safe_load((tmp_path / "config" / "ajustes.yaml").read_text(encoding="utf-8")) == {}


def test_microfono_por_nombre_prefiere_wasapi_y_nombre_exacto():
    d = lambda nombre, api: {"name": nombre, "hostapi": api, "max_input_channels": 1}  # noqa: E731
    equipos = [d("Auriculares con micrófono (SLEV", 0), d("Auriculares con micrófono (SLEVE PULSE ANC)", 1),
               {"name": "Parlantes", "hostapi": 2, "max_input_channels": 0},
               d("Auriculares con micrófono (SLEVE PULSE ANC)", 2), d("Micrófono (GENERAL WEBCAM)", 2)]
    assert resolver("Auriculares con micrófono (SLEVE PULSE ANC)", equipos, wasapi=2) == 3
    assert resolver("sleve", equipos, wasapi=2) == 3  # parte del nombre: sin el error "Multiple devices"
    assert resolver("webcam", equipos, wasapi=2) == 4
    assert resolver("no existe", equipos, wasapi=2) is None and resolver(None) is None and resolver(7) == 7
    equipos.append(d("Auriculares con micrófono (@System32\\drivers\\bthhfenum.sys;(SLEVE PULSE ANC))", 3))
    assert resolver("SLEVE PULSE", equipos[-1:], wasapi=2, ks=3) is None  # solo WDM-KS: mejor el de Windows


def test_confirmar_funciona_aunque_no_haya_parlantes():
    from axiom.confirmador import Confirmador

    eventos = []
    bus = SimpleNamespace(emitir=lambda tipo, **_: eventos.append(tipo))

    def decir(_texto):
        raise RuntimeError("Error opening OutputStream: Invalid device")

    c = Confirmador(bus, SimpleNamespace(decir=decir))

    async def flujo():
        tarea = asyncio.create_task(c.pedir("powershell(...)", "powershell"))
        while not c.esperando:
            await asyncio.sleep(0.01)
        assert c.responder("sí")  # el botón Sí contesta esta confirmación
        return await tarea

    assert asyncio.run(flujo()) is True
    assert "confirmado" in eventos and not c.esperando  # la tarjeta se esconde; nada queda colgado
    assert c.responder("sí") is False  # un Sí sin nada pendiente no se usa (la app no lo encola)


def test_decir_listo_sin_usar_herramientas_obliga_a_hacerlo():
    respuestas = iter(["Ya está reproduciendo Thriller.", "No pude: no tengo cómo reproducir eso."])
    vistos = []

    async def crear(messages, **_):
        vistos.append(messages[-1]["content"])
        mensaje = SimpleNamespace(tool_calls=None, content=next(respuestas))
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])

    registro = SimpleNamespace(schemas_openai=lambda _p: [{"type": "function"}])
    cerebro = CerebroOpenAI("local", "http://x/v1", "m", "prompt", registro)
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    assert asyncio.run(cerebro.responder("pon Thriller")) == "No pude: no tengo cómo reproducir eso."
    assert "NO pasó" in vistos[1]  # la segunda vuelta lleva el aviso


def test_gemini_saturado_prueba_los_modelos_de_respaldo():
    import httpx
    from openai import InternalServerError

    usados = []

    async def crear(model, **_):
        usados.append(model)
        if model != "gemini-3.1-flash-lite":
            respuesta = httpx.Response(503, request=httpx.Request("POST", "http://x"))
            raise InternalServerError("high demand", response=respuesta, body=None)
        mensaje = SimpleNamespace(tool_calls=None, content="Son las 23:10.")
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="stop")])

    registro = SimpleNamespace(schemas_openai=lambda _p: [])
    cerebro = CerebroOpenAI("gemini", "http://x/v1", "gemini-3.8-flash", "prompt", registro,
                            modelo_respaldo=["gemini-3.5-flash", "gemini-3.1-flash-lite"])
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    assert asyncio.run(cerebro.responder("¿qué hora es?")) == "Son las 23:10."
    assert usados == ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.1-flash-lite"]
    assert cerebro.ultimo_modelo == "gemini-3.1-flash-lite"


def test_un_no_del_usuario_cierra_el_pedido_sin_reintentar():
    llamadas = []
    llamada = SimpleNamespace(id="1", function=SimpleNamespace(name="powershell", arguments="{}"))
    mensaje = SimpleNamespace(tool_calls=[llamada], content=None, model_dump=lambda **_: {"role": "assistant"})

    async def crear(**_):
        llamadas.append(1)
        return SimpleNamespace(choices=[SimpleNamespace(message=mensaje, finish_reason="tool_calls")])

    async def ejecutar(nombre, args):
        return "Acción no ejecutada: el usuario no confirmó."

    registro = SimpleNamespace(schemas_openai=lambda _p: [], ejecutar=ejecutar)
    cerebro = CerebroOpenAI("local", "http://x/v1", "m", "prompt", registro)
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    assert asyncio.run(cerebro.responder("borra todo")) == "Ok, no lo hice (el usuario no confirmó)."
    assert len(llamadas) == 1  # antes: 6 reintentos de lo mismo
