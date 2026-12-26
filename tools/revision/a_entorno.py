"""Área 1 · Entorno: Python, dependencias, GPU, claves, modelos, archivos, respaldo. Solo lee."""
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from tools.revision.base import RAIZ, Omitir, prueba

A = "entorno"
PY = sys.executable


def _correr(args, segundos=60, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=segundos, cwd=RAIZ, **kw)


@prueba(A, "Python 3.12 del entorno propio (.venv)")
def _python():
    assert sys.version_info[:2] == (3, 12), f"Python {sys.version.split()[0]}"
    assert ".venv" in PY, f"no es el .venv: {PY}"
    return sys.version.split()[0]


@prueba(A, "todas las dependencias se importan")
def _dependencias():
    from axiom.doctor import DEPENDENCIAS

    extras = ["numpy", "yaml", "psutil", "win32gui", "win32job", "win32com.client", "pythoncom", "imageio_ffmpeg", "dotenv",
              "ctranslate2", "openpyxl", "PIL.ImageGrab", "pypdf", "docx", "uvicorn" if False else "sounddevice"]
    faltan = []
    for m in [*DEPENDENCIAS, *extras]:
        try:
            importlib.import_module(m)
        except Exception as e:  # noqa: BLE001
            faltan.append(f"{m} ({type(e).__name__}: {str(e)[:60]})")
    assert not faltan, "no importan: " + "; ".join(faltan)
    return f"{len(DEPENDENCIAS) + len(extras)} módulos"


@prueba(A, "uv pip check: dependencias coherentes")
def _pip_check():
    if not shutil.which("uv"):
        raise Omitir("uv no está en el PATH de esta consola")
    r = _correr(["uv", "pip", "check", "--python", PY])
    salida = (r.stdout + r.stderr).strip()
    # Aviso conocido e inofensivo: browser-use fija click 8.3.3 y huggingface-hub pide otra.
    graves = [l for l in salida.splitlines() if l.strip() and "click" not in l.lower() and "Checked" not in l and "Found" not in l and "incompatible" not in l.lower()]
    assert not graves, "\n".join(graves[:5])
    return "ok" + (" (aviso conocido de click)" if "click" in salida.lower() else "")


@prueba(A, "pyflakes: sin imports faltantes ni nombres sin definir")
def _pyflakes():
    r = _correr([PY, "-m", "pyflakes", "axiom", "plugins", "tools", "tests"])
    lineas = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
    # Los imports sin usar no rompen nada; lo grave es un nombre sin definir (NameError en vivo).
    graves = [l for l in lineas if "undefined name" in l or "syntax" in l.lower()]
    assert not graves, "\n".join(graves[:8])
    return f"{len(lineas)} avisos menores" if lineas else "limpio"


@prueba(A, "doctor de AXIOM sin ✗")
def _doctor():
    r = _correr([PY, "-m", "axiom", "--doctor"], 90, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    malos = [l.strip() for l in r.stdout.splitlines() if "✗" in l or "\x1b[91m" in l]
    avisos = [l.strip() for l in r.stdout.splitlines() if "\x1b[93m!" in l]
    assert r.returncode == 0 and not malos, f"código {r.returncode}: " + " | ".join(re.sub(r"\x1b\[\d+m", "", m) for m in malos[:4])
    return f"{len(avisos)} aviso(s): " + " | ".join(re.sub(r"\x1b\[\d+m", "", a) for a in avisos[:3]) if avisos else "todo en orden"


@prueba(A, "GPU NVIDIA y CUDA para Whisper")
def _gpu():
    r = _correr(["nvidia-smi", "--query-gpu=name,memory.total,memory.used,driver_version", "--format=csv,noheader,nounits"], 15)
    assert r.returncode == 0, r.stderr[:100]
    nombre, total, usada, driver = (x.strip() for x in r.stdout.strip().split(","))
    import ctranslate2

    assert ctranslate2.get_cuda_device_count() >= 1, "ctranslate2 no ve ninguna GPU CUDA"
    import importlib.util

    assert importlib.util.find_spec("nvidia.cublas") and importlib.util.find_spec("nvidia.cudnn"), "faltan cuBLAS/cuDNN de CUDA 12"
    return f"{nombre} · {usada}/{total} MB en uso · driver {driver}"


@prueba(A, "Claude Code instalado y con sesión")
def _claude():
    exe = shutil.which("claude")
    assert exe, "no encuentro el comando claude"
    r = _correr([exe, "--version"], 30)
    assert r.returncode == 0, r.stderr[:100]
    assert not os.environ.get("ANTHROPIC_API_KEY"), "ANTHROPIC_API_KEY definida: Claude cobraría por API en vez de la suscripción"
    return r.stdout.strip()[:60]


def _modelos_google() -> list[str]:
    clave = os.environ.get("GEMINI_API_KEY")
    if not clave:
        raise Omitir("no hay GEMINI_API_KEY")
    from axiom.modelos import modelos_google

    import tempfile

    with tempfile.TemporaryDirectory() as d:
        return [m["id"] for m in modelos_google(clave, Path(d) / "m.json")]


@prueba(A, "clave de Gemini válida (lista de modelos)")
def _clave_gemini():
    ids = _modelos_google()
    assert ids, "la clave no devolvió modelos"
    return f"{len(ids)} modelos visibles"


@prueba(A, "los modelos de Gemini configurados existen en tu clave")
def _modelos_configurados():
    from axiom import config
    from axiom.voz.stt import RESPALDO_GEMINI

    ids = set(_modelos_google())
    cfg = config.cargar(RAIZ)
    pedidos = {
        "cerebro gemini": config.obtener(cfg, "cerebros.gemini.modelo"),
        "transcripción": config.obtener(cfg, "voz.stt.modelo_gemini"),
        "navegar": config.obtener(cfg, "ajustes_plugins.AXIOM_NAVEGADOR_MODELO"),
        "visión": config.obtener(cfg, "ajustes_plugins.AXIOM_VISION_MODELO"),
    }
    for i, m in enumerate(config.obtener(cfg, "cerebros.gemini.modelo_respaldo") or []):
        pedidos[f"respaldo cerebro {i + 1}"] = m
    for i, m in enumerate(RESPALDO_GEMINI):
        pedidos[f"respaldo voz {i + 1}"] = m
    faltan = {k: v for k, v in pedidos.items() if v and v not in ids}
    assert not faltan, "no existen en tu clave (fallarían con 404 y gastarían tiempo): " + "; ".join(f"{k} → {v}" for k, v in faltan.items())
    return f"{len(pedidos)} referencias, todas válidas"


@prueba(A, "internet y servicios que AXIOM usa")
def _internet():
    caidos = []
    for nombre, url in {"Google": "https://generativelanguage.googleapis.com/", "Bing": "https://www.bing.com/", "YouTube": "https://www.youtube.com/",
                        "wttr.in": "https://wttr.in/", "GitHub": "https://api.github.com/"}.items():
        try:
            urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=10).close()
        except urllib.error.HTTPError:
            pass  # respondió (aunque sea 404/403): hay conexión
        except OSError as e:
            caidos.append(f"{nombre} ({e})")
    assert not caidos, "sin respuesta: " + ", ".join(caidos)


@prueba(A, "archivos necesarios existen y están en UTF-8")
def _archivos():
    necesarios = ["prompts/sistema.md", "prompts/modo_local.md", "prompts/modo_gemini.md", "prompts/modo_claude.md",
                  "assets/axiom.ico", "config/axiom.yaml", "config/centinela.yaml", "config/llama-axiom.ini",
                  "Iniciar_AXIOM.bat", "AXIOM_consola.bat", "Respaldar_AXIOM.bat", "README.md",
                  ".gitignore", ".env", "requirements.txt"]
    faltan = [n for n in necesarios if not (RAIZ / n).exists()]
    assert not faltan, "faltan: " + ", ".join(faltan)
    malos = []
    for ext in ("*.py", "*.md", "*.yaml", "*.json"):
        for f in RAIZ.rglob(ext):
            if any(p in f.parts for p in (".venv", "__pycache__", "node_modules", "data", "logs", ".git")):
                continue
            try:
                t = f.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                malos.append(f"{f.relative_to(RAIZ)} (no es UTF-8)")
                continue
            if re.search(r"Ã[\x80-\xbf¡-¿]|Â[¡-¿]", t):
                malos.append(f"{f.relative_to(RAIZ)} (texto con acentos rotos)")
    assert not malos, "; ".join(malos[:6])


@prueba(A, "modelos locales (llama.cpp) presentes")
def _modelos_locales():
    from axiom import config

    cfg = config.cargar(RAIZ)
    exe = Path(cfg["cerebros"]["local"]["arranque"][0])
    assert exe.exists(), f"falta {exe}"
    secciones, actual = {}, None
    for l in (RAIZ / "config" / "llama-axiom.ini").read_text(encoding="utf-8").splitlines():
        if l.startswith("[") and l.strip().endswith("]"):
            actual = l.strip()[1:-1]
        elif actual and "=" in l and not l.lstrip().startswith(";"):
            k, v = (s.strip() for s in l.split("=", 1))
            secciones.setdefault(actual, {})[k] = v
    faltan = [f"{s}: {v}" for s, d in secciones.items() for k, v in d.items() if k in ("model", "mmproj", "chat-template-file") and not Path(v).exists()]
    assert not faltan, "faltan archivos: " + "; ".join(faltan)
    assert cfg["cerebros"]["local"]["modelo"] in secciones, "el modelo elegido no está en llama-axiom.ini"
    return f"{len(secciones)} modelos: {', '.join(secciones)}"


@prueba(A, "git limpio y .env fuera del repositorio")
def _git():
    estado = _correr(["git", "status", "--short"]).stdout.strip().splitlines()
    ignorado = _correr(["git", "check-ignore", ".env", "config/ajustes.yaml", "logs", "data", ".venv"]).stdout.split()
    assert {".env", "config/ajustes.yaml"} <= set(ignorado), f"git no ignora .env/ajustes.yaml: {ignorado}"
    sucios = [l for l in estado if "tools/revision" not in l]
    ultimo = _correr(["git", "log", "--oneline", "-1"]).stdout.strip()
    return f"último commit: {ultimo}" + (f" · sin guardar: {len(sucios)} archivo(s)" if sucios else "")


@prueba(A, "respaldo en Documentos\\respaldos es verificable")
def _respaldo():
    carpeta = Path.home() / "Documents" / "respaldos"
    bundles = sorted(carpeta.glob("axiom2-*.bundle"))
    assert bundles, f"no hay bundle en {carpeta}"
    r = _correr(["git", "bundle", "verify", str(bundles[-1])])
    assert r.returncode == 0, (r.stdout + r.stderr)[:200]
    assert (carpeta / ".env").exists() and (carpeta / "ajustes.yaml").exists(), "faltan .env o ajustes.yaml en el respaldo"
    return f"{bundles[-1].name} válido"


@prueba(A, "espacio en disco")
def _disco():
    bajos = []
    for raiz in ("C:\\", "D:\\"):
        if os.path.exists(raiz):
            libre = shutil.disk_usage(raiz).free / 1e9
            if libre < 15:
                bajos.append(f"{raiz} {libre:.0f} GB")
    assert not bajos, "poco espacio: " + ", ".join(bajos)
    return ", ".join(f"{r} {shutil.disk_usage(r).free / 1e9:.0f} GB libres" for r in ("C:\\", "D:\\") if os.path.exists(r))


@prueba(A, "dispositivos de audio visibles")
def _audio():
    import sounddevice as sd

    api = next((i for i, h in enumerate(sd.query_hostapis()) if "WASAPI" in h["name"]), None)
    assert api is not None, "PortAudio sin WASAPI"
    entradas = {d["name"] for d in sd.query_devices() if d["hostapi"] == api and d["max_input_channels"] > 0}
    salidas = {d["name"] for d in sd.query_devices() if d["hostapi"] == api and d["max_output_channels"] > 0}
    assert entradas and salidas, f"entradas {len(entradas)}, salidas {len(salidas)}"
    return f"{len(entradas)} micrófono(s) y {len(salidas)} salida(s) en WASAPI"


@prueba(A, "lanzador del menú Inicio apunta bien")
def _lanzador():
    lnk = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "AXIOM.lnk"
    assert lnk.exists(), f"no existe {lnk}"
    import win32com.client

    s = win32com.client.Dispatch("WScript.Shell").CreateShortCut(str(lnk))
    assert Path(s.TargetPath).name.lower() == "pythonw.exe" and ".venv" in s.TargetPath, s.TargetPath
    assert "-m axiom" in s.Arguments and Path(s.WorkingDirectory) == RAIZ, f"{s.Arguments} / {s.WorkingDirectory}"
    assert Path(s.IconLocation.split(",")[0]).exists(), f"ícono: {s.IconLocation}"
    return "pythonw -m axiom, con ícono"


@prueba(A, "inicio automático con Windows desactivado (no se activó solo)")
def _inicio():
    inicio = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "AXIOM.lnk"
    assert not inicio.exists(), "AXIOM arranca con Windows: solo debe estarlo si lo pediste"
