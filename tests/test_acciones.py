import asyncio
import importlib.util
import inspect
from pathlib import Path

import pytest

from axiom.centinela import Centinela
from axiom.herramientas import NO_EJECUTADA, Registro, herramienta
from axiom.hud.acciones import ACCIONES, POR_DEFECTO, es_error
from axiom.modos import guardar_modos, leer_modos

RAIZ = Path(__file__).resolve().parents[1]


def _plugin(nombre: str):
    spec = importlib.util.spec_from_file_location(f"prueba_{nombre}", RAIZ / "plugins" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_cada_boton_llama_una_herramienta_real_con_argumentos_validos():
    r = Registro(Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml"))
    r.cargar_carpeta(RAIZ / "plugins")
    assert set(POR_DEFECTO) <= set(ACCIONES)
    for ident, a in ACCIONES.items():
        assert len(a.glifo) == 1 and a.titulo and a.ayuda, ident
        if a.herramienta is None:
            continue  # «modos» abre un menú, no llama una herramienta fija
        h = r.herramientas[a.herramienta]  # si una herramienta se renombra, este test avisa
        inspect.signature(h.funcion).bind(**a.args)  # los argumentos calzan con la firma (si no: «Argumentos incorrectos»)
        nivel = h.riesgo(a.args, r.centinela) if callable(h.riesgo) else h.riesgo
        assert nivel in ("seguro", "vigilar"), f"{ident} pediría confirmación al apretarlo ({nivel})"


def test_un_boton_pasa_por_el_centinela_y_se_marca():
    eventos = []

    @herramienta(riesgo="preguntar")
    def borrar_todo() -> str:
        """Algo riesgoso."""
        return "borrado"

    bus = type("B", (), {"emitir": lambda self, tipo, **d: eventos.append((tipo, d))})()
    r = Registro(Centinela({}), bus)  # sin confirmador: lo que pregunta se deniega
    r.agregar(borrar_todo, "prueba")
    salida = asyncio.run(r.ejecutar("borrar_todo", {}, "local", via="boton"))
    assert salida.startswith(NO_EJECUTADA) and es_error(salida)  # un botón no se salta los permisos
    assert eventos[-1][0] == "herramienta" and eventos[-1][1]["via"] == "boton"
    asyncio.run(r.ejecutar("borrar_todo", {}, "local"))
    assert eventos[-1][1]["via"] == ""  # por voz o chat no lleva la marca


def test_volumen_y_silencio_funcionan_desde_hilos_distintos():
    """Cada hilo debe inicializar COM: antes la segunda llamada, en otro hilo, fallaba con CoInitialize."""
    import threading

    sistema, escritorio = _plugin("sistema"), _plugin("escritorio")
    from pycaw.utils import AudioUtilities
    from axiom.com import com_inicializado

    try:  # sin altavoces (audífonos apagados) el volumen no existe: no es un fallo de COM
        with com_inicializado():
            AudioUtilities.GetSpeakers()
    except Exception as error:
        pytest.skip(f"sin dispositivo de audio de salida: {error}")
    resultados = []

    def llamar():
        resultados.append((sistema.volumen(-1), escritorio.volumen_programa("programa-que-no-existe-xyz")))

    for _ in range(3):  # tres hilos nuevos seguidos, como el pool de asyncio.to_thread
        hilo = threading.Thread(target=llamar)
        hilo.start()
        hilo.join()
    assert len(resultados) == 3
    assert all(v.startswith("Volumen actual:") and "no está sonando" in p for v, p in resultados), resultados


def test_modos_se_leen_aunque_el_archivo_falte_o_este_roto(tmp_path):
    ruta = tmp_path / "modos.json"
    assert leer_modos(ruta) == {}
    ruta.write_text("{roto", encoding="utf-8")
    assert leer_modos(ruta) == {}
    guardar_modos(ruta, {"trabajo": ["obsidian", "https://claude.ai"]})
    assert leer_modos(ruta) == {"trabajo": ["obsidian", "https://claude.ai"]}
    ruta.write_text('{"mal": "texto", "ok": ["a"]}', encoding="utf-8")
    assert leer_modos(ruta) == {"ok": ["a"]}


def test_modo_avisa_que_no_pudo_abrir(tmp_path, monkeypatch):
    escritorio = _plugin("escritorio")
    ruta = tmp_path / "modos.json"
    monkeypatch.setattr(escritorio, "MODOS", ruta)
    monkeypatch.setattr(escritorio, "apps_del_inicio", lambda: [])
    monkeypatch.setattr(escritorio.time, "sleep", lambda _s: None)
    assert "Aún no tienes modos" in escritorio.modo("trabajo")
    guardar_modos(ruta, {"trabajo": ["obsidian", "app-que-no-existe", "https://claude.ai"]})
    abiertas = []
    monkeypatch.setattr(escritorio, "abrir_algo", lambda e, apps: (abiertas.append(e) or e != "app-que-no-existe", ""))
    salida = escritorio.modo("Trabajo")
    assert abiertas == ["obsidian", "app-que-no-existe", "https://claude.ai"]
    assert salida == "Modo «Trabajo»: abrí 2 de 3. No pude abrir: app-que-no-existe."
    assert "No existe el modo" in escritorio.modo("descanso") and "trabajo" in escritorio.modo("descanso")


def test_abrir_busca_en_el_menu_inicio_si_windows_no_conoce_el_nombre(monkeypatch):
    from axiom import apps

    lanzados = []
    monkeypatch.setattr(apps.os, "startfile", lambda _x: (_ for _ in ()).throw(OSError("no es un archivo")), raising=False)
    monkeypatch.setattr(apps.subprocess, "Popen", lambda args, *a, **k: lanzados.append(args))
    lista = [{"Name": "Steam", "AppID": "steam-id"}]
    assert apps.abrir("steam", lista) == (True, "Abriendo Steam.")
    assert lanzados == [["explorer.exe", "shell:AppsFolder\\steam-id"]]
    ok, mensaje = apps.abrir("photoshop", lista)
    assert not ok and mensaje.startswith("No encontré")
