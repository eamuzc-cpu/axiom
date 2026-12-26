"""Control de Windows (portado de tools/os_controller.py de v1)."""
import datetime
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
from typing import Annotated

from axiom import uia, ytmusic
from axiom.apps import DOMINIO, elegir_app  # noqa: F401  (elegir_app: lo prueban los tests desde este módulo)
from axiom.apps import abrir as abrir_algo
from axiom.apps import riesgo_abrir
from axiom.com import com_inicializado
from axiom.herramientas import herramienta
from axiom.musica import video_ya_abierto
from axiom.ventanas_win32 import al_frente as _al_frente
from axiom.ventanas_win32 import es_navegador  # noqa: F401  (lo prueban los tests desde este módulo)
from axiom.ventanas_win32 import teclas as _teclas
from axiom.ventanas_win32 import titulo as _titulo


_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")


@herramienta(riesgo="seguro")
def fecha_hora() -> str:
    """Devuelve la fecha y hora actuales del PC."""
    a = datetime.datetime.now()  # strftime usa el idioma del sistema (inglés en este PC)
    return f"{_DIAS[a.weekday()]} {a.day} de {_MESES[a.month - 1]} de {a.year}, {a:%H:%M}"


_DOMINIO = DOMINIO  # nombres de antes: los usan los tests y reproducir()


@herramienta(riesgo=lambda a, _c: riesgo_abrir(a.get("objetivo", "")))
def abrir(objetivo: Annotated[str, "Nombre del programa tal como sale en el menú Inicio (Steam, Discord, Bloc de notas), "
                                   "ruta de archivo/carpeta o URL completa (https://...)"]) -> str:
    """Abre un programa instalado, un archivo, una carpeta o una página web (en una pestaña nueva del navegador)."""
    return abrir_algo(objetivo)[1]


# ---------- cerrar pestañas y ventanas ----------

_CTRL, _TAB, _W = 0x11, 0x09, 0x57
MAX_PESTANAS = 60


def _de_axiom(h) -> bool:
    """Las ventanas de AXIOM mismo (el orbe, el chat, el visor): cerrar nunca las toca."""
    import win32gui
    import win32process

    try:
        return win32gui.GetWindowText(h).startswith("AXIOM") or win32process.GetWindowThreadProcessId(h)[1] == os.getpid()
    except Exception:
        return False


@herramienta(riesgo="vigilar")
def cerrar(texto: Annotated[str, "Parte del título de la pestaña o ventana, ej. 'Netflix', 'Bloc de notas', 'Google Chrome'"],
           todo: Annotated[bool, "true = cerrar el programa entero, todas sus ventanas y pestañas (ej. «cierra Chrome completo»)"] = False) -> str:
    """Cierra una pestaña del navegador (Chrome, Edge, Firefox) o una ventana de programa cuyo título
    contenga el texto. Busca también entre las pestañas que no están a la vista. Con todo=true cierra
    todas las ventanas que calcen (el navegador o programa completo). Si lo que dijo el usuario no calza
    claro con un título de `ventanas` («la ventana al CBD»: ¿cmd? ¿CPUStats?), pregúntale cuál antes:
    cerrar la equivocada puede perder trabajo sin guardar. Lo que AXIOM muestra en su visor o chat (una
    imagen, un video o un audio de ComfyUI) NO se cierra con esta: es mostrar_en_pantalla con cerrar=true."""
    import win32con
    import win32gui

    buscado = texto.lower().strip()
    if len(buscado) < 3:
        return "Dime una parte del título más larga (al menos 3 letras)."
    visibles = []
    win32gui.EnumWindows(lambda h, _: visibles.append(h) if win32gui.IsWindowVisible(h) and _titulo(h) else None, None)
    calzan = [h for h in visibles if buscado in _titulo(h).lower() and not _de_axiom(h)]
    if todo:  # el modelo cerraba Chrome pestaña por pestaña, 6 llamadas (visto)
        for h in calzan:
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)  # como la X: si hay algo sin guardar, el programa pregunta
        return (f"Cerré {len(calzan)} ventana(s): {', '.join(_titulo(h) for h in calzan)[:300]}." if calzan
                else f"No hay ninguna ventana con «{texto}».")
    if len(calzan) > 1:
        # 29/10: «cierra la imagen que abriste» -> cerrar("AXIOM") cerró una sesión de Claude Code y después la consola
        # de ComfyUI (las primeras que calzaban). Con varias candidatas no se adivina: se pregunta.
        nombres = "; ".join(f"«{_titulo(h)}»" for h in calzan[:6])
        return f"Hay {len(calzan)} ventanas con «{texto}»: {nombres}. No cerré ninguna: ¿cuál? Dime más del nombre."
    navegadores = [h for h in visibles if es_navegador(_titulo(h))]
    for h in calzan:  # 1) a la vista: pestaña activa de un navegador o ventana de programa
        titulo = _titulo(h)
        if h not in navegadores:
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)  # como la X: si hay algo sin guardar, el programa pregunta
            return f"Cerré la ventana «{titulo}»."
        if not _al_frente(h):
            return "No pude traer el navegador al frente para cerrar la pestaña. Ciérrala con Ctrl+W."
        _teclas(_CTRL, _W)
        return f"Cerré la pestaña «{titulo}»."
    if navegadores:  # 2) pestañas ocultas: UI Automation la elige sin recorrerlas en pantalla (antes, hasta 7 s de Ctrl+Tab)
        try:
            hallada = uia.seleccionar_pestana([(h, _titulo(h)) for h in navegadores], texto)
        except Exception:  # sin UI Automation queda el recorrido de antes
            hallada = None
        if hallada:
            h, nombre = hallada
            if _al_frente(h) and buscado in _titulo(h).lower():  # Ctrl+W solo con la pestaña buscada a la vista
                _teclas(_CTRL, _W)
                return f"Cerré la pestaña «{nombre}»."
    for h in navegadores:  # 3) respaldo: recorrerlas con Ctrl+Tab mirando el título
        if not _al_frente(h):
            return "No pude traer el navegador al frente para buscar la pestaña."
        inicial = _titulo(h)
        # shortcut: si dos pestañas tienen el mismo título que la inicial, la vuelta corta antes; basta para el uso por voz.
        for _ in range(MAX_PESTANAS):
            _teclas(_CTRL, _TAB)
            time.sleep(0.12)
            titulo = _titulo(h)
            if buscado in titulo.lower():
                _teclas(_CTRL, _W)
                return f"Cerré la pestaña «{titulo}»."
            if titulo == inicial:
                break
    return f"No encontré ninguna pestaña ni ventana con «{texto}». Usa ventanas para ver qué hay abierto."


# ---------- música ----------

_VIDEO = re.compile(r'"videoRenderer":\{"videoId":"([\w-]{11})"')  # el primer video real, no anuncios


def primer_video(html: str) -> str | None:
    m = _VIDEO.search(html)
    return m.group(1) if m else None


@herramienta(riesgo="vigilar")
def reproducir(busqueda: Annotated[str, "Artista, canción o álbum, ej. 'Don Toliver' o 'Thriller Michael Jackson'"],
               donde: Annotated[str, "youtube_music o youtube"] = "youtube_music") -> str:
    """Busca y reproduce música o un video NUEVO: con YouTube Music de escritorio instalada, la música va a esa app (la
    abre si está cerrada); un video (donde=youtube) se abre en otra pestaña del navegador. Para darle play o pausa a
    un video que YA está abierto, no es esta: es musica con donde=video."""
    if donde != "youtube" and ytmusic.EXE_APP.exists():  # el usuario pidió: música solo en la app, nunca el navegador
        try:
            return ytmusic.YouTubeMusic().reproducir(busqueda)
        except ytmusic.NoDisponible as e:
            return str(e)
        except RuntimeError as e:
            return f"No pude con YouTube Music: {e}"
    q = urllib.parse.quote_plus(busqueda)
    pedido = urllib.request.Request(f"https://www.youtube.com/results?search_query={q}",
                                    headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept-Language": "es-CL"})
    try:
        with urllib.request.urlopen(pedido, timeout=10) as r:
            html = r.read().decode("utf-8", "replace")
        video = primer_video(html)
    except OSError:
        html, video = "", None
    musica = donde != "youtube"
    if video and not musica:  # ya abierto en una pestaña: al frente y play, no otra pestaña igual (29/10)
        titulo = re.search(r'"videoId":"' + re.escape(video) + r'".*?"title":\{"runs":\[\{"text":"(.*?)"\}', html)
        ya = video_ya_abierto(titulo.group(1)) if titulo else None
        if ya:
            return ya
    base = "https://music.youtube.com" if musica else "https://www.youtube.com"
    if video:
        os.startfile(f"{base}/watch?v={video}")
        return f"Abrí «{busqueda}» en {'YouTube Music' if musica else 'YouTube'}; empieza a sonar solo (si Chrome lo bloquea, hay que darle play)."
    os.startfile(f"{base}/search?q={q}" if musica else f"{base}/results?search_query={q}")
    return f"Abrí la búsqueda de «{busqueda}», pero no pude elegir un resultado: el usuario debe hacer clic en uno."


@herramienta(riesgo="seguro")
def volumen(porcentaje: Annotated[int, "0 a 100; usa -1 para solo consultar el volumen actual"] = -1,
            cambio: Annotated[int, "Para subir o bajar desde el actual: 10 = subir 10, -10 = bajar 10"] = 0,
            silenciar: Annotated[str, "si = silenciar, no = activar el sonido; vacío = no tocar"] = "") -> str:
    """Consulta o ajusta el volumen maestro del sistema (fijo con porcentaje, o relativo con cambio), o lo silencia."""
    from pycaw.utils import AudioUtilities

    def trabajo() -> str:  # función aparte: sus objetos COM se sueltan antes de cerrar COM
        parlantes = AudioUtilities.GetSpeakers()
        if silenciar in ("si", "no"):  # explícito: «silencia» con el sonido ya silenciado no lo vuelve a activar
            parlantes.EndpointVolume.SetMute(silenciar == "si", None)
            return "Sonido silenciado." if silenciar == "si" else "Sonido activado."
        if cambio:
            parlantes.volume_percent = max(0, min(100, round(parlantes.volume_percent) + cambio))
            return f"Volumen en {parlantes.volume_percent:.0f}%."
        if porcentaje < 0:
            return f"Volumen actual: {round(parlantes.volume_percent)}%."
        parlantes.volume_percent = max(0, min(100, porcentaje))
        return f"Volumen en {parlantes.volume_percent:.0f}%."

    with com_inicializado():
        return trabajo()


@herramienta(riesgo="seguro")
def ventanas() -> str:
    """Lista los títulos de las ventanas abiertas y visibles."""
    import win32gui

    titulos = []
    win32gui.EnumWindows(lambda h, _: titulos.append(win32gui.GetWindowText(h)) if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) else None, None)
    return "\n".join(titulos[:40]) or "No hay ventanas visibles."


@herramienta(riesgo="seguro")
def enfocar_ventana(titulo: Annotated[str, "Parte del título de la ventana"]) -> str:
    """Trae al frente la primera ventana cuyo título contiene el texto dado."""
    import win32con
    import win32gui

    encontradas = []
    win32gui.EnumWindows(lambda h, _: encontradas.append(h) if win32gui.IsWindowVisible(h) and titulo.lower() in win32gui.GetWindowText(h).lower() else None, None)
    if not encontradas:
        return f"No hay ninguna ventana con '{titulo}' en el título."
    win32gui.ShowWindow(encontradas[0], win32con.SW_RESTORE)
    win32gui.SetForegroundWindow(encontradas[0])
    return f"Ventana '{win32gui.GetWindowText(encontradas[0])}' al frente."


@herramienta(riesgo="seguro")
def estado_gpu() -> str:
    """VRAM usada/total, uso y temperatura de la GPU NVIDIA."""
    campos = "name,memory.used,memory.total,utilization.gpu,temperature.gpu"
    salida = subprocess.run(["nvidia-smi", f"--query-gpu={campos}", "--format=csv,noheader,nounits"],
                            capture_output=True, text=True, timeout=5, check=True).stdout
    nombre, usada, total, uso, temp = (v.strip() for v in salida.split(","))
    return f"{nombre}: VRAM {usada}/{total} MB, uso {uso}%, {temp} °C."


@herramienta(riesgo=lambda args, centinela: centinela.clasificar_comando(args.get("comando", "")))
def powershell(comando: Annotated[str, "Comando de PowerShell"], segundos: int = 30) -> str:
    """Ejecuta un comando de PowerShell y devuelve su salida. Úsala solo si ninguna otra
    herramienta sirve. Los comandos de lectura (Get-*) corren directo; el resto pide confirmación."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", comando],
                           capture_output=True, text=True, timeout=segundos, encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return f"Cancelado: pasó de {segundos} s."
    return ((r.stdout or "") + (r.stderr or "")).strip() or "(sin salida)"
