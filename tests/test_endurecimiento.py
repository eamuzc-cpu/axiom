"""Endurecimiento del 25-12-2026: cada caso es una forma comprobada de saltarse un control antes del arreglo."""
import asyncio
import json
from pathlib import Path

import pytest

from axiom import disco, mcp_puente
from axiom.apps import riesgo_abrir
from axiom.centinela import Centinela
from axiom.habilidades import Habilidades
from axiom.herramientas import Registro, herramienta
from axiom.programador import Programador
from axiom.revisor import Revisor
from axiom.secretos import nivel_lectura, patron_sensible, ruta_sensible
from plugins import web

REGLAS = Path(__file__).resolve().parents[1] / "config" / "centinela.yaml"


@pytest.fixture
def c():
    return Centinela.desde_yaml(REGLAS)


@pytest.mark.parametrize("comando", [
    "Get-Date | Where-Object { calc.exe }", "Get-Process -Name (calc.exe)", "echo (calc.exe)", "Get-Date & calc.exe",
    "echo (7z.exe x)", "Get-Date | Where-Object { & 'calc' }", "Get-Date | Where-Object { . 'x.ps1' }",
    "Get-Item ([IO.File]::ReadAllText('x'))", "Get-Date | Where-Object { $_.Attributes = 'Hidden' }", "Get-Con`tent x",
    "Get-Content .en?", "Get-Content *env", r"Get-Content \\equipo\c\x.txt", "Get-Content //equipo/c/x.txt",
    "Get-Clipboard", "Get-ChildItem -Recurse | Select-String KEY", "Get-Content (Get-ChildItem -Filter x)",
])
def test_comandos_que_parecian_de_lectura_preguntan(c, comando):
    assert c.clasificar_comando(comando) in ("preguntar", "bloquear")


@pytest.mark.parametrize("comando", [
    "Get-Content .e''nv", "Get-Content '.env.'", "Get-Content .env::$DATA", "Get-Content C:/x/.ssh",
    "Get-Content data/navegador/Default/Cookies", "Get-ChildItem Env:", "echo $env:GEMINI_API_KEY", "echo ${env:X_TOKEN}",
])
def test_comandos_que_leen_claves_se_bloquean(c, comando):
    assert c.clasificar_comando(comando) == "bloquear"


@pytest.mark.parametrize("comando", [  # usos reales del registro: siguen sin preguntar
    "Get-Process | Where-Object { $_.ProcessName -like '*steam*' -and $_.MainWindowHandle -ne 0 } | "
    "Select-Object ProcessName, Id | Format-Table -AutoSize | Out-String",
    '(Get-Process -Name "a","b" -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowTitle }).MainWindowTitle',
    "Get-StartApps | Where-Object { $_.Name -like '*you*' }", 'Get-ChildItem -Path "$env:LOCALAPPDATA\\Programs"',
    "Get-Content C:/x/notas.txt", "Get-ChildItem C:\\x -Filter *.pdf | Sort-Object LastWriteTime",
    'Get-ChildItem -Path "${env:ProgramFiles(x86)}" -Filter "*x*"', "Get-Process | Where-Object { -not $_.Responding }", "Get-Process | Where-Object {$_.CPU -gt 10}",
])
def test_los_usos_de_siempre_siguen_seguros(c, comando):
    assert c.clasificar_comando(comando) == "seguro"


def test_rutas_de_claves_disfrazadas(tmp_path):
    for ruta in (".env.", ".env ", ".env::$DATA", "file:///C:/x/.env", "file:///C:/x/%2Eenv", "C:/x/sub/../.env", "C:/x/.ssh/",
                 "~/.claude/.credentials.json", "~/.local/share/opencode/auth.json", "C:/a/data/navegador/Default/Cookies"):
        assert ruta_sensible(ruta), ruta
    for ruta in ("C:/x/envases.txt", "C:/data/fotos/x.png", "", "0,0,300,200", "galletas/Cookies.md"):
        assert not ruta_sensible(ruta), ruta
    assert nivel_lectura(r"\\equipo\c\x.txt") == "preguntar" and nivel_lectura("C:/x/a.txt") == "seguro"
    assert patron_sensible(".en?") and patron_sensible("**/*.{env,pem}") and not patron_sensible("*.py")


def test_claude_no_busca_dentro_de_las_claves(c):
    assert c.nivel_claude("Grep", {"path": "C:/x", "glob": ".env", "pattern": "K"}) == "bloquear"
    assert c.nivel_claude("Grep", {"path": "C:/x", "glob": ".en*", "pattern": "K"}) == "preguntar"
    assert c.nivel_claude("Grep", {"path": "C:/x", "glob": "*.py", "pattern": "K"}) == "seguro"
    assert c.nivel_claude("Read", {"file_path": "C:/x/.env."}) == "bloquear"


def test_el_gancho_de_claude_frena_las_claves(c):
    from axiom.cerebros.claude_agent import CerebroClaude

    cerebro = CerebroClaude("", None, c)

    def decision(nombre, entrada):
        r = asyncio.run(cerebro._antes({"tool_name": nombre, "tool_input": entrada}, None, None))
        return r.get("hookSpecificOutput", {}).get("permissionDecision")

    assert decision("Read", {"file_path": "C:/x/.env"}) == "deny" and decision("Read", {"file_path": "C:/x/a.py"}) is None
    assert decision("mcp__axiom__leer_archivo", {"ruta": ".env"}) is None  # esa ya pasa por el Registro


def test_abrir_un_programa_por_su_ruta_pregunta(tmp_path):
    for objetivo in ("C:/x/a.bat", "C:/x/a.bat.", "a.exe", "C:/x/a.bat::$DATA", r"\\equipo\c", "//equipo/c/x.pdf", "file:///C:/x/a.bat",
                     "search-ms:query=x", "C:/x/programa_sin_extension", '"C:/x/a.LNK"'):
        assert riesgo_abrir(objetivo) == "preguntar", objetivo
    for objetivo in ("Steam", "Bloc de notas", "https://x.cl/a.exe", "youtube.com", "www.sii.cl", str(tmp_path), "C:/x/a.pdf",
                     "ms-settings:display"):
        assert riesgo_abrir(objetivo) == "vigilar", objetivo


def test_un_programa_instalado_se_abre_como_siempre(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    exe = tmp_path / "Programs" / "musica" / "Musica.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    (tmp_path / "otro.exe").write_bytes(b"")
    assert riesgo_abrir(str(exe)) == "vigilar"
    assert riesgo_abrir(str(tmp_path / "Programs" / ".." / "otro.exe")) == "preguntar"
    assert riesgo_abrir(str(exe.with_suffix(".bat"))) == "preguntar"


@pytest.mark.parametrize("herramienta_", ["teclas_en_claude_code", "abrir", "gestionar_habilidad"])
def test_lo_que_ningun_modelo_aprueba(c, herramienta_):
    async def dice_ok(_m):
        return '{"veredicto": "ok", "motivo": "x"}'

    preguntas = []

    async def confirmar(detalle, _resumen):
        preguntas.append(detalle)
        return False

    c.modo, c.revisor, c._confirmar = "automatico", Revisor(completar=dice_ok), confirmar
    assert not asyncio.run(c.autorizar("preguntar", "x", herramienta_, args={}, pedido="hola"))[0] and len(preguntas) == 1


def test_escribir_un_programa_en_una_habilidad_pregunta(tmp_path):
    r = Registro(None)
    r.agregar(Habilidades(tmp_path).gestionar_habilidad)
    riesgo = r.herramientas["gestionar_habilidad"].riesgo
    assert riesgo({"accion": "escribir_archivo", "archivo": "scripts/x.bat"}, None) == "preguntar"
    assert riesgo({"accion": "escribir_archivo", "archivo": "references/x.md"}, None) == "vigilar"


def test_a_claude_code_le_escribes_tu_no_una_pagina(c):
    hechas = []

    @herramienta(riesgo="preguntar")
    def escribir_en_claude_code(texto: str) -> str:
        hechas.append(texto)
        return "ok"

    r = Registro(c)  # sin nadie que confirme: «preguntar» se deniega
    r.agregar(escribir_en_claude_code)
    asyncio.run(r.ejecutar("escribir_en_claude_code", {"texto": "del modelo"}))
    asyncio.run(r.ejecutar("escribir_en_claude_code", {"texto": "de una rutina"}, origen="rutina", via="rapido"))
    asyncio.run(r.ejecutar("escribir_en_claude_code", {"texto": "mío"}, via="rapido"))
    assert hechas == ["mío"]


def test_sin_revisor_en_automatico_pregunta(c):
    async def caido(_m):
        raise OSError("sin internet")

    preguntas = []

    async def confirmar(detalle, _resumen):
        preguntas.append(detalle)
        return False

    c.modo, c.revisor, c._confirmar = "automatico", Revisor(completar=caido), confirmar
    permitido, _ = asyncio.run(c.autorizar("preguntar", "x", "enviar_correo", args={}, pedido="hola"))
    assert not permitido and "no respondió" in preguntas[0]


@pytest.mark.parametrize("url", ["file:///C:/Windows/win.ini", "ftp://x.cl/a", "http://127.0.0.1:8777/", "http://localhost:8776/",
                                 "http://192.168.1.1/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "http://169.254.169.254/", "x"])
def test_leer_pagina_solo_lee_internet(url):
    with pytest.raises(ValueError):
        web.leer_pagina(url)


def test_una_redireccion_no_lleva_a_la_red_local():
    import urllib.request

    pedido = urllib.request.Request("https://ejemplo.cl")
    with pytest.raises(ValueError):
        web._Redireccion().redirect_request(pedido, None, 302, "x", {}, "http://127.0.0.1:8777/")


def test_los_servidores_mcp_no_reciben_las_claves(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "x")
    entorno = mcp_puente.entorno({"MI_TOKEN": "y"})
    assert "GEMINI_API_KEY" not in entorno and "TELEGRAM_BOT_TOKEN" not in entorno
    assert entorno["MI_TOKEN"] == "y" and any(k.upper() == "PATH" for k in entorno)


def test_guardar_es_todo_o_nada(tmp_path, monkeypatch):
    ruta = tmp_path / "a.json"
    disco.escribir(ruta, "ñ")
    assert ruta.read_text(encoding="utf-8") == "ñ"

    def falla(*_a):
        raise OSError("disco lleno")

    monkeypatch.setattr(disco.os, "replace", falla)
    with pytest.raises(OSError):
        disco.escribir(ruta, "otra")
    assert ruta.read_text(encoding="utf-8") == "ñ" and list(tmp_path.iterdir()) == [ruta]


def test_tareas_danadas_no_impiden_arrancar(tmp_path):
    ruta = tmp_path / "tareas.json"
    ruta.write_text('[{"hora": "09:', encoding="utf-8")
    p = Programador(ruta, lambda t: None)
    p.programar_tarea("09:00", "regar")
    assert len(json.loads(ruta.read_text(encoding="utf-8"))) == 1 and (tmp_path / "tareas.dañado.json").exists()
