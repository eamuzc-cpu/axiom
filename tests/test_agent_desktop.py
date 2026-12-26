import importlib.util
import json
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


def _cargar():
    spec = importlib.util.spec_from_file_location("agent_desktop_plugin", RAIZ / "plugins" / "agent_desktop.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


ad = _cargar()


def test_riesgos_declarados():
    assert ad.ver_app._axiom_riesgo == "seguro"
    assert ad.actuar_app._axiom_riesgo == "preguntar"


@pytest.mark.parametrize("ref", ["s8f3k2p9:e1", "@s8f3k2p9", "@s8f3k2p9:e1; rm", "'@x:e1'"])
def test_rechaza_refs_mal_formadas(ref, monkeypatch):
    monkeypatch.setattr(ad, "_ejecutar", lambda args: pytest.fail("no debe ejecutar el CLI"))
    with pytest.raises(ValueError, match="referencia inválida"):
        ad.actuar_app(ref, "click")


def test_rechaza_accion_fuera_de_la_lista(monkeypatch):
    monkeypatch.setattr(ad, "_ejecutar", lambda args: pytest.fail("no debe ejecutar el CLI"))
    with pytest.raises(ValueError, match="no permitida"):
        ad.actuar_app("@s8f3k2p9:e1", "press")  # press/force no se expone


def test_set_value_exige_texto(monkeypatch):
    monkeypatch.setattr(ad, "_ejecutar", lambda args: pytest.fail("no debe ejecutar el CLI"))
    with pytest.raises(ValueError, match="necesita un texto"):
        ad.actuar_app("@s8f3k2p9:e1", "set-value", "")


def test_texto_con_guion_inicial_se_rechaza(monkeypatch):
    monkeypatch.setattr(ad, "_ejecutar", lambda args: pytest.fail("no debe ejecutar el CLI"))
    with pytest.raises(ValueError, match="guion"):
        ad.actuar_app("@s8f3k2p9:e1", "type", "--force")


def test_argumentos_van_como_lista(monkeypatch):
    capturado = {}

    def falso(args):
        capturado["args"] = args
        return {"ok": True, "data": {"disposition": {"delivery": "delivered_verified", "retry": "safe"}}}

    monkeypatch.setattr(ad, "_ejecutar", falso)
    salida = ad.actuar_app("@s8f3k2p9:e1", "set-value", "hola mundo")
    assert capturado["args"] == ["set-value", "@s8f3k2p9:e1", "hola mundo"]
    assert json.loads(salida)["disposition"]["delivery"] == "delivered_verified"


def test_error_del_cli_se_muestra_con_su_codigo(monkeypatch, tmp_path):
    exe = tmp_path / "agent-desktop.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv("AXIOM_AGENT_DESKTOP", str(exe))

    class R:
        stdout = json.dumps({"ok": False, "error": {"code": "POLICY_DENIED", "message": "no permitido"}})
        stderr = ""

    monkeypatch.setattr(ad.subprocess, "run", lambda *a, **k: R())
    with pytest.raises(RuntimeError, match="POLICY_DENIED: no permitido"):
        ad.ver_app("Notepad")


def test_falta_el_binario_da_mensaje_claro(monkeypatch):
    monkeypatch.setenv("AXIOM_AGENT_DESKTOP", str(RAIZ / "no_existe.exe"))
    with pytest.raises(RuntimeError, match="npm install -g agent-desktop"):
        ad.ver_app("Notepad")
