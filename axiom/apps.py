"""Abrir «lo que sea» como lo pide una persona: un programa por su nombre (Steam, Obsidian), un archivo,
una carpeta o una página web. Lo usan la herramienta `abrir` y los modos de trabajo (`modo`)."""
import json
import os
import re
import subprocess
import unicodedata
from pathlib import Path

DOMINIO = re.compile(r"(www\.)?[\w-]+(\.[\w-]+)*\.(com|cl|org|net|io|ai|dev|app|tv|es|me|co)(/\S*)?", re.I)

# Lo que ejecuta código al abrirlo (también lo usa puerta_telegram: lo guarda, pero no lo abre).
PELIGROSOS = {".exe", ".msi", ".bat", ".cmd", ".com", ".scr", ".ps1", ".psm1", ".vbs", ".vbe", ".js", ".jse", ".wsf",
              ".wsh", ".hta", ".lnk", ".reg", ".cpl", ".jar", ".dll", ".sys", ".pif", ".appx", ".msix", ".iso", ".img",
              ".py", ".pyw", ".msc", ".url", ".chm", ".application", ".appref-ms", ".msp", ".scf", ".vhd", ".vhdx"}
_ESQUEMAS = {"http", "https", "mailto", "ms-settings"}


def extension(ruta: str) -> str:
    """La extensión que ve Windows: «x.bat.», «x.bat » y «x.bat::$DATA» son un .bat."""
    nombre = re.split(r"[\\/]", str(ruta).strip().strip("\"'"))[-1].split(":")[0].rstrip(" .")
    return Path(nombre).suffix.lower()


def _instalado(ruta: str) -> bool:
    """Un .exe que existe en las carpetas donde Windows instala programas."""
    try:
        real = Path(ruta).resolve()
        bases = [Path(os.environ[v]) / extra for v, extra in (("ProgramFiles", ""), ("ProgramFiles(x86)", ""), ("LOCALAPPDATA", "Programs"))
                 if os.environ.get(v)]
        return real.suffix.lower() == ".exe" and real.is_file() and any(real.is_relative_to(b.resolve()) for b in bases)
    except (OSError, ValueError):
        return False


def riesgo_abrir(objetivo: str) -> str:
    """vigilar: programas por su nombre, páginas, carpetas y documentos. preguntar: lo que ejecutaría código por su ruta,
    lo que está en otro equipo (\\\\servidor) y los esquemas raros: una página o un correo podrían pedirlo."""
    texto = str(objetivo).strip().strip("\"'")
    if DOMINIO.fullmatch(texto):
        return "vigilar"
    esquema = re.match(r"([a-z][a-z0-9+.-]+):", texto, re.I)  # dos letras o más: «C:» es una unidad
    if esquema:
        return "vigilar" if esquema.group(1).lower() in _ESQUEMAS else "preguntar"
    if texto[:2].replace("/", "\\") == "\\\\":
        return "preguntar"
    if extension(texto) in PELIGROSOS:
        return "vigilar" if _instalado(texto) else "preguntar"
    if re.search(r"[\\/]", texto) and not extension(texto) and not Path(texto).expanduser().exists():
        return "preguntar"  # «C:\x\programa»: Windows le agrega el .exe o el .bat
    return "vigilar"


def plano(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.lower().strip())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def elegir_app(apps: list[dict], consulta: str) -> dict | None:
    """Entre las apps del menú Inicio (Get-StartApps): nombre igual, si no la que empieza así, si no la que lo contiene.
    Entre varias, la de nombre más corto ("Steam" antes que "Steam Support Center")."""
    q = plano(consulta).removeprefix("la app ").removeprefix("app ")
    for calza in (lambda n: n == q, lambda n: n.startswith(q), lambda n: q in n):
        halladas = [a for a in apps if calza(plano(a.get("Name", "")))]
        if halladas:
            return min(halladas, key=lambda a: len(a["Name"]))
    return None


def apps_del_inicio() -> list[dict]:
    comando = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
    salida = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", comando], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=20,
                            creationflags=subprocess.CREATE_NO_WINDOW).stdout
    datos = json.loads(salida or "[]")
    return datos if isinstance(datos, list) else [datos]


def abrir(objetivo: str, apps=None) -> tuple[bool, str]:
    """(abrió, mensaje). `apps` = lista del menú Inicio ya leída (para abrir varias cosas sin releerla)."""
    if DOMINIO.fullmatch(objetivo):
        objetivo = "https://" + objetivo
    try:
        os.startfile(objetivo)
        return True, f"Abriendo {objetivo}."
    except OSError:
        pass
    # Programas que Windows no conoce por nombre (Steam, Antigravity, apps de la Tienda): están en el menú Inicio.
    app = elegir_app(apps if apps is not None else apps_del_inicio(), objetivo)
    if app:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app['AppID']}"])
        return True, f"Abriendo {app['Name']}."
    # Antes caía a un shell que fallaba en silencio y el modelo creía que abrió (visto con "youtube music").
    return False, (f"No encontré '{objetivo}': no es un programa del menú Inicio ni un archivo. "
                   "Si es un sitio web, usa su URL (ej. https://music.youtube.com).")
