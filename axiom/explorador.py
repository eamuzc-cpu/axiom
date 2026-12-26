"""Carpetas y archivos para los pedidos («qué hay en descargas», «mándame las 4 fotos que tengo seleccionadas»): lo
seleccionado en el Explorador de archivos y el listado de una carpeta (lo más nuevo primero, por tipo). Sin esto el
cerebro adivinaba nombres de archivo (visto 2026-10-29: mandó otras imágenes de Descargas)."""
from datetime import datetime, timedelta
from pathlib import Path

from axiom.com import com_inicializado
from axiom.rapido import CARPETAS, CARPETAS_AXIOM, plano

IMAGENES = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".gif", ".bmp", ".heic", ".tif", ".tiff"}
TIPOS = {"imagenes": IMAGENES, "videos": {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"},
         "audio": {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".opus", ".aac"},
         "documentos": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv", ".odt"}}


def resolver(ruta: str) -> Path:
    """«descargas», «la descarga», «documentos», «capturas» (las de AXIOM) o una ruta; ~ = la carpeta del usuario."""
    from axiom import carpetas

    clave = plano(ruta.strip()).removeprefix("la carpeta de ").removeprefix("mis ").removeprefix("la ").strip()
    for nombre in (clave, clave + "s"):  # «descarga» -> «descargas»
        if nombre in CARPETAS:
            return Path(CARPETAS[nombre]).expanduser()
        if nombre in CARPETAS_AXIOM:
            return carpetas.carpeta(CARPETAS_AXIOM[nombre]) if CARPETAS_AXIOM[nombre] else carpetas.raiz()
    return Path(ruta.strip().strip("\"'") or "~").expanduser()


def filtro_de(tipo: str):
    """«imagenes», «fotos», «pdf», «.jfif»… -> función ruta -> bool. Vacío: todo."""
    clave = plano(tipo.strip()).lstrip(".")
    extensiones = TIPOS.get({"fotos": "imagenes", "imagen": "imagenes", "video": "videos", "documento": "documentos",
                             "musica": "audio", "audios": "audio"}.get(clave, clave))
    if not clave:
        return lambda p: True
    if extensiones is None:
        extensiones = {"." + clave}
    return lambda p: p.is_file() and p.suffix.lower() in extensiones


def listar(carpeta: Path, orden: str = "nombre", tipo: str = "") -> list[Path]:
    """Lo de la carpeta: por nombre (carpetas primero) o lo más reciente primero, filtrado por tipo."""
    cumple = filtro_de(tipo)
    items = [p for p in carpeta.iterdir() if cumple(p)]
    if plano(orden).startswith("recien"):
        return sorted(items, key=lambda p: p.stat().st_mtime, reverse=True)
    return sorted(items, key=lambda p: (p.is_file(), p.name.lower()))


def cuando(marca: float) -> str:
    fecha, hoy = datetime.fromtimestamp(marca), datetime.now().date()
    dia = "hoy" if fecha.date() == hoy else "ayer" if fecha.date() == hoy - timedelta(days=1) else f"{fecha:%d-%m-%Y}"
    return f"{dia} {fecha:%H:%M}"


def linea(p: Path) -> str:
    """«📄 foto.jfif · 1,8 MB · ayer 20:52» o «📁 Proyectos · hoy 09:10»."""
    from axiom.puerta_telegram import tamano

    try:
        datos = p.stat()
    except OSError:  # borrado entre el listado y esta línea
        return f"{'📄' if p.suffix else '📁'} {p.name}"
    if p.is_dir():
        return f"📁 {p.name} · {cuando(datos.st_mtime)}"
    return f"📄 {p.name} · {tamano(datos.st_size)} · {cuando(datos.st_mtime)}"


def _leer() -> list[tuple[int, list[Path]]]:
    """(lugar en el orden de ventanas, seleccionados) por cada ventana del Explorador que tenga algo marcado."""
    import win32com.client
    import win32gui

    orden: list[int] = []
    win32gui.EnumWindows(lambda h, _: orden.append(h), None)  # de la ventana de adelante hacia atrás
    lugar = {h: i for i, h in enumerate(orden)}
    hallados = []
    for ventana in win32com.client.Dispatch("Shell.Application").Windows():
        try:
            if not str(ventana.FullName).lower().endswith("explorer.exe"):
                continue  # Internet Explorer y otras ventanas del shell
            rutas = [Path(item.Path) for item in ventana.Document.SelectedItems()]
            hwnd = int(ventana.HWND)
        except Exception:  # una ventana que se está cerrando, o una vista sin archivos (Este equipo)
            continue
        rutas = [r for r in rutas if r.exists()]  # fuera los elementos virtuales (::{GUID}, dentro de un .zip)
        if rutas:
            hallados.append((lugar.get(hwnd, len(orden)), rutas))
    return hallados


def seleccionados() -> list[Path]:
    """Los archivos y carpetas marcados en la ventana del Explorador más adelante que tenga algo seleccionado.
    shortcut: no ve lo seleccionado en el Escritorio (no es una ventana del Shell); si hace falta, leerlo por UI Automation."""
    with com_inicializado():  # las herramientas corren en hilos del pool: COM se abre y se cierra en cada uno
        hallados = _leer()
    return min(hallados, key=lambda h: h[0])[1] if hallados else []
