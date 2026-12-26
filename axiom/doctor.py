"""python -m axiom --doctor: revisa instalación y configuración y dice cómo
arreglar cada cosa (idea de `jarvis doctor` de OpenJarvis). Solo lee: no
instala, no descarga, no cambia nada."""
import importlib
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

from axiom import config

_BIEN, _AVISO, _MAL = "\033[92m✓\033[0m", "\033[93m!\033[0m", "\033[91m✗\033[0m"
DEPENDENCIAS = {
    "openai": "cerebros local y Gemini", "claude_agent_sdk": "cerebro Claude", "faster_whisper": "transcripción",
    "sounddevice": "micrófono", "webrtcvad": "detección de voz", "edge_tts": "voz online", "PyQt6": "HUD",
    "mcp": "servidores MCP", "telegram": "Telegram", "pypdf": "leer PDF", "docx": "Word", "openpyxl": "Excel",
    "PIL": "capturas de pantalla", "browser_use": "navegar", "win32api": "control de Windows", "pycaw": "volumen",
}


class Informe:
    def __init__(self):
        self.malos = 0

    def __call__(self, estado: str, texto: str, arreglo: str = "") -> None:
        self.malos += estado == _MAL
        print(f" {estado} {texto}" + (f"\n     → {arreglo}" if arreglo else ""))


def _responde(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


def doctor(raiz: Path) -> int:
    load_dotenv(raiz / ".env")
    cfg = config.cargar(raiz)
    r = Informe()

    print("\nPython y dependencias")
    r(_BIEN if sys.version_info >= (3, 11) else _MAL, f"Python {sys.version.split()[0]}", "" if sys.version_info >= (3, 11) else "usa 3.11 o más nuevo")
    faltan = []
    for modulo, para in DEPENDENCIAS.items():
        try:
            importlib.import_module(modulo)
        except Exception:
            faltan.append(f"{modulo} ({para})")
    r(_MAL if faltan else _BIEN, f"dependencias: {'faltan ' + ', '.join(faltan) if faltan else 'todas instaladas'}",
      "uv pip install --python .venv\\Scripts\\python.exe -r requirements.txt" if faltan else "")

    print("\nCerebros")
    for nombre, c in cfg["cerebros"].items():
        if c["tipo"] == "claude":
            claude = shutil.which("claude")
            r(_BIEN if claude else _MAL, f"claude: {'Claude Code en ' + claude if claude else 'no encuentro el comando claude'}",
              "" if claude else "instala Claude Code e inicia sesión (claude), o define ANTHROPIC_API_KEY")
            if os.environ.get("ANTHROPIC_API_KEY"):
                r(_AVISO, "ANTHROPIC_API_KEY definida: Claude factura por API, no por tu suscripción")
        elif c.get("clave_env"):
            ok = bool(os.environ.get(c["clave_env"]))
            r(_BIEN if ok else _MAL, f"{nombre}: {c['clave_env']} {'definida' if ok else 'falta'}", "" if ok else f"agrégala a {raiz / '.env'}")
        else:
            exe = Path(c["arranque"][0]) if c.get("arranque") else None
            if exe and not exe.exists():
                r(_MAL, f"{nombre}: no existe {exe}", "corrige cerebros.local.arranque en config/axiom.yaml")
                continue
            preset = raiz / "config" / "llama-axiom.ini"
            secciones = {}
            actual = None
            for linea in preset.read_text(encoding="utf-8").splitlines() if preset.exists() else []:
                if linea.startswith("[") and linea.strip().endswith("]"):
                    actual = linea.strip()[1:-1]
                elif actual and "=" in linea and not linea.lstrip().startswith(";"):
                    k, v = (s.strip() for s in linea.split("=", 1))
                    secciones.setdefault(actual, {})[k] = v
            modelo = secciones.get(c["modelo"], {})
            faltan_archivos = [v for k, v in modelo.items() if k in ("model", "chat-template-file", "mmproj") and not Path(v).exists()]
            if not modelo:
                r(_MAL, f"{nombre}: el modelo '{c['modelo']}' no está en config/llama-axiom.ini")
            elif faltan_archivos:
                r(_MAL, f"{nombre}: faltan archivos: {', '.join(faltan_archivos)}")
            else:
                arriba = _responde(c["base_url"].removesuffix("/v1") + "/health")
                r(_BIEN, f"{nombre}: {c['modelo']} listo ({'servidor corriendo' if arriba else 'AXIOM lo levanta al primer pedido'})")

    print("\nVoz")
    try:
        import sounddevice as sd

        from axiom.voz.microfono import microfonos, resolver

        elegido = cfg.get("voz", {}).get("microfono")
        conectados = microfonos()
        if not conectados:
            r(_MAL, "Windows no ve ningún micrófono conectado",
              "enciende o conecta los audífonos / la webcam; AXIOM reintenta solo cada 5 s")
        elif elegido and resolver(elegido) is None:
            r(_AVISO, f"el micrófono elegido «{elegido}» no está conectado: se usa el de Windows",
              f"conéctalo, o elige uno de: {', '.join(conectados)} (Configuración > Voz)")
        else:
            info = sd.query_devices(resolver(elegido), "input")
            r(_BIEN, f"micrófono: {info['name']}")
            otros = [n for n in conectados if "webcam" not in n.lower()]
            if "webcam" in info["name"].lower() and otros:
                r(_AVISO, "es el de la webcam: capta todo el cuarto y transcribe peor",
                  f"elige «{otros[0]}» en Configuración > Voz")
    except Exception as e:
        r(_MAL, f"micrófono: {e}", "revisa Configuración > Privacidad > Micrófono, o voz.microfono en la config")
    stt = cfg.get("voz", {}).get("stt", {})
    modelo_stt = stt.get("modelo", "small")
    descargado = any((Path.home() / ".cache" / "huggingface" / "hub").glob(f"models--*--faster-whisper-{modelo_stt}"))
    r(_BIEN if descargado else _AVISO, f"Whisper '{modelo_stt}' {'descargado' if descargado else 'se descargará al primer uso (0,5-1,6 GB)'}")
    if stt.get("dispositivo") == "cuda" and importlib.util.find_spec("nvidia.cublas") is None:
        r(_MAL, "transcripción en GPU sin cuBLAS de CUDA 12 (caerá a small en CPU)",
          "uv pip install --python .venv\\Scripts\\python.exe nvidia-cublas-cu12 nvidia-cudnn-cu12")
    r(_BIEN, "palmadas: si no responden bien, Configuración > Voz > Calibrar palmadas")

    print("\nServicios")
    r(_BIEN if _responde("http://127.0.0.1:8188/system_stats") else _AVISO,
      "ComfyUI " + ("corriendo en :8188" if _responde("http://127.0.0.1:8188/system_stats") else "apagado (solo hace falta para generar imágenes)"))
    tg, permitido = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_ALLOWED_CHAT_ID")
    if tg and not permitido:
        r(_AVISO, "Telegram sin TELEGRAM_ALLOWED_CHAT_ID: el bot no ejecutará nada", "escríbele al bot: te responde tu chat_id")
    else:
        r(_BIEN, f"Telegram {'activo' if tg else 'apagado (opcional)'}")
    from axiom.claude_code import ganchos_instalados

    if ganchos_instalados():
        r(_BIEN, "Claude Code: ganchos instalados (AXIOM ve cuándo termina, pide permiso o falla)")
    else:
        r(_AVISO, "Claude Code: faltan los ganchos (AXIOM puede escribirle, pero no sabe cuándo termina)",
          ".venv\\Scripts\\python.exe -m axiom.claude_code instalar")
    correo = [n for n in ("EMAIL_ADDRESS", "EMAIL_PASSWORD", "EMAIL_IMAP_HOST", "EMAIL_SMTP_HOST") if not os.environ.get(n)]
    r(_AVISO if 0 < len(correo) < 4 else _BIEN, "correo " + ("configurado" if not correo else "apagado (opcional)" if len(correo) == 4 else f"incompleto: falta {', '.join(correo)}"))

    print("\nExtensiones")
    from axiom.centinela import Centinela
    from axiom.habilidades import Habilidades
    from axiom.herramientas import Registro

    errores = []
    registro = Registro(Centinela.desde_yaml(raiz / "config" / "centinela.yaml"))
    registro.bus = type("B", (), {"emitir": lambda self, _t, **d: errores.append(d.get("texto", ""))})()
    cargados = registro.cargar_carpeta(raiz / "plugins", cfg.get("plugins", "*"))
    r(_MAL if errores else _BIEN, f"plugins: {', '.join(cargados)} ({len(registro.herramientas)} herramientas)", "; ".join(errores))
    habilidades = Habilidades(raiz / "skills", registro.bus)
    r(_BIEN, f"habilidades: {', '.join(habilidades.indice) or 'ninguna'}")
    mcp = raiz / "config" / "mcp.json"
    servidores = json.loads(mcp.read_text(encoding="utf-8")).get("mcpServers", {}) if mcp.exists() else {}
    for nombre, s in servidores.items():
        ok = bool(shutil.which(s.get("command", ""))) or Path(s.get("command", "")).exists()
        r(_BIEN if ok else _MAL, f"MCP {nombre}: {s.get('command')}", "" if ok else "no encuentro ese comando; ¿está instalado y en el PATH?")
    if not servidores:
        r(_BIEN, "MCP: ninguno configurado (config/mcp.json)")
    boveda = Path(cfg.get("memoria", {}).get("boveda", raiz.parent))
    r(_BIEN if boveda.exists() else _MAL, f"bóveda de Obsidian: {boveda}", "" if boveda.exists() else "corrige memoria.boveda en la config")

    print(f"\n{'Todo en orden.' if not r.malos else f'{r.malos} problema(s) para arreglar.'}\n")
    return 1 if r.malos else 0


def inicio_windows(raiz: Path, activar: bool) -> str:
    """Crea o borra el acceso directo en la carpeta Inicio de Windows (pythonw: sin consola)."""
    acceso = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "AXIOM.lnk"
    if not activar:
        acceso.unlink(missing_ok=True)
        return "AXIOM ya no arranca con Windows."
    destino = raiz / ".venv" / "Scripts" / "pythonw.exe"
    script = (f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{acceso}'); $s.TargetPath = '{destino}'; "
              f"$s.Arguments = '-m axiom'; $s.WorkingDirectory = '{raiz}'; $s.Description = 'AXIOM'; "
              f"$s.IconLocation = '{raiz / 'assets' / 'axiom.ico'},0'; $s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True)
    return f"AXIOM arrancará con Windows ({acceso})."
