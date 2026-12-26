"""Claude Code desde AXIOM: ganchos en settings.json, eventos -> estado y avisos, transcript -> progreso y errores,
escribirle (sin consola real: terminal se reemplaza) y las frases «dile a Claude que…»."""
import importlib.util
import io
import json
import time

import pytest

from axiom import claude_code as cc_mod
from axiom import terminal
from axiom.claude_code import ClaudeCode, describir, leer_transcript, pedido_para_claude

SID = "aaaa-1111"


# ---------- ganchos ----------

def test_instalar_respeta_los_demas_ganchos_y_desinstalar_solo_quita_los_de_axiom(tmp_path):
    ajustes = tmp_path / "settings.json"
    otro = {"hooks": [{"type": "command", "command": "otro.exe"}]}
    ajustes.write_text(json.dumps({"model": "opus", "hooks": {"Stop": [otro]}}), encoding="utf-8")
    cc_mod.instalar_ganchos(ajustes)
    cc_mod.instalar_ganchos(ajustes)  # dos veces = una
    datos = json.loads(ajustes.read_text(encoding="utf-8"))
    assert datos["model"] == "opus" and datos["hooks"]["Stop"][0] == otro
    assert all(sum(cc_mod._es_nuestro(g) for g in datos["hooks"][e]) == 1 for e in cc_mod.EVENTOS_GANCHO)
    gancho = datos["hooks"]["Stop"][1]["hooks"][0]
    assert gancho["args"][0].endswith("tools/claude_hook.py") and '"' not in gancho["command"]  # sin shell ni comillas
    assert cc_mod.ganchos_instalados(ajustes) and (tmp_path / "settings.json.antes-de-axiom").exists()
    cc_mod.desinstalar_ganchos(ajustes)
    datos = json.loads(ajustes.read_text(encoding="utf-8"))
    assert datos["hooks"] == {"Stop": [otro]} and not cc_mod.ganchos_instalados(ajustes)


def test_el_gancho_anota_el_evento_y_nunca_imprime(tmp_path, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("claude_hook", cc_mod.GANCHO)
    gancho = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gancho)
    monkeypatch.setattr(gancho, "EVENTOS", tmp_path / "eventos.jsonl")
    entrada = {"hook_event_name": "UserPromptSubmit", "session_id": SID, "cwd": "C:/x/proyecto", "prompt": "hola ñandú",
               "transcript_path": "t.jsonl", "otro_campo": "no se guarda"}
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps(entrada).encode("utf-8")), encoding="utf-8"))
    gancho.main()
    evento = json.loads((tmp_path / "eventos.jsonl").read_text(encoding="utf-8"))
    assert evento["prompt"] == "hola ñandú" and evento["session_id"] == SID and "otro_campo" not in evento
    assert "hora" in evento and capsys.readouterr().out == ""


# ---------- eventos -> estado y avisos ----------

class _Telegram:
    def __init__(self):
        self.avisos = []

    def __call__(self, texto, botones=None, frase="", ventana=None):
        self.avisos.append((texto, botones, frase))
        return [100 + len(self.avisos)]


def _cc(tmp_path, inactivo=9999, procesos=None, **extra):
    tg = _Telegram()
    cc = ClaudeCode(avisar=tg, eventos=tmp_path / "eventos.jsonl", procesos=lambda: procesos or {},
                    inactivo=lambda: inactivo, ganchos=lambda: True, ventana=lambda pid: None,
                    frase=lambda categoria, **d: f"[{categoria}]", **extra)
    cc._inicio = 0  # todos los eventos de la prueba son «nuevos»
    return cc, tg


def _ev(nombre, **campos):
    return {"hook_event_name": nombre, "session_id": SID, "cwd": "C:/x/axiom2", "pid": 42, "hora": time.time(), **campos}


def test_termino_avisa_por_telegram_solo_si_estas_lejos(tmp_path):
    cc, tg = _cc(tmp_path, inactivo=10)  # estás frente al PC
    cc.evento(_ev("UserPromptSubmit", prompt="corre los tests"))
    assert cc.sesiones[SID].estado == "trabajando"
    cc.evento(_ev("Stop", last_assistant_message="Todo verde."))
    assert cc.sesiones[SID].estado == "lista" and tg.avisos == []
    lejos, tg2 = _cc(tmp_path, inactivo=600)
    lejos.evento(_ev("UserPromptSubmit", prompt="corre los tests"))
    lejos.evento(_ev("Stop", last_assistant_message="Todo verde."))
    texto, botones, frase = tg2.avisos[0]
    assert texto.startswith("✅ Claude Code terminó · axiom2") and "Todo verde." in texto and "corre los tests" in texto
    assert frase == "[aviso_claude_termino]" and botones[0][0][1] == f"cc:ver:{SID}"
    assert lejos.sesion_de_mensaje(101) == SID  # responder a ese mensaje = seguir con esa sesión


def test_el_modo_centinela_o_siempre_avisan_aunque_estes_al_frente(tmp_path):
    cc, tg = _cc(tmp_path, inactivo=0)
    cc.centinela = lambda: True
    cc.evento(_ev("Stop", last_assistant_message="ok"))
    nunca, tg2 = _cc(tmp_path, inactivo=9999, ajustes=lambda: {"avisar": "nunca"})
    nunca.evento(_ev("Stop", last_assistant_message="ok"))
    assert len(tg.avisos) == 1 and tg2.avisos == []


def test_vigilar_claude_desde_el_modo_vigia_avisa_por_telegram_una_vez(tmp_path):
    """29-31/10: «vigila la sesión de cloud» buscaba un programa llamado «Claude Code» y AXIOM decía que no había."""
    from axiom.vigia import Vigia

    vacio, _ = _cc(tmp_path)
    assert Vigia(tmp_path / "v0.json", claude=vacio, fuentes=lambda: []).vigilar("Claude Code") == \
        "No hay ninguna sesión de Claude Code abierta."
    cc, tg = _cc(tmp_path, inactivo=10, procesos={42: "C:/x/axiom2"})  # estás frente al PC
    v = Vigia(tmp_path / "vigia.json", claude=cc, fuentes=lambda: [])
    assert "no tiene los ganchos" in v.vigilar("Claude Code")  # abierta, pero todavía sin eventos de los ganchos
    assert "No encontré" in v.vigilar("programa-que-no-existe-xyz")  # lo demás sigue como programa
    cc.evento(_ev("UserPromptSubmit", prompt="baja el modelo"))
    assert v.vigilar("la sesión de cloud").startswith("Vigilo Claude Code en axiom2 (⏳ axiom2 · trabajando")
    assert v.vigilar("axiom2").startswith("Vigilo Claude Code en axiom2")  # por su carpeta, sin decir «Claude»
    cc.evento(_ev("Stop", last_assistant_message="Descarga lista."))
    assert len(tg.avisos) == 1 and "Descarga lista." in tg.avisos[0][0]
    cc.evento(_ev("UserPromptSubmit", prompt="otra cosa"))
    cc.evento(_ev("Stop", last_assistant_message="ok"))
    assert len(tg.avisos) == 1  # ya avisó lo que pediste: lo siguiente vuelve a la regla de siempre


def test_lo_viejo_no_avisa_y_la_espera_de_mensaje_no_es_un_permiso(tmp_path):
    cc, tg = _cc(tmp_path)
    cc._inicio = time.time() + 60
    cc.evento(_ev("Stop", last_assistant_message="de ayer"))
    cc._inicio = 0
    cc.evento(_ev("Notification", notification_type="idle_prompt", message="Claude is waiting for your input"))
    assert tg.avisos == [] and cc.sesiones[SID].estado == "lista"


def test_permiso_trae_botones_y_bloquea_escribir_texto(tmp_path, monkeypatch):
    escrito, apretado = [], []
    monkeypatch.setattr(terminal, "leer", lambda pid, n: "Do you want to proceed?\n❯ 1. Yes")
    monkeypatch.setattr(terminal, "escribir", lambda pid, t, e=True: escrito.append(t))
    monkeypatch.setattr(terminal, "teclas", lambda pid, n: apretado.append(n))
    cc, tg = _cc(tmp_path, procesos={42: "C:/x/axiom2"})
    cc.evento(_ev("Notification", notification_type="permission_prompt", message="Claude needs your permission to use Bash"))
    texto, botones, _ = tg.avisos[0]
    assert "pide permiso" in texto and "Do you want to proceed?" in texto
    assert [b[1] for b in botones[0]] == [f"cc:si:{SID}", f"cc:no:{SID}", f"cc:ver:{SID}"]
    with pytest.raises(ValueError, match="esperando que respondas un permiso"):
        cc.escribir("haz otra cosa")
    assert cc.teclas(["sí"], SID) == "Tecla y en axiom2." and apretado == [["y"]]  # «sí» es la tecla y
    cc.sesiones[SID].estado = "esperando"
    cc.teclas(["enter"])
    assert apretado[-1] == ["enter"] and cc.sesiones[SID].estado == "trabajando" and escrito == []


def test_lo_que_escribe_axiom_desde_telegram_vuelve_entero_por_telegram(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal, "escribir", lambda pid, t, e=True: None)
    cc, tg = _cc(tmp_path, inactivo=0, procesos={42: "C:/x/axiom2"})  # estás al frente, pero el pedido vino de afuera
    cc.evento(_ev("SessionStart", source="startup"))
    assert "se lo escribí a Claude Code en axiom2" in cc.escribir("revisa el README", via="telegram")
    cc.evento(_ev("UserPromptSubmit", prompt="revisa el README"))
    assert cc.sesiones[SID].via == "telegram"
    cc.evento(_ev("Stop", last_assistant_message="x" * 3000))
    assert len(tg.avisos) == 1 and "x" * 3000 in tg.avisos[0][0]  # lo pedido desde afuera llega completo (hasta 3500)


def test_elegir_por_numero_nombre_o_la_mas_reciente(tmp_path):
    cc, _ = _cc(tmp_path, procesos={42: "C:/x/axiom2", 7: "C:/x/web", 8: "C:/x/otra"})
    cc.evento(_ev("SessionStart"))
    assert cc.elegir().id == SID  # la única con eventos
    assert cc.elegir("web").pid == 7 and cc.elegir("3").pid == 8
    with pytest.raises(ValueError, match="No encontré"):
        cc.elegir("marte")
    sin_eventos, _ = _cc(tmp_path, procesos={7: "C:/x/web", 8: "C:/x/otra"})
    with pytest.raises(ValueError, match="varias sesiones"):
        sin_eventos.elegir()


def test_revisar_lee_de_a_poco_y_aguanta_lineas_a_medias_y_rotacion(tmp_path):
    cc, _ = _cc(tmp_path)
    archivo = tmp_path / "eventos.jsonl"
    archivo.write_text(json.dumps(_ev("SessionStart")) + "\n" + '{"hook_event_name": "Sto', encoding="utf-8")
    cc.revisar()
    assert SID in cc.sesiones and cc.sesiones[SID].estado == "lista"
    with open(archivo, "a", encoding="utf-8") as f:
        f.write('p"}\n' + json.dumps(_ev("UserPromptSubmit", prompt="x")) + "\n")
    cc.revisar()
    assert cc.sesiones[SID].estado == "trabajando"
    archivo.write_text(json.dumps(_ev("SessionEnd")) + "\n", encoding="utf-8")  # rotó: más corto que antes
    cc.revisar()
    assert SID not in cc.sesiones


# ---------- transcript ----------

def _transcript(tmp_path, *entradas):
    ruta = tmp_path / "t.jsonl"
    ruta.write_text("\n".join(json.dumps(e) for e in entradas) + "\n", encoding="utf-8")
    return str(ruta)


def _asistente(*bloques, **extra):
    return {"type": "assistant", "timestamp": "2026-10-28T23:53:41.705Z", "message": {"content": list(bloques)}, **extra}


def test_el_transcript_da_acciones_texto_tareas_titulo_y_errores(tmp_path):
    ruta = _transcript(
        tmp_path, {"type": "ai-title", "aiTitle": "Monitor de Claude"},
        _asistente({"type": "tool_use", "name": "Edit", "input": {"file_path": "C:/x/app.py"}}),
        _asistente({"type": "tool_use", "name": "PowerShell", "input": {"command": "pytest -q", "description": "Corre las pruebas"}}),
        _asistente({"type": "tool_use", "name": "TodoWrite", "input": {"todos": [{"content": "a", "status": "completed"},
                                                                                 {"content": "b", "status": "in_progress"}]}}),
        _asistente({"type": "text", "text": "Listo, todo verde."}),
        {"type": "assistant", "isSidechain": True, "timestamp": "2026-10-28T23:59:00Z",
         "message": {"content": [{"type": "text", "text": "de un subagente"}]}})
    datos = leer_transcript(ruta)
    assert datos["acciones"] == ["edita app.py", "ejecuta: Corre las pruebas", "actualiza su lista de tareas"]
    assert datos["texto"] == "Listo, todo verde." and datos["titulo"] == "Monitor de Claude" and len(datos["tareas"]) == 2
    assert datos["error"] == "" and leer_transcript(ruta, desde=time.time())["acciones"] == []
    con_error = _transcript(tmp_path, _asistente({"type": "text", "text": "You've hit your session limit · resets 1:30pm"},
                                                 isApiErrorMessage=True, error="rate_limit"))
    assert leer_transcript(con_error)["error"].startswith("You've hit your session limit")


def test_un_error_de_la_api_avisa_aunque_no_llegue_el_stop(tmp_path):
    cc, tg = _cc(tmp_path)
    cc.evento(_ev("UserPromptSubmit", prompt="arregla todo", transcript_path=_transcript(
        tmp_path, _asistente({"type": "text", "text": "API Error: Connection refused"}, isApiErrorMessage=True))))
    cc.sesiones[SID].desde = 0
    cc.revisar_errores()
    cc.revisar_errores()  # el mismo error, una sola vez
    cc.evento(_ev("Stop"))  # y si después llega el Stop, tampoco se repite
    assert len(tg.avisos) == 1 and tg.avisos[0][0].startswith("❌ Claude Code se detuvo por un error")
    assert tg.avisos[0][2] == "[aviso_claude_error]" and "❌" in cc.linea(cc.sesiones[SID])


@pytest.mark.parametrize("nombre, entrada, esperado", [
    ("Write", {"file_path": "a/b/notas.md"}, "escribe notas.md"), ("Grep", {"pattern": "def x"}, "busca def x"),
    ("mcp__comfyui__generate_image", {}, "generate_image"), ("Agent", {"description": "revisa"}, "subagente: revisa"),
])
def test_describir(nombre, entrada, esperado):
    assert describir(nombre, entrada) == esperado


# ---------- frases y teclas ----------

@pytest.mark.parametrize("frase, esperado", [
    ("Dile a Claude que corra los tests y arregle lo que falle",
     ("escribir_en_claude_code", {"texto": "corra los tests y arregle lo que falle"})),
    ("Axi, pídele a Claude Code revisar el README", ("escribir_en_claude_code", {"texto": "revisar el README"})),
    ("claude code: agrega un botón de Guardar", ("escribir_en_claude_code", {"texto": "agrega un botón de Guardar"})),
    ("¿Qué está haciendo Claude?", ("estado_claude_code", {})), ("cómo va claude code", ("estado_claude_code", {})),
    ("qué dice Claude Code", ("ver_claude_code", {})),
    ("Abre una nueva pestaña de Claude code", ("abrir_claude_code", {"carpeta": "", "pedido": ""})),
    ("abre claude code en Ventas y dile que haga una lista de farmacias de Santiago",
     ("abrir_claude_code", {"carpeta": "Ventas", "pedido": "haga una lista de farmacias de Santiago"})),
    ("Axi, abre una sesión de Claude", ("abrir_claude_code", {"carpeta": "", "pedido": ""})),
    ("modo claude", None), ("usa claude", None), ("abre claude", None), ("claude, qué hora es", None),
])
def test_pedido_para_claude(frase, esperado):
    assert pedido_para_claude(frase) == esperado


@pytest.mark.parametrize("texto, n", [("2", 2), ("la dos", 2), ("opción 3", 3), ("la segunda", 2), ("Sesión 1.", 1),
                                      ("2 cervezas", None), ("pon la 2", None), ("", None)])
def test_numero_solo(texto, n):
    assert cc_mod.numero_solo(texto) == n


# ---------- «¿en cuál sesión?» y abrir una nueva ----------

def test_un_numero_despues_de_preguntar_la_sesion_contesta_esa_pregunta(tmp_path, monkeypatch):
    escritos = []
    monkeypatch.setattr(terminal, "escribir", lambda pid, t, e=True: escritos.append((pid, t)))
    cc, _ = _cc(tmp_path, procesos={7: "C:/x/web", 8: "C:/x/otra"})
    with pytest.raises(cc_mod.SinElegir, match="Responde con el número"):
        cc.escribir("una lista de farmacias de Santiago", via="telegram")
    assert cc.resolver_pendiente("la 5").startswith("No hay sesión 5") and cc.pendiente is not None
    assert "otra" in cc.resolver_pendiente("2") and escritos == [(8, "una lista de farmacias de Santiago")]
    assert cc.actual == "pid8" and cc.pendiente is None and cc.elegir().pid == 8  # y queda como la sesión actual
    with pytest.raises(cc_mod.SinElegir):
        cc.actual = None
        cc.escribir("otra cosa")
    assert cc.resolver_pendiente("no") == "Ok, no le escribo nada a Claude." and cc.pendiente is None
    with pytest.raises(cc_mod.SinElegir):
        cc.escribir("otra cosa")
    assert cc.resolver_pendiente("qué hora es") is None and cc.pendiente is None  # era otra cosa: sigue su camino


def test_sin_sesiones_o_con_nueva_abre_una(tmp_path, monkeypatch):
    abiertas = []
    cc, _ = _cc(tmp_path)
    monkeypatch.setattr(cc, "abrir", lambda carpeta="", pedido="", via="axiom": abiertas.append((carpeta, pedido, via)) or "abierta")
    with pytest.raises(cc_mod.SinElegir, match="¿Abro una sesión nueva"):
        cc.escribir("haz una lista", via="telegram")
    assert cc.resolver_pendiente("sí") == "abierta" and abiertas == [("", "haz una lista", "telegram")]


def test_nueva_separa_carpeta_y_pedido(tmp_path, monkeypatch):
    (tmp_path / "ventas").mkdir()
    abiertas = []
    cc, _ = _cc(tmp_path, ajustes=lambda: {"proyectos": [str(tmp_path)]})
    monkeypatch.setattr(cc_mod, "carpetas_recientes", lambda: [])
    monkeypatch.setattr(cc, "abrir", lambda carpeta="", pedido="", via="axiom": abiertas.append((carpeta, pedido)))
    cc.nueva("ventas: haz una lista de farmacias")
    cc.nueva("ventas")
    cc.nueva("Responde solo con la palabra: listo")  # el «:» era del pedido
    cc.nueva(f"{tmp_path}: revisa")
    assert abiertas == [("ventas", "haz una lista de farmacias"), ("ventas", ""), ("", "Responde solo con la palabra: listo"),
                        (str(tmp_path), "revisa")]
    assert cc.carpeta_para("VENTAS") == tmp_path / "ventas"
    with pytest.raises(ValueError, match="No encontré la carpeta"):
        cc.carpeta_para("marte")


def test_abrir_acepta_la_carpeta_espera_y_le_escribe(tmp_path, monkeypatch):
    procesos, lanzado, apretado, escrito = {7: "C:/x/vieja"}, [], [], []
    pantallas = iter(["Quick safety check: Is this a project you created or one you trust?\n > No, exit\n   Yes, I trust this folder",
                      "────\n> \n────\n  ⏵⏵ auto mode on"])
    cc, _ = _cc(tmp_path, procesos=procesos)
    monkeypatch.setattr(cc_mod, "ejecutable_claude", lambda: "claude.exe")
    monkeypatch.setattr(cc_mod.time, "sleep", lambda s: None)
    monkeypatch.setattr(cc, "_lanzar", lambda args, carpeta: lanzado.append(args) or procesos.update({9: str(carpeta)}))
    monkeypatch.setattr(terminal, "leer", lambda pid, n: next(pantallas))
    monkeypatch.setattr(terminal, "teclas", lambda pid, t: apretado.append(t))
    monkeypatch.setattr(terminal, "escribir", lambda pid, t, e=True: escrito.append((pid, t)))
    respuesta = cc.abrir(str(tmp_path), "haz una lista", "telegram")
    assert respuesta.startswith(f"Abrí Claude Code en {tmp_path}") and escrito == [(9, "haz una lista")]
    assert apretado == [["abajo", "enter"]]  # la opción marcada era «No, exit»: se baja a «Yes»
    assert "--settings" not in lanzado[0]  # con los ganchos globales no se agregan otros (avisaría dos veces)
    assert cc.actual == "pid9" and cc._escrito[9][1] == "telegram"


@pytest.mark.parametrize("pantalla, teclas", [("> No, exit\n  Yes, I trust this folder", ["abajo", "enter"]),
                                              ("  No, exit\n❯ Yes, I trust this folder", ["enter"])])
def test_teclas_para_confiar(pantalla, teclas):
    assert cc_mod.teclas_para_confiar(pantalla) == teclas


def test_las_teclas_y_el_texto_se_arman_bien():
    assert terminal.registros("hola\nchao") == [(0, c) for c in "hola chao"]  # un Enter a mitad mandaría el pedido cortado
    assert len(terminal.registros("😀")) == 2  # emoji = dos mitades UTF-16, como las manda la consola
    assert terminal.registros(tecla="esc") == [(0x1B, "\x1b")]
    assert [terminal.nombre_tecla(n) for n in ("Escape", "intro", "sí", "abajo", "F13")] == ["esc", "enter", "y", "abajo", None]


# ---------- un número suelto en el núcleo ----------

def test_un_numero_sin_contexto_pregunta_y_con_contexto_va_al_cerebro(tmp_path):
    import asyncio

    from axiom.nucleo.conversacion import ConversacionMixin

    class Nucleo(ConversacionMixin):
        def __init__(self, cc):
            self.claude_code, self._sesion = cc, []

    cc, _ = _cc(tmp_path)
    n = Nucleo(cc)
    pregunta = asyncio.run(n._respuesta_corta("2", "telegram"))
    assert pregunta.startswith("¿A qué te refieres con «2»?")  # antes ponía la canción 2 de la cola (visto)
    n._sesion, n._hora_respuesta = [("gemini", "dame opciones", "Tengo tres:\n1. A\n2. B\n3. C")], time.monotonic()
    assert asyncio.run(n._respuesta_corta("2", "telegram")) is None  # el cerebro acaba de listar: sabe qué es el 2
    assert asyncio.run(n._respuesta_corta("pon música", "local")) is None
    cc.pendiente = cc_mod.Pendiente("haz la lista", "telegram", True, ["s1"], time.time())
    cc.resolver_pendiente = lambda texto: f"resuelto: {texto}"
    assert asyncio.run(n._respuesta_corta("1", "telegram")) == "resuelto: 1"
