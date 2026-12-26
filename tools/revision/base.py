"""Base de la revisión completa de AXIOM: registro de pruebas, informe y ayudantes seguros.

Reglas de seguridad de TODA la revisión (ninguna prueba las rompe):
- No bloquea, apaga ni suspende el PC; no manda correos ni mensajes; no borra nada tuyo (solo sus archivos temporales).
- Usa un Bloc de notas y un Chrome con perfil temporal PROPIOS: tus ventanas y pestañas no se tocan.
- No manda tu pantalla real a la nube: la visión se prueba con imágenes sintéticas.
- Lo que cambia (portapapeles, silencio, ajustes, modos) se restaura al terminar."""
import asyncio
import contextlib
import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import types
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, OSError):
    pass

from dotenv import load_dotenv  # noqa: E402

load_dotenv(RAIZ / ".env")


class Omitir(Exception):
    """La prueba no se puede hacer aquí (falta algo); no cuenta como falla."""


class Manual(Exception):
    """Solo se puede probar con una persona (voz real, palmadas, mirar la pantalla)."""


@dataclass
class Resultado:
    area: str
    nombre: str
    estado: str  # ok | falla | omitido | manual
    detalle: str
    seg: float


PRUEBAS: list[tuple[str, str, object]] = []


def prueba(area: str, nombre: str):
    def deco(f):
        PRUEBAS.append((area, nombre, f))
        return f

    return deco


def correr(areas: list[str] | None = None, filtro: str = "", salida=print) -> list[Resultado]:
    resultados = []
    for area, nombre, f in PRUEBAS:
        if areas and area not in areas:
            continue
        if filtro and filtro.lower() not in nombre.lower():
            continue
        inicio = time.perf_counter()
        try:
            detalle, estado = f() or "", "ok"
        except Omitir as e:
            detalle, estado = str(e), "omitido"
        except Manual as e:
            detalle, estado = str(e), "manual"
        except AssertionError as e:
            detalle, estado = str(e) or "falló una comprobación", "falla"
        except Exception as e:  # noqa: BLE001 - la revisión nunca se cae por una prueba
            ultima = traceback.extract_tb(e.__traceback__)[-1]
            detalle, estado = f"{type(e).__name__}: {e} ({Path(ultima.filename).name}:{ultima.lineno})", "falla"
        r = Resultado(area, nombre, estado, str(detalle), time.perf_counter() - inicio)
        resultados.append(r)
        marca = {"ok": "✓", "falla": "✗", "omitido": "·", "manual": "☝"}[estado]
        salida(f"{marca} [{area}] {nombre} ({r.seg:.1f}s){(' — ' + r.detalle) if r.detalle else ''}")
        sys.stdout.flush()
    return resultados


def resumen(resultados: list[Resultado]) -> str:
    cuenta = {e: sum(1 for r in resultados if r.estado == e) for e in ("ok", "falla", "omitido", "manual")}
    lineas = [f"\n===== {cuenta['ok']} bien · {cuenta['falla']} fallan · {cuenta['omitido']} omitidas · {cuenta['manual']} necesitan una persona ====="]
    areas = list(dict.fromkeys(r.area for r in resultados))
    for a in areas:
        rs = [r for r in resultados if r.area == a]
        lineas.append(f"{a:16} {sum(r.estado == 'ok' for r in rs):3} ✓  {sum(r.estado == 'falla' for r in rs):3} ✗  "
                      f"{sum(r.estado == 'omitido' for r in rs):3} ·  {sum(r.estado == 'manual' for r in rs):3} ☝")
    fallas = [r for r in resultados if r.estado == "falla"]
    if fallas:
        lineas.append("\nFALLAS:")
        lineas += [f"  ✗ [{r.area}] {r.nombre}: {r.detalle}" for r in fallas]
    return "\n".join(lineas)


def guardar(resultados: list[Resultado]) -> Path:
    """Suma al informe de logs/revision_completa.json: una prueba repetida reemplaza a la anterior, así se puede
    correr por áreas y al final hay un solo informe."""
    ruta = RAIZ / "logs" / "revision_completa.json"
    ruta.parent.mkdir(exist_ok=True)
    try:
        previo = {(r["area"], r["nombre"]): r for r in json.loads(ruta.read_text(encoding="utf-8"))}
    except (OSError, ValueError):
        previo = {}
    hora = time.strftime("%Y-%m-%d %H:%M")
    for r in resultados:
        previo[(r.area, r.nombre)] = {**r.__dict__, "hora": hora}
    ruta.write_text(json.dumps(list(previo.values()), ensure_ascii=False, indent=1), encoding="utf-8")
    return ruta


# ---------- núcleo de prueba: registro de herramientas con el Centinela real ----------

class Entorno:
    """Registro + Centinela reales (config/centinela.yaml), con un confirmador de prueba y los eventos capturados."""

    def __init__(self, confirmar: bool = True, modo: str = "consulta"):
        from axiom.centinela import Centinela
        from axiom.herramientas import Registro

        self.eventos: list[dict] = []
        self.preguntas: list[str] = []
        self.responde = confirmar
        bus = types.SimpleNamespace(emitir=lambda tipo, **d: self.eventos.append({"tipo": tipo, **d}))

        async def confirmador(detalle, _resumen):
            self.preguntas.append(detalle)
            return self.responde

        self.centinela = Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml", confirmador, bus)
        self.centinela.modo = modo
        self.registro = Registro(self.centinela, bus)
        self.cargados = self.registro.cargar_carpeta(RAIZ / "plugins")

    def ej(self, _herramienta: str, /, origen: str = "local", via: str = "", **args) -> str:
        """Ejecuta una herramienta como lo haría un cerebro (por el Centinela). Posicional-only para que una
        herramienta pueda tener un argumento llamado `nombre`."""
        return asyncio.run(self.registro.ejecutar(_herramienta, args, origen, via))

    def modulo(self, herramienta: str) -> dict:
        """Variables globales del plugin de esa herramienta (para apuntar rutas a una carpeta temporal)."""
        return self.registro.herramientas[herramienta].funcion.__globals__


_ENTORNO: Entorno | None = None


def entorno() -> Entorno:
    global _ENTORNO
    if _ENTORNO is None:
        _ENTORNO = Entorno()
    return _ENTORNO


def esperar(condicion, segundos: float = 10, cada: float = 0.2):
    fin = time.time() + segundos
    while time.time() < fin:
        valor = condicion()
        if valor:
            return valor
        time.sleep(cada)
    return None


# ---------- ventanas ----------

def ventanas() -> list[tuple[int, str]]:
    import win32gui

    salida = []
    win32gui.EnumWindows(lambda h, _: salida.append((h, win32gui.GetWindowText(h).replace("\u200b", "")))
                         if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) else None, None)
    return salida


def buscar_ventana(sub: str):
    q = sub.lower()
    return next(((h, t) for h, t in ventanas() if q in t.lower()), None)


def esperar_ventana(sub: str, segundos: float = 12):
    return esperar(lambda: buscar_ventana(sub), segundos)


def titulos() -> list[str]:
    return [t for _h, t in ventanas()]


@contextlib.contextmanager
def bloc_de_notas():
    """Un Bloc de notas propio, con archivo único. Entrega (hwnd, nombre sin extensión)."""
    nombre = f"prueba-ax-{os.getpid()}-{int(time.time())}"
    ruta = Path(tempfile.gettempdir()) / f"{nombre}.txt"
    ruta.write_text("hola", encoding="utf-8")
    p = subprocess.Popen(["notepad.exe", str(ruta)])
    try:
        v = esperar_ventana(nombre, 12)
        assert v, "no apareció el Bloc de notas de prueba"
        yield v[0], nombre
    finally:
        _matar_arbol(p.pid)
        time.sleep(0.3)
        ruta.unlink(missing_ok=True)


def _matar_arbol(pid: int) -> None:
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)


CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def pagina(titulo: str, cuerpo: str = "", script_en_body: str = "") -> str:
    """Una página data: con título propio. `script_en_body` va como atributos de <body> (ej. onkeydown="...")."""
    import urllib.parse

    html = f"<title>{titulo}</title><body {script_en_body}><h1>{titulo}</h1>{cuerpo}</body>"
    return "data:text/html," + urllib.parse.quote(html, safe="/:=;'\"()+,.- ")


@contextlib.contextmanager
def chrome_de_prueba(titulos_paginas: list[str], urls: list[str] | None = None, marca: str = "prueba-ax"):
    """Chrome con perfil temporal y páginas propias (data:). El tuyo no se toca. Entrega el directorio del perfil.
    `urls` reemplaza a las páginas simples cuando la prueba necesita una página con comportamiento.
    `marca`: texto que llevan todos los títulos (la ventana muestra el de la pestaña activa)."""
    if not Path(CHROME).exists():
        raise Omitir("no está Chrome")
    perfil = tempfile.mkdtemp(prefix="chrome-ax-")
    paginas = urls or [pagina(t) for t in titulos_paginas]
    subprocess.Popen([CHROME, f"--user-data-dir={perfil}", "--no-first-run", "--no-default-browser-check", "--new-window", *paginas])
    try:
        assert esperar_ventana(marca, 25), "Chrome de prueba no abrió"
        time.sleep(1.5)  # que carguen las demás pestañas
        yield perfil
    finally:
        _matar_chrome(perfil)


def _matar_chrome(perfil: str) -> None:
    import psutil

    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if p.info["name"] == "chrome.exe" and any(perfil in (a or "") for a in p.info["cmdline"] or []):
                p.kill()
        except psutil.Error:
            pass
    time.sleep(0.8)
    shutil.rmtree(perfil, ignore_errors=True)


def procesos_axiom() -> list[int]:
    import psutil

    return [p.pid for p in psutil.process_iter(["name", "cmdline"])
            if (p.info["name"] or "").lower() in ("pythonw.exe", "python.exe") and any("-m" in (a or "") for a in p.info["cmdline"] or [])
            and any(a == "axiom" for a in p.info["cmdline"] or [])]


def detener_axiom_real() -> int:
    """Cierra el AXIOM que esté corriendo (si no, retiene micrófono, atajos y el candado de instancia única)."""
    pids = procesos_axiom()
    for pid in pids:
        _matar_arbol(pid)
    time.sleep(2)
    return len(pids)


def lanzar_axiom_real() -> None:
    lnk = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "AXIOM.lnk"
    os.startfile(lnk)


def hablar_a_pantalla_completa() -> tuple[int, int]:
    """Tamaño físico de la pantalla principal (con la conciencia de DPI ya activa)."""
    with contextlib.suppress(Exception):
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    return ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
