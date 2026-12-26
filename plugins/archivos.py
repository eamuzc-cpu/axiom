"""Leer, buscar y escribir archivos. Claude ya trae las suyas; estas son para
los cerebros local y Gemini, que no tienen herramientas propias."""
from pathlib import Path
from typing import Annotated

from axiom import carpetas, deshacer, explorador
from axiom.herramientas import herramienta
from axiom.secretos import nivel_lectura, ruta_sensible

MAX_LECTURA = 8000


@herramienta(riesgo=lambda a, _c: nivel_lectura(a.get("ruta", "")))
def listar_carpeta(ruta: Annotated[str, "Carpeta: una ruta o «descargas», «documentos», «escritorio», «imagenes», "
                                        "«capturas»; ~ es la carpeta del usuario"],
                   orden: Annotated[str, "«nombre» o «recientes» (lo más nuevo primero)"] = "nombre",
                   tipo: Annotated[str, "Solo un tipo: imagenes, videos, audio, documentos o una extensión (pdf); "
                                        "vacío = todo"] = "",
                   cantidad: Annotated[int, "Cuántos mostrar (máx. 200)"] = 60) -> str:
    """Lista lo que hay en una carpeta, con tamaño y fecha de cada archivo. Para «las últimas fotos» o «lo que bajé
    hoy» usa orden=recientes. Usa los nombres tal como salen aquí: no los inventes."""
    carpeta = explorador.resolver(ruta)
    if not carpeta.is_dir():
        return f"No existe la carpeta {carpeta}."
    items = explorador.listar(carpeta, orden, tipo)
    que = f"{len(items)} {tipo or 'elementos'}"
    if not items:
        return f"Carpeta {carpeta}: no hay {tipo or 'nada'}."
    cantidad = max(1, min(cantidad, 200))
    resto = f"\n(… y {len(items) - cantidad} más)" if len(items) > cantidad else ""
    titulo = f"Carpeta {carpeta} · {que}" + (", lo más nuevo primero" if explorador.plano(orden).startswith("recien") else "")
    return titulo + ":\n" + "\n".join(explorador.linea(p) for p in items[:cantidad]) + resto


@herramienta(riesgo="seguro")
def archivos_seleccionados() -> str:
    """Las rutas de los archivos que el usuario tiene seleccionados (marcados) en el Explorador de archivos de Windows.
    Úsala cuando diga «los que tengo seleccionados», «estos archivos», «los que marqué»."""
    rutas = explorador.seleccionados()
    if not rutas:
        return ("No hay archivos seleccionados en ninguna ventana del Explorador. Mira la pantalla con ver_pantalla o "
                "pregúntale al usuario cuáles son.")
    return f"{len(rutas)} seleccionados:\n" + "\n".join(str(r) for r in rutas)


@herramienta(riesgo=lambda a, _c: nivel_lectura(a.get("carpeta", "")))
def buscar_archivos(carpeta: Annotated[str, "Dónde buscar"], patron: Annotated[str, "Glob, ej. *.pdf o **/*informe*"]) -> str:
    """Busca archivos por nombre con un patrón glob (máx. 100 resultados)."""
    resultados = [str(p) for _, p in zip(range(100), explorador.resolver(carpeta).glob(patron))]
    return "\n".join(resultados) or "Sin resultados."


@herramienta(riesgo=lambda a, _c: nivel_lectura(a.get("ruta", "")))
def leer_archivo(ruta: Annotated[str, "Ruta del archivo de texto"]) -> str:
    """Lee un archivo de texto (los primeros 8000 caracteres). Los de claves (.env, .ssh, *.pem…) no se leen."""
    texto = Path(ruta).expanduser().read_text(encoding="utf-8", errors="replace")
    return texto[:MAX_LECTURA] + ("\n[... recortado]" if len(texto) > MAX_LECTURA else "")


@herramienta(riesgo=lambda a, _c: "bloquear" if ruta_sensible(a.get("ruta", "")) else "preguntar")
def escribir_archivo(ruta: Annotated[str, "Ruta del archivo"], contenido: Annotated[str, "Texto completo a guardar"]) -> str:
    """Crea o reemplaza un archivo de texto con el contenido dado. Si ya existía, antes guarda una copia en
    AXIOM\\Respaldos\\Archivos (idea de ultron-assistant, MIT: nada se pierde al sobrescribir)."""
    destino = Path(ruta).expanduser()
    destino.parent.mkdir(parents=True, exist_ok=True)
    copia = respaldar(destino)
    destino.write_text(contenido, encoding="utf-8")
    deshacer.archivo_escrito(destino, copia)  # «deshaz eso» lo vuelve atrás
    return f"Guardado {destino} ({len(contenido)} caracteres)." + (f" La versión anterior quedó en {copia}." if copia else "")


def respaldar(archivo: Path) -> Path | None:
    """Copia el archivo a Respaldos\\Archivos\\AAAA-MM-DD\\HHMMSS_nombre antes de cambiarlo. None si no existía."""
    if not archivo.is_file():
        return None
    import shutil
    import time

    carpeta = carpetas.carpeta("respaldos") / "Archivos" / time.strftime("%Y-%m-%d")
    carpeta.mkdir(parents=True, exist_ok=True)
    copia = carpetas.ruta_libre(carpeta / f"{time.strftime('%H%M%S')}_{archivo.name}")
    shutil.copy2(archivo, copia)
    return copia
