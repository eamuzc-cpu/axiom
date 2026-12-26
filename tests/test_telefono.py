"""El celular por NectarLink: el enlace contra un `nectarlink serve` falso (mismo protocolo: eventos JSON por stdout,
comandos como arreglos JSON por stdin, cada uno cerrado con {"done":…}), la orden rápida del panel, el nivel de riesgo
por herramienta y el servidor MCP."""
import asyncio
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from axiom import telefono
from axiom.centinela import Centinela, nivel_mcp
from axiom.rapido import Llamada, orden_rapida

FALSO = r'''
import json, os, sys
sys.stdout.reconfigure(encoding="utf-8")  # como el CLI real; sin esto «←» lo botaba en consolas cp1252
registro = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comandos.jsonl")
sin_celu = os.environ.get("CELU_FALSO") == "sin"
def decir(x): print(x if isinstance(x, str) else json.dumps(x), flush=True)
assert sys.argv[-1] == "serve" and sys.argv.count("--offer") == 4, sys.argv
decir({"ev": "ready", "id": "PC1"})
if not sin_celu:
    decir({"ev": "notifications", "device": "CELU1", "items": [
        {"key": "k-wa", "app": "com.whatsapp", "app_name": "WhatsApp", "title": "Juan", "text": "¿vamos?", "when": 1761900000000,
         "actions": [{"id": "reply", "title": "Responder", "reply": True}, {"id": "read", "title": "Marcar como leído"}],
         "conversation": {"v": 1, "title": "Juan", "messages": [{"sender": "Juan", "text": "¿vamos?", "time": 1}]}},
        {"key": "k-gm", "app": "com.google.android.gm", "app_name": "Gmail", "title": "Factura", "when": 1761800000000}]})
    decir("Pixel 9: battery 80% (charging)")
for linea in sys.stdin:
    decir({"started": True})
    args = json.loads(linea)
    with open(registro, "a", encoding="utf-8") as f:
        f.write(linea)
    assert args.count("--offer") == 4, args  # cada comando vuelve a anunciar lo que el PC muestra
    while "--offer" in args:
        i = args.index("--offer"); del args[i:i + 2]
    error = None
    if args[:1] == ["devices"]:
        decir("No paired devices. Run `nectarlink pair` to pair one." if sin_celu else
              "Pixel 9                  Phone      online (Lan, 12 ms)  CELU1  [wake]")
    elif args[:1] == ["dismiss"]:
        decir("Dismissed.")
    elif args[:1] == ["act"]:
        decir("Done.")
    elif args[:3] == ["sms", "CELU1", "threads"]:
        decir("[7] Juan (+56911112222) · 1 unread: hola\n[9] Banco (BANCO): tu clave")
    elif args[:4] == ["sms", "CELU1", "show", "7"]:
        decir("← +56911112222: hola\n→ +56911112222: voy")
    elif args[:1] == ["toggles"]:
        decir("dnd=off ringer=normal flash=off vol=60% bright=40% wifi=on bt=off")
    elif args[:1] == ["ring"]:
        error = "the device didn't come online within 20 seconds"
    else:
        error = "unexpected " + " ".join(args)
    decir({"done": True, "error": error})
'''


@pytest.fixture
def enlace(tmp_path, monkeypatch):
    falso = tmp_path / "nectarlink_falso.py"
    falso.write_text(FALSO, encoding="utf-8")
    real = subprocess.Popen
    monkeypatch.setattr(telefono.subprocess, "Popen", lambda args, **kw: real([sys.executable, str(falso), *args[1:]], **kw))
    e = telefono.Enlace(falso, "AXIOM", tmp_path / "Celular")
    yield e, tmp_path / "comandos.jsonl"
    e.detener()


def _comandos(registro: Path) -> list[list[str]]:
    return [[a for a in json.loads(linea) if a not in ("--offer", *telefono.OFERTAS)]
            for linea in registro.read_text(encoding="utf-8").splitlines()]


def test_lista_las_notificaciones_con_chat_y_botones(enlace):
    e, _ = enlace
    lista = e.ver_notificaciones().splitlines()
    assert lista[0].startswith("1. [") and "WhatsApp · Juan · ¿vamos? · chat: Juan: ¿vamos?" in lista[0]
    assert "botones: Responder (responde con texto), Marcar como leído" in lista[0]
    assert "2. [" in lista[1] and "Gmail · Factura" in lista[1]
    assert e.ver_notificaciones("gmail").count("\n") == 0  # solo la de Gmail


def test_responder_descartar_y_botones_usan_el_numero_de_la_lista(enlace):
    e, registro = enlace
    e.ver_notificaciones()
    assert e.notificacion(1, "responder", "voy al tiro") == "Respondí a Juan: «voy al tiro»."
    assert e.notificacion(1, "marcar como leído") == "Listo: «Marcar como leído» en la de Juan."
    assert e.notificacion(2, "descartar") == "Listo, descarté la de Factura."
    assert e.notificacion(2, "responder", "x") == "La notificación de Factura no se puede responder desde el PC."
    assert e.notificacion(9, "descartar").startswith("Primero muéstrame")
    assert _comandos(registro)[-3:] == [["act", "CELU1", "k-wa", "reply", "--reply", "voy al tiro"],
                                        ["act", "CELU1", "k-wa", "read"], ["dismiss", "CELU1", "k-gm"]]


def test_sms_por_nombre_estado_y_errores_traducidos(enlace):
    e, _ = enlace
    assert e.mensajes("juan") == "← +56911112222: hola\n→ +56911112222: voy"
    assert e.mensajes().startswith("[7] Juan")
    estado = e.estado()
    assert "Conexión con AXIOM: online (Lan, 12 ms)" in estado and "Batería: 80 % (cargando)" in estado
    assert "Ajustes rápidos: dnd=off" in estado and "Notificaciones en el celu: 2" in estado
    with pytest.raises(RuntimeError, match="misma Wi-Fi"):
        e.comando("ring", "CELU1")


def test_sin_emparejar_lo_dice_al_tiro(enlace, monkeypatch):
    monkeypatch.setenv("CELU_FALSO", "sin")
    e, _ = enlace
    with pytest.raises(telefono.NoDisponible, match="empareja el celu"):
        e.ver_notificaciones()


def test_sin_el_cli_compilado_dice_como_compilarlo(tmp_path):
    with pytest.raises(telefono.NoDisponible, match="cargo build --release -p nectarlink-cli"):
        telefono.Enlace(tmp_path / "no-existe.exe").iniciar()


@pytest.mark.parametrize("texto", ["abre el panel del celu", "Axi, abre el panel del celular", "abre el panel del teléfono",
                                   "abre el celular", "ábreme nectarlink", "conecta el celu por favor", "abre mi celu"])
def test_orden_rapida_del_panel_del_celu(texto, monkeypatch, tmp_path):
    exe = tmp_path / "nectarlink-desktop.exe"
    monkeypatch.setattr(telefono, "exe_panel", lambda: exe)
    assert orden_rapida(texto) == Llamada("abrir", {"objetivo": str(exe)}, "Abriendo el panel del celu.")
    monkeypatch.setattr(telefono, "exe_panel", lambda: None)
    assert orden_rapida(texto) == telefono.SIN_PANEL


def test_abre_el_panel_a_secas_sigue_siendo_el_de_axiom():
    assert orden_rapida("abre el panel") == Llamada("abrir_panel")


def test_nivel_de_riesgo_por_herramienta_mcp():
    riesgos = {"telefono": {"*": "preguntar", "notificaciones": "seguro", "sonar": "vigilar", "mal": "segurisimo"},
               "trading": "seguro"}
    assert nivel_mcp(riesgos, "telefono", "notificaciones") == "seguro"
    assert nivel_mcp(riesgos, "telefono", "enviar_sms") == "preguntar"
    assert nivel_mcp(riesgos, "telefono", "mal") == "preguntar"  # mal escrito: lo prudente
    assert nivel_mcp(riesgos, "trading", "lo_que_sea") == "seguro"
    assert nivel_mcp(riesgos, "otro", "x") == "preguntar"
    c = Centinela({})
    c.riesgos_mcp = riesgos
    assert c.nivel_claude("mcp__telefono__sonar", {}) == "vigilar"
    assert c.nivel_claude("mcp__telefono__llamar", {}) == "preguntar"


def test_el_servidor_mcp_expone_sus_herramientas():
    spec = importlib.util.spec_from_file_location("mcp_telefono", Path(__file__).resolve().parents[1] / "servidores_mcp" / "telefono.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    nombres = {h.name for h in asyncio.run(modulo.servidor.list_tools())}
    assert nombres == {"abrir_panel", "notificaciones", "notificacion", "mensajes", "enviar_sms", "llamadas", "llamar",
                       "contactos", "fotos", "pantalla", "estado", "sonar", "mandar_al_celu", "emparejar"}
    riesgos = __import__("yaml").safe_load((Path(__file__).resolve().parents[1] / "config" / "axiom.yaml").read_text(encoding="utf-8"))
    sin_nivel = nombres - set(riesgos["mcp_riesgo"]["telefono"])
    assert sin_nivel == {"notificacion", "enviar_sms", "llamar"}  # las que hablan por ti: «*» = preguntar
