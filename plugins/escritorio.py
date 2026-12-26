"""Escritorio: multimedia, ventanas, pestañas, energía, procesos, red, disco, capturas, portapapeles,
winget, modos de trabajo, juegos de Steam, volumen por programa, clima, noticias, historial y respaldo.
(Pedidas por el usuario el 15/10/2026 en la lista de herramientas.)"""
import ctypes
import json
import os
import re
import shutil
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Annotated

from axiom.apps import abrir as abrir_algo
from axiom.apps import apps_del_inicio
from axiom.com import com_inicializado
from axiom import carpetas, uia
from axiom.apps import plano
from axiom.herramientas import herramienta
from axiom.modos import guardar_modos, leer_modos
from axiom.musica import video_ya_abierto
from axiom.ventanas_win32 import al_frente as _al_frente
from axiom.ventanas_win32 import buscar as _buscar
from axiom.ventanas_win32 import navegadores
from axiom.ventanas_win32 import teclas as _teclas
from axiom.ventanas_win32 import titulo as titulo_ventana

RAIZ = Path(__file__).resolve().parents[1]


def _ocultos(args: list[str], segundos: int = 30) -> str:
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=segundos)
    return ((r.stdout or "") + (r.stderr or "")).strip()


def _navegador():
    return next(iter(navegadores()), None)


# ---------- multimedia ----------

_MEDIA = {"pausa": 0xB3, "seguir": 0xB3, "siguiente": 0xB0, "anterior": 0xB1, "detener": 0xB2, "silenciar": 0xAD}


@herramienta(riesgo="seguro")
def multimedia(accion: Annotated[str, "pausa, seguir, siguiente, anterior, detener o silenciar"]) -> str:
    """Controla lo que suene o se vea (Spotify, YouTube, VLC...) con las teclas multimedia de Windows,
    sin importar qué ventana tenga el foco."""
    vk = _MEDIA.get(accion.lower().strip())
    if vk is None:
        return f"No conozco '{accion}'. Usa: {', '.join(_MEDIA)}."
    _teclas(vk)
    if vk == 0xAD:  # silenciar es un interruptor: se dice en qué quedó, no solo «listo»
        time.sleep(0.25)
        try:
            from pycaw.utils import AudioUtilities

            with com_inicializado():
                silenciado = bool(AudioUtilities.GetSpeakers().EndpointVolume.GetMute())
            return "Sonido silenciado." if silenciado else "Sonido activado."
        except Exception:
            pass
    return f"Listo: {accion}."


# ---------- ventanas ----------

@herramienta(riesgo="vigilar")
def estado_ventana(titulo: Annotated[str, "Parte del título de la ventana"],
                   accion: Annotated[str, "minimizar, maximizar o restaurar"]) -> str:
    """Minimiza, maximiza o restaura UNA ventana por su nombre (no todas)."""
    import win32con
    import win32gui

    v = _buscar(titulo)
    if not v:
        return f"No hay ninguna ventana con «{titulo}»."
    orden = {"minimizar": win32con.SW_MINIMIZE, "maximizar": win32con.SW_MAXIMIZE, "restaurar": win32con.SW_RESTORE}.get(accion.lower())
    if orden is None:
        return "accion debe ser minimizar, maximizar o restaurar."
    win32gui.ShowWindow(v[0], orden)
    return f"{accion.capitalize()}: «{v[1]}»."


def _monitores():
    import win32api

    return [win32api.GetMonitorInfo(m)["Work"] for m, _dc, _r in win32api.EnumDisplayMonitors(None, None)]


@herramienta(riesgo="vigilar")
def ordenar_ventana(titulo: Annotated[str, "Parte del título de la ventana"],
                    posicion: Annotated[str, "izquierda, derecha, arriba, abajo, completa u otro_monitor"]) -> str:
    """Acomoda una ventana en la mitad de la pantalla, a pantalla completa o la pasa al otro monitor."""
    import win32api
    import win32con
    import win32gui

    v = _buscar(titulo)
    if not v:
        return f"No hay ninguna ventana con «{titulo}»."
    h = v[0]
    win32gui.ShowWindow(h, win32con.SW_RESTORE)
    monitores = _monitores()
    actual = win32api.GetMonitorInfo(win32api.MonitorFromWindow(h, win32con.MONITOR_DEFAULTTONEAREST))["Work"]
    i = monitores.index(actual) if actual in monitores else 0
    if posicion == "otro_monitor":
        if len(monitores) < 2:
            return "Solo hay un monitor."
        actual = monitores[(i + 1) % len(monitores)]
        win32gui.MoveWindow(h, actual[0], actual[1], actual[2] - actual[0], actual[3] - actual[1], True)
        win32gui.ShowWindow(h, win32con.SW_MAXIMIZE)
        return f"«{v[1]}» pasó al otro monitor."
    l, t, r, b = actual
    mx, my = (l + r) // 2, (t + b) // 2
    caja = {"izquierda": (l, t, mx, b), "derecha": (mx, t, r, b), "arriba": (l, t, r, my),
            "abajo": (l, my, r, b), "completa": (l, t, r, b)}.get(posicion)
    if caja is None:
        return "posicion debe ser izquierda, derecha, arriba, abajo, completa u otro_monitor."
    win32gui.MoveWindow(h, caja[0], caja[1], caja[2] - caja[0], caja[3] - caja[1], True)
    return f"«{v[1]}» a la {posicion}."


# ---------- pestañas del navegador ----------

@herramienta(riesgo="vigilar")
def pestana(accion: Annotated[str, "ir (por número o nombre), cerrar (la actual o una por nombre), listar, siguiente, "
                                   "anterior, nueva, recargar o ultima"],
            destino: Annotated[str, "con 'ir' o 'cerrar': el número de la pestaña (1-8) o parte de su nombre"] = "") -> str:
    """Maneja las pestañas del navegador: ir a una o cerrarla por nombre (sin recorrerlas en pantalla, con UI
    Automation), listarlas, siguiente/anterior, nueva, recargar."""
    navs = navegadores()
    if not navs:
        return "No hay ningún navegador abierto."
    ctrl, tab, shift = 0x11, 0x09, 0x10
    if accion == "listar":
        nombres = [n for _h, n in uia.listar_pestanas(navs)]
        return "\n".join(f"{i}. {n}" for i, n in enumerate(nombres, 1)) if nombres else "No pude leer las pestañas."
    if accion in ("ir", "cerrar") and destino.strip() and not destino.strip().isdigit():
        hallada = uia.seleccionar_pestana(navs, destino)
        if hallada is None:
            return f"No encontré una pestaña con «{destino}». Pide listar para ver cuáles hay."
        h, nombre = hallada
        if not _al_frente(h):
            return f"Elegí «{nombre}», pero no pude traer el navegador al frente."
        if accion == "ir":
            return f"Estoy en «{nombre}»."
        time.sleep(0.1)
        if plano(destino) not in plano(titulo_ventana(h)):  # Ctrl+W solo si quedó a la vista la pestaña buscada
            return f"Elegí «{nombre}», pero no quedó a la vista: no la cerré."
        _teclas(ctrl, ord("W"))
        return f"Cerré la pestaña «{nombre}»."
    nav = navs[0]
    if not _al_frente(nav[0]):
        return "No pude traer el navegador al frente."
    if accion == "cerrar":
        _teclas(ctrl, ord("W"))
        return f"Cerré la pestaña «{nav[1].rsplit(' - ', 1)[0]}»."
    if accion == "siguiente":
        _teclas(ctrl, tab)
    elif accion == "anterior":
        _teclas(ctrl, shift, tab)
    elif accion == "nueva":
        _teclas(ctrl, ord("T"))
    elif accion == "recargar":
        _teclas(0x74)
    elif accion == "ultima":
        _teclas(ctrl, ord("9"))
    elif accion == "ir":  # por nombre ya se resolvió arriba con UI Automation
        n = int(destino) if destino.strip().isdigit() else 1
        _teclas(ctrl, ord(str(n if 1 <= n <= 8 else 9)))
        return f"Pestaña {n}."
    else:
        return "accion: ir, cerrar, listar, siguiente, anterior, nueva, recargar o ultima."
    return f"Listo: {accion}."


# ---------- energía ----------

@herramienta(riesgo=lambda a, c: "seguro" if a.get("accion") in ("cancelar", "bloquear") else "preguntar")
def energia(accion: Annotated[str, "bloquear, suspender, apagar, reiniciar o cancelar"],
            segundos: Annotated[int, "cuenta regresiva para apagar/reiniciar (se puede cancelar)"] = 30) -> str:
    """Bloquea, suspende, apaga o reinicia el PC. Apagar y reiniciar tienen cuenta regresiva: «cancela» la detiene."""
    if accion == "bloquear":
        ctypes.windll.user32.LockWorkStation()
        return "PC bloqueado."
    if accion == "cancelar":
        return _ocultos(["shutdown", "/a"]) or "Cancelado."
    if accion == "suspender":
        subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        return "Suspendiendo."
    if accion in ("apagar", "reiniciar"):
        s = max(5, min(int(segundos), 600))
        subprocess.run(["shutdown", "/s" if accion == "apagar" else "/r", "/t", str(s)], check=True)
        return f"Voy a {accion} en {s} segundos. Di «cancela el apagado» para detenerlo."
    return "accion: bloquear, suspender, apagar, reiniciar o cancelar."


# ---------- procesos, red y disco ----------

@herramienta(riesgo="seguro")
def procesos(ordenar: Annotated[str, "cpu o ram"] = "ram", cantidad: int = 8) -> str:
    """Qué programas consumen más memoria o procesador ahora."""
    import psutil

    for p in psutil.process_iter():
        try:
            p.cpu_percent(None)
        except psutil.Error:
            pass
    time.sleep(0.6)
    filas = []
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            filas.append((p.info["name"], p.cpu_percent(None), p.info["memory_info"].rss / 1e6))
        except psutil.Error:
            pass
    llave = 1 if ordenar == "cpu" else 2
    top = sorted(filas, key=lambda f: -f[llave])[:max(1, min(cantidad, 20))]
    mem = psutil.virtual_memory()
    return (f"CPU {psutil.cpu_percent()} % · RAM {mem.percent} % de {mem.total / 1e9:.0f} GB\n"
            + "\n".join(f"{n}: {c:.0f} % CPU, {m:.0f} MB" for n, c, m in top))


@herramienta(riesgo="preguntar")
def cerrar_proceso(nombre: Annotated[str, "Nombre del programa, ej. chrome o notepad"]) -> str:
    """Termina un programa colgado por su nombre (cierra todos sus procesos)."""
    import psutil

    q = nombre.lower().removesuffix(".exe")
    if q in ("system", "explorer", "winlogon", "csrss", "services", "lsass", "svchost"):
        return "Ese es un proceso del sistema: no lo toco."
    n = 0
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower().removesuffix(".exe") == q:
            try:
                p.kill()
                n += 1
            except psutil.Error:
                pass
    return f"Cerré {n} proceso(s) de «{nombre}»." if n else f"No hay ningún proceso «{nombre}»."


@herramienta(riesgo="seguro")
def red() -> str:
    """Estado de la conexión: WiFi, IP local y pública, latencia y velocidad de bajada."""
    partes = []
    wifi = _ocultos(["netsh", "wlan", "show", "interfaces"])
    m = re.search(r"^\s*SSID\s*:\s*(.+)$", wifi, re.M)
    partes.append(f"WiFi: {m.group(1).strip()}" if m else "Sin WiFi (¿cable?)")
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=6) as r:
            partes.append(f"IP pública: {r.read().decode()}")
    except OSError:
        return " · ".join(partes + ["Sin internet."])
    try:
        t = time.time()
        pedido = urllib.request.Request("https://speed.cloudflare.com/__down?bytes=8000000", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(pedido, timeout=20) as r:
            n = len(r.read())
        partes.append(f"Bajada: {n * 8 / (time.time() - t) / 1e6:.0f} Mbps")
    except OSError as e:
        partes.append(f"No pude medir la velocidad ({e})")
    return " · ".join(partes)


@herramienta(riesgo="seguro")
def disco(carpeta: Annotated[str, "Carpeta para ver qué ocupa más; vacío = solo espacio libre"] = "") -> str:
    """Espacio libre de cada disco y, si das una carpeta, sus subcarpetas más pesadas."""
    import psutil

    salida = [f"{p.mountpoint} {shutil.disk_usage(p.mountpoint).free / 1e9:.0f} GB libres de {shutil.disk_usage(p.mountpoint).total / 1e9:.0f}"
              for p in psutil.disk_partitions() if "cdrom" not in p.opts]
    if carpeta:
        base = Path(os.path.expanduser(carpeta))
        pesos = []
        limite = time.time() + 20
        for sub in base.iterdir():
            total = 0
            if sub.is_file():
                total = sub.stat().st_size
            else:
                for raiz, _d, archivos in os.walk(sub):
                    for a in archivos:
                        try:
                            total += os.path.getsize(os.path.join(raiz, a))
                        except OSError:
                            pass
                    if time.time() > limite:
                        break
            pesos.append((total, sub.name))
        salida.append(f"En {base}:")
        salida += [f"  {n}: {t / 1e9:.2f} GB" for t, n in sorted(pesos, reverse=True)[:8]]
    return "\n".join(salida)


@herramienta(riesgo="preguntar")
def limpiar_temporales() -> str:
    """Borra archivos temporales de Windows con más de un día (carpeta Temp del usuario)."""
    carpeta, n, liberado = Path(os.environ["TEMP"]), 0, 0
    corte = time.time() - 86400
    for a in carpeta.rglob("*"):
        try:
            if a.is_file() and a.stat().st_mtime < corte:
                liberado += a.stat().st_size
                a.unlink()
                n += 1
        except OSError:
            pass
    return f"Borré {n} archivos temporales ({liberado / 1e6:.0f} MB)."


_TIPOS = {"Imágenes": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}, "Videos": {".mp4", ".mkv", ".mov", ".avi", ".webm"},
          "Audio": {".mp3", ".wav", ".flac", ".m4a", ".ogg"}, "Documentos": {".pdf", ".docx", ".doc", ".xlsx", ".pptx", ".txt", ".csv"},
          "Comprimidos": {".zip", ".rar", ".7z"}, "Programas": {".exe", ".msi"}}


@herramienta(riesgo="preguntar")
def ordenar_descargas(carpeta: str = "~/Downloads") -> str:
    """Ordena la carpeta de descargas en subcarpetas por tipo (Imágenes, Videos, Documentos...). No borra nada."""
    base = Path(os.path.expanduser(carpeta))
    movidos = 0
    for a in base.iterdir():
        if not a.is_file():
            continue
        for nombre, exts in _TIPOS.items():
            if a.suffix.lower() in exts:
                destino = base / nombre
                destino.mkdir(exist_ok=True)
                if not (destino / a.name).exists():
                    shutil.move(str(a), destino / a.name)
                    movidos += 1
                break
    return f"Moví {movidos} archivos a subcarpetas por tipo en {base}."


@herramienta(riesgo="seguro")
def buscar_en_archivos(texto: Annotated[str, "Palabra o frase a buscar dentro de los archivos"],
                       carpeta: str = "~/Desktop") -> str:
    """Busca un texto dentro de archivos de texto, notas y código de una carpeta (no solo por nombre)."""
    base, q, hallados = Path(os.path.expanduser(carpeta)), texto.lower(), []
    limite = time.time() + 25
    for raiz, dirs, archivos in os.walk(base):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", ".venv", "__pycache__")]
        for a in archivos:
            if Path(a).suffix.lower() in (".md", ".txt", ".py", ".json", ".csv", ".yaml", ".yml", ".html", ".js", ".ts"):
                ruta = Path(raiz) / a
                try:
                    if ruta.stat().st_size < 2_000_000 and q in ruta.read_text(encoding="utf-8", errors="ignore").lower():
                        hallados.append(str(ruta))
                except OSError:
                    pass
        if len(hallados) >= 15 or time.time() > limite:
            break
    return "\n".join(hallados) or f"No encontré «{texto}» en {base}."


# ---------- capturas y portapapeles ----------

@herramienta(riesgo="vigilar")
def captura(ventana: Annotated[str, "Parte del título de una ventana; vacío = toda la pantalla"] = "") -> str:
    """Saca una captura de pantalla (o de una ventana), la guarda en Documentos/AXIOM/Capturas y la abre."""
    from PIL import ImageGrab

    caja = None
    if ventana:
        import win32gui

        v = _buscar(ventana)
        if not v:
            return f"No hay ninguna ventana con «{ventana}»."
        caja = win32gui.GetWindowRect(v[0])
    ruta = carpetas.carpeta("capturas") / f"captura-{datetime.now():%Y%m%d-%H%M%S}.png"
    ImageGrab.grab(bbox=caja, all_screens=False).save(ruta)
    os.startfile(ruta)
    return f"Captura guardada en {ruta}."


@herramienta(riesgo="seguro")
def portapapeles_leer() -> str:
    """Devuelve lo último que copiaste."""
    return _ocultos(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"])[:3000] or "(vacío)"


@herramienta(riesgo="vigilar")
def portapapeles_escribir(texto: Annotated[str, "Texto a dejar copiado"]) -> str:
    """Copia un texto al portapapeles para que lo pegues con Ctrl+V."""
    p = subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
                       input=texto, text=True, encoding="utf-8", capture_output=True, timeout=15)
    return "Copiado." if p.returncode == 0 else f"No pude copiar: {p.stderr[:100]}"


# ---------- programas, modos y juegos ----------

@herramienta(riesgo=lambda a, c: "seguro" if a.get("accion") in ("buscar", "pendientes") else "preguntar")
def programas(accion: Annotated[str, "buscar, pendientes (actualizaciones disponibles), instalar o actualizar"],
              nombre: Annotated[str, "Programa a buscar, instalar o actualizar"] = "") -> str:
    """Instala o actualiza programas con winget; buscar y pendientes solo consultan."""
    base = ["winget"]
    if accion == "buscar":
        args = base + ["search", nombre, "--accept-source-agreements"]
    elif accion == "pendientes":
        args = base + ["upgrade", "--accept-source-agreements"]
    elif accion == "instalar":
        args = base + ["install", "--silent", "--accept-package-agreements", "--accept-source-agreements", nombre]
    elif accion == "actualizar":
        args = base + ["upgrade", "--silent", "--accept-package-agreements", "--accept-source-agreements"] + ([nombre] if nombre else ["--all"])
    else:
        return "accion: buscar, pendientes, instalar o actualizar."
    try:
        return _ocultos(args, 300 if accion in ("instalar", "actualizar") else 40)[-1500:]
    except FileNotFoundError:
        return "winget no está instalado en este PC."


MODOS = RAIZ / "config" / "modos.json"
_COMO_CREAR = "Crea uno diciendo: «guarda el modo trabajo con Chrome, Obsidian y Steam»."


@herramienta(riesgo="vigilar")
def modo(nombre: Annotated[str, "Nombre del modo, ej. trabajo o descanso"]) -> str:
    """Activa un modo: abre de una vez todas las apps, carpetas y páginas que guardaste con ese nombre."""
    todos = leer_modos(MODOS)
    elementos = todos.get(nombre.lower().strip())
    if elementos is None:
        return (f"No existe el modo «{nombre}». Modos: {', '.join(todos)}." if todos
               else f"Aún no tienes modos. {_COMO_CREAR}")
    apps = apps_del_inicio()  # una sola lectura del menú Inicio para todo el modo
    fallos = []
    for e in elementos:
        if not abrir_algo(e, apps)[0]:
            fallos.append(e)
        time.sleep(0.4)
    return (f"Modo «{nombre}»: abrí {len(elementos) - len(fallos)} de {len(elementos)}."
            + (f" No pude abrir: {', '.join(fallos)}." if fallos else ""))


@herramienta(riesgo="vigilar")
def guardar_modo(nombre: str, elementos: Annotated[list[str], "Apps (nombre), carpetas o URLs que abrir"]) -> str:
    """Crea o reemplaza un modo (ej. «trabajo» = tus 5 apps de siempre)."""
    todos = leer_modos(MODOS)
    todos[nombre.lower().strip()] = elementos
    guardar_modos(MODOS, todos)
    return f"Modo «{nombre}» guardado con {len(elementos)} elementos."


def _biblioteca_steam() -> list[Path]:
    base = Path(r"C:\Program Files (x86)\Steam")
    carpetas = [base / "steamapps"]
    try:
        for r in re.findall(r'"path"\s+"([^"]+)"', (base / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")):
            carpetas.append(Path(r.replace("\\\\", "\\")) / "steamapps")
    except OSError:
        pass
    return [c for c in dict.fromkeys(carpetas) if c.exists()]


@herramienta(riesgo="vigilar")
def abrir_juego(nombre: Annotated[str, "Nombre del juego de tu biblioteca de Steam"] = "") -> str:
    """Abre un juego de Steam por su nombre; sin nombre, lista los instalados."""
    juegos = {}
    for c in _biblioteca_steam():
        for acf in c.glob("appmanifest_*.acf"):
            t = acf.read_text(encoding="utf-8", errors="ignore")
            n, i = re.search(r'"name"\s+"([^"]+)"', t), re.search(r'"appid"\s+"(\d+)"', t)
            if n and i:
                juegos[n.group(1)] = i.group(1)
    if not nombre:
        return "Juegos instalados: " + ", ".join(sorted(juegos)) if juegos else "No encontré juegos de Steam instalados."
    q = nombre.lower()
    for n, i in juegos.items():
        if q in n.lower():
            os.startfile(f"steam://rungameid/{i}")
            return f"Abriendo {n}."
    return f"No encontré «{nombre}» entre: {', '.join(sorted(juegos)[:15])}."


@herramienta(riesgo="vigilar")
def volumen_programa(programa: Annotated[str, "Nombre del programa, ej. chrome o spotify"],
                     porcentaje: Annotated[int, "0 a 100; -1 solo consulta"] = -1) -> str:
    """Sube o baja el volumen de un solo programa (por ejemplo solo el navegador). Para YouTube Music usa ytm_volumen."""
    from pycaw.utils import AudioUtilities

    q = programa.lower().removesuffix(".exe")
    if q.replace("-", " ") in ("youtube music", "aeri", "ytmusic"):  # la app de YouTube Music es Aeri: su proceso es ytm-rs
        q = "ytm-rs"

    def trabajo() -> str:  # función aparte: sus objetos COM se sueltan antes de cerrar COM
        hallados = []
        for s in AudioUtilities.GetAllSessions():
            if s.Process and q in s.Process.name().lower():
                hallados.append(s)
                if porcentaje >= 0:
                    s.SimpleAudioVolume.SetMasterVolume(max(0, min(100, porcentaje)) / 100, None)
        if not hallados:
            return f"«{programa}» no está sonando ahora."
        if porcentaje < 0:
            return f"{programa}: {round(hallados[0].SimpleAudioVolume.GetMasterVolume() * 100)} %."
        return f"Volumen de {programa} en {porcentaje} %."

    with com_inicializado():
        return trabajo()


# ---------- YouTube ----------

_VIDEOS = re.compile(r'"videoRenderer":\{"videoId":"([\w-]{11})".*?"title":\{"runs":\[\{"text":"(.*?)"\}')


@herramienta(riesgo="vigilar")
def video_resultado(busqueda: str, numero: Annotated[int, "1 = primer resultado, 2 = segundo..."] = 1) -> str:
    """Busca en YouTube y abre el resultado número N (no solo el primero). Con numero=0 lista los primeros 5. Si ese
    video ya está abierto en una pestaña, la pone al frente y le da play en vez de abrir otra. Para «pon la pestaña de
    X» o «ponle play al video» de algo ya abierto, mejor pestana (ir) + musica (seguir, donde=video)."""
    pedido = urllib.request.Request("https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(busqueda),
                                    headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "es-CL"})
    with urllib.request.urlopen(pedido, timeout=10) as r:
        encontrados = list(dict.fromkeys(_VIDEOS.findall(r.read().decode("utf-8", "replace"))))
    if not encontrados:
        return "No pude leer los resultados."
    if numero == 0:
        return "\n".join(f"{i + 1}. {t}" for i, (_v, t) in enumerate(encontrados[:5]))
    if numero > len(encontrados):
        return f"Solo hay {len(encontrados)} resultados."
    vid, titulo = encontrados[numero - 1]
    ya = video_ya_abierto(titulo)
    if ya:
        return ya
    os.startfile(f"https://www.youtube.com/watch?v={vid}")
    return f"Abrí el resultado {numero}: {titulo}."


@herramienta(riesgo="vigilar")
def velocidad_video(sentido: Annotated[str, "mas o menos"] = "mas") -> str:
    """Sube o baja la velocidad del video de YouTube que esté en el navegador (atajo Shift+> / Shift+<)."""
    nav = _navegador()
    if not nav or not _al_frente(nav[0]):
        return "No pude traer el navegador al frente."
    _teclas(0x10, 0xBE if sentido == "mas" else 0xBC)
    return "Velocidad " + ("subida." if sentido == "mas" else "bajada.")


# ---------- información ----------

@herramienta(riesgo="seguro")
def clima(ciudad: str = "Santiago") -> str:
    """Clima de hoy y mañana en una ciudad."""
    with urllib.request.urlopen(f"https://wttr.in/{urllib.parse.quote(ciudad)}?format=j1&lang=es", timeout=10) as r:
        d = json.load(r)
    ahora = d["current_condition"][0]
    hoy, mañana = d["weather"][0], d["weather"][1]
    desc = (ahora.get("lang_es") or ahora["weatherDesc"])[0]["value"]
    return (f"{ciudad}: {ahora['temp_C']} °C, {desc}. Hoy {hoy['mintempC']}-{hoy['maxtempC']} °C, "
            f"mañana {mañana['mintempC']}-{mañana['maxtempC']} °C.")


@herramienta(riesgo="seguro")
def titulares_chile(cantidad: int = 5) -> str:
    """Titulares generales del día en Chile (Google Noticias). Las noticias de los portales del usuario: noticias."""
    import xml.etree.ElementTree as ET

    with urllib.request.urlopen("https://news.google.com/rss?hl=es-419&gl=CL&ceid=CL:es-419", timeout=10) as r:
        titulos = [i.findtext("title") for i in ET.fromstring(r.read()).iter("item")]
    return "\n".join(f"- {t}" for t in titulos[:max(1, min(cantidad, 10))])


@herramienta(riesgo="seguro")
def historial_acciones(cantidad: int = 20) -> str:
    """Lo que AXIOM hizo hoy: herramientas usadas con su resultado, para revisar."""
    hoy = time.mktime(datetime.now().replace(hour=0, minute=0, second=0).timetuple())
    filas = []
    try:
        for linea in (RAIZ / "logs" / "axiom.jsonl").open(encoding="utf-8"):
            e = json.loads(linea)
            if e.get("tipo") == "herramienta" and e.get("hora", 0) >= hoy:
                filas.append(f"{datetime.fromtimestamp(e['hora']):%H:%M} {e['nombre']} {json.dumps(e.get('args'), ensure_ascii=False)[:70]} -> {str(e.get('resultado'))[:70]}")
    except (OSError, ValueError):
        pass
    return "\n".join(filas[-max(1, min(cantidad, 60)):]) or "Hoy todavía no hice nada con herramientas."


@herramienta(riesgo="vigilar")
def respaldar() -> str:
    """Guarda los cambios de AXIOM en git y copia el respaldo (código, claves y ajustes) a Documentos/AXIOM/Respaldos."""
    def git(*a):
        return _ocultos(["git", "-C", str(RAIZ), "-c", "user.name=AXIOM", "-c", "user.email=axiom@local", *a], 60)

    git("add", "-A")
    git("commit", "-m", f"respaldo {datetime.now():%Y-%m-%d %H:%M}")
    destino = carpetas.carpeta("respaldos")
    git("bundle", "create", str(destino / f"axiom2-{datetime.now():%Y%m%d}.bundle"), "--all")
    for f in (RAIZ / ".env", RAIZ / "config" / "ajustes.yaml"):
        if f.exists():
            shutil.copy2(f, destino / f.name)
    return f"Respaldo listo en {destino}."


@herramienta(riesgo="seguro")
def paquetes_rotos() -> str:
    """Revisa si a AXIOM le falta o le sobra alguna dependencia de Python (pip check)."""
    py = RAIZ / ".venv" / "Scripts" / "python.exe"  # el venv es de uv: no trae pip
    return _ocultos(["uv", "pip", "check", "--python", str(py)], 60) or "Todas las dependencias están bien."
