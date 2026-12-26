"""Streaming de punta a punta: lo visible, las frases que se dicen, el armado de la respuesta desde los trozos del
stream (con llamadas a herramientas), y procesar con orden rápida, respaldo sin repetir acciones y cancelación."""
import asyncio
from types import SimpleNamespace

from axiom.cerebros.openai_compat import CerebroOpenAI, _juntar
from axiom.en_vivo import Cortador, visible
from axiom.nucleo.conversacion import ConversacionMixin
from axiom.rapido import Llamada
from axiom.secretos import OCULTO, ocultar, ruta_sensible


def test_visible_esconde_razonamiento_y_tono_aun_a_medio_llegar():
    assert visible("<think>pienso</think>Hola") == "Hola"
    assert visible("Hola <think>todavía pienso") == "Hola "
    assert visible("Listo. [tono: alegre]") == "Listo. "
    assert visible("Listo. [to") == "Listo. " and visible("Listo. [1]") == "Listo. [1]"


def test_el_cortador_entrega_frases_completas_y_el_codigo_como_aviso():
    c = Cortador()
    assert c.agregar("Hola, soy Ax") == ""
    assert c.agregar("i. Te cuento algo") == "Hola, soy Axi."
    assert c.agregar(":\n```py\nprint(1.5)\n") == "Te cuento algo:"
    assert " ".join(c.agregar("```\nEso es todo. [tono: ale").split()) == "(código en pantalla). Eso es todo."
    assert c.agregar("gre]") == ""
    assert c.agregar(" Chao") == "" and c.terminar() == "Chao"  # el [tono: …] nunca se dice


def test_juntar_trozos_de_llamadas_a_herramientas():
    llamada: dict = {}
    _juntar(llamada, {"id": "a1", "type": "function", "function": {"name": "abrir", "arguments": '{"obj'}})
    _juntar(llamada, {"function": {"arguments": 'etivo": "Steam"}'}, "extra_content": {"google": {"firma": "x"}}})
    assert llamada == {"id": "a1", "type": "function", "function": {"name": "abrir", "arguments": '{"objetivo": "Steam"}'},
                       "extra_content": {"google": {"firma": "x"}}}


def _trozo(contenido=None, llamadas=None, fin=None):
    delta = SimpleNamespace(model_dump=lambda **_: {k: v for k, v in (("content", contenido), ("tool_calls", llamadas))
                                                    if v is not None} | {"role": "assistant"})
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=fin)], model_extra={})


def test_cerebro_en_vivo_escribe_trozos_ejecuta_herramientas_y_responde():
    vueltas = iter([
        [_trozo(llamadas=[{"index": 0, "id": "l1", "type": "function", "function": {"name": "fecha_hora", "arguments": ""}}]),
         _trozo(fin="tool_calls")],
        [_trozo("Son las "), _trozo("14:05. [tono: neutro]"), _trozo(fin="stop")],
    ])

    async def crear(model, stream=False, **_):
        assert stream

        async def flujo():
            for t in next(vueltas):
                yield t
        return flujo()

    ejecutadas = []

    async def ejecutar(nombre, args):
        ejecutadas.append((nombre, args))
        return "martes 27, 14:05"

    registro = SimpleNamespace(schemas_openai=lambda _p: [{"type": "function"}], ejecutar=ejecutar)
    cerebro = CerebroOpenAI("gemini", "http://x/v1", "m", "prompt", registro)
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    trozos = []
    respuesta = asyncio.run(cerebro.responder("¿qué hora es?", en_vivo=trozos.append))
    assert respuesta == "Son las 14:05. [tono: neutro]" and trozos == ["Son las ", "14:05. [tono: neutro]"]
    assert ejecutadas == [("fecha_hora", "")]


def test_varias_llamadas_de_gemini_con_el_mismo_index_no_se_funden():
    """30-31/10: Gemini manda cada llamada entera con index 0; se fundían en una («{"a":1}{"b":2}», nombre de la
    última), la herramienta fallaba y el viaje de vuelta daba 400 con los 13 modelos."""
    def llamada(id_, args):
        return [{"index": 0, "id": id_, "type": "function", "function": {"name": "mostrar_ventana", "arguments": args}}]

    vueltas = iter([
        [_trozo(llamadas=llamada("c1", '{"ventana":"clima","cerrar":true}')),
         _trozo(llamadas=llamada("c2", '{"ventana":"noticias","cerrar":true}')), _trozo(fin="tool_calls")],
        [_trozo("Cerré las dos."), _trozo(fin="stop")],
    ])
    enviados = []

    async def crear(model, stream=False, **kw):
        enviados.append(kw["messages"])

        async def flujo():
            for t in next(vueltas):
                yield t
        return flujo()

    ejecutadas = []

    async def ejecutar(nombre, args):
        ejecutadas.append((nombre, args))
        return "ok"

    registro = SimpleNamespace(schemas_openai=lambda _p: [{"type": "function"}], ejecutar=ejecutar)
    cerebro = CerebroOpenAI("gemini", "http://x/v1", "m", "prompt", registro)
    cerebro._cliente = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=crear)))
    assert asyncio.run(cerebro.responder("cierra el clima y las noticias", en_vivo=lambda _t: None)) == "Cerré las dos."
    assert ejecutadas == [("mostrar_ventana", '{"ventana":"clima","cerrar":true}'),
                          ("mostrar_ventana", '{"ventana":"noticias","cerrar":true}')]
    vuelta = enviados[1]
    assert [ll["id"] for ll in vuelta[-3]["tool_calls"]] == ["c1", "c2"]
    assert [m["tool_call_id"] for m in vuelta[-2:]] == ["c1", "c2"]


def test_secretos_se_ocultan_y_las_rutas_de_claves_se_reconocen():
    texto = ocultar("GEMINI_API_KEY=AIzaSyA1234567890abcdefghijklmnopqrstuv y ghp_" + "a" * 36 + " password: hunter2222")
    assert "AIza" not in texto and "ghp_" not in texto and "hunter" not in texto and texto.count(OCULTO) == 3
    assert ocultar("hola, nada secreto") == "hola, nada secreto"
    for ruta in ("C:/x/.env", "~/.ssh/id_rsa", "llave.pem", "config/google_client_secret.json", "data/google_token.json"):
        assert ruta_sensible(ruta), ruta
    for ruta in ("C:/x/informe.md", "notas/envases.txt", "~/Documents/ensayo.docx"):
        assert not ruta_sensible(ruta), ruta


class _Bus:
    def __init__(self):
        self.eventos = []

    def emitir(self, tipo, **datos):
        self.eventos.append((tipo, datos))


class _Registro:
    def __init__(self, resultados):
        self.resultados, self.llamadas, self.ejecutadas, self.origen = resultados, [], [], "local"

    async def ejecutar(self, nombre, args, via=""):
        self.llamadas.append((nombre, args, via))
        return self.resultados.get(nombre, "ok")


class _Nucleo(ConversacionMixin):
    """Lo mínimo de Axiom para procesar: sin voz, sin personalidad, cerebros falsos."""

    def __init__(self, cerebros: dict, resultados: dict | None = None):
        self.bus, self.registro = _Bus(), _Registro(resultados or {})
        self.cfg, self.voz, self.activo, self._dictando = {"respaldo": ["local"]}, None, "gemini", False
        self.adjuntos = SimpleNamespace(preparar=self._igual, de_telegram=lambda texto: [], pendientes=[])
        self.portapapeles = SimpleNamespace(ultimo=lambda: "")
        self._cerebros_falsos, self._sesion, self._visto, self.descartados = cerebros, [], {}, []

    async def _igual(self, texto, cerebro):
        return texto

    def _comando_personalidad(self, texto):
        return None

    def _cerebro(self, nombre):
        return self._cerebros_falsos[nombre]

    async def _descartar(self, nombre):
        self.descartados.append(nombre)

    def _con_contexto(self, cerebro, texto, pedido=None):
        return pedido or texto

    async def _decir(self, texto, origen):
        pass


def test_orden_rapida_sin_cerebro_y_si_falla_sigue_al_cerebro():
    class Cerebro:
        def __init__(self):
            self.pedidos = []

        async def responder(self, texto, en_vivo=None):
            self.pedidos.append(texto)
            return "Abrí la app."

    gemini = Cerebro()
    n = _Nucleo({"gemini": gemini}, {"volumen": "Volumen en 40%.", "abrir": "No encontré 'Xyz': no es un programa."})
    assert asyncio.run(n.procesar("sube el volumen")) == "Volumen en 40%." and gemini.pedidos == []
    assert n.registro.llamadas == [("volumen", {"cambio": 10}, "rapido")]
    respuesta = [d for t, d in n.bus.eventos if t == "respuesta"][-1]
    assert respuesta.get("rapido") and respuesta["segundos"] < 1
    assert asyncio.run(n.procesar("abre Xyz")) == "Abrí la app." and gemini.pedidos == ["abre Xyz"]  # al cerebro


def test_el_respaldo_sabe_lo_que_hizo_el_cerebro_que_fallo():
    class Falla:
        async def responder(self, texto, en_vivo=None):
            n.registro.ejecutadas.append("escribir_archivo({ruta: nota.md}) -> Guardado")
            en_vivo("Voy a")
            raise RuntimeError("503")

    class Bien:
        async def responder(self, texto, en_vivo=None):
            self.texto = texto
            return "Listo."

    bien = Bien()
    n = _Nucleo({"gemini": Falla(), "local": bien})
    assert asyncio.run(n.procesar("explícame algo largo que requiere pensar bastante en serio")) == "Listo."
    assert "NO lo repitas" in bien.texto and "escribir_archivo" in bien.texto
    deltas = [d["texto"] for t, d in n.bus.eventos if t == "delta"]
    assert deltas == ["Voy a", None]  # lo que alcanzó a escribir el que falló se borra
    assert n.descartados == ["gemini"]


def test_cancelar_un_pedido_en_curso():
    from axiom.app import Axiom

    class Lento:
        async def responder(self, texto, en_vivo=None):
            await asyncio.sleep(30)

    async def correr():
        n = _Nucleo({"gemini": Lento(), "local": Lento()})
        n.cola, n.bitacora, n._en_curso, n.stt = asyncio.Queue(), None, None, None
        n.iniciar_servicios = n.cerrar_servicios = lambda: asyncio.sleep(0)
        futuro = asyncio.get_running_loop().create_future()
        await n.cola.put(("piensa algo muy largo y difícil por favor ahora mismo", "local", futuro))
        bucle = asyncio.create_task(Axiom.correr(n, teclado=False))
        await asyncio.sleep(0.05)
        assert Axiom.cancelar(n) is True
        respuesta = await asyncio.wait_for(futuro, 2)
        await n.cola.put((None, None, None))
        await bucle
        return respuesta, n

    respuesta, n = asyncio.run(correr())
    assert respuesta == "Cancelado." and ("fase", {"valor": "reposo"}) in n.bus.eventos


def test_llamada_rapida_con_respuesta_propia():
    async def probar():
        n = _Nucleo({}, {"pestana": "Listo: siguiente."})
        return await n._orden_rapida(Llamada("pestana", {"accion": "siguiente"}, "Listo."))

    assert asyncio.run(probar()) == "Listo."
