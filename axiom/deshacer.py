"""«Deshaz eso»: una pila con lo último que AXIOM cambió y cómo volverlo atrás.

Idea del Ultron de AbuZar (core/undo.py: un asistente de voz se equivoca, y «perdón» no devuelve el archivo); el
código es propio porque ese repo no trae licencia. Hoy guarda los archivos que AXIOM sobrescribe o crea
(escribir_archivo); quien quiera sumar otra acción llama a anotar() con su reversa."""
import collections
import shutil
from dataclasses import dataclass
from pathlib import Path

from axiom.herramientas import herramienta

MAXIMO = 20


@dataclass
class Cambio:
    que: str  # «sobrescribí nota.txt»
    deshacer: object  # () -> str: lo vuelve atrás y dice qué hizo


_pila: collections.deque = collections.deque(maxlen=MAXIMO)


def anotar(que: str, deshacer) -> None:
    _pila.append(Cambio(que, deshacer))


def archivo_escrito(destino: Path, copia: Path | None) -> None:
    """escribir_archivo: si había uno, deshacer lo restaura desde su respaldo; si era nuevo, lo aparta a Respaldos
    (nunca se borra nada)."""
    if copia is not None:
        def restaurar() -> str:
            shutil.copy2(copia, destino)
            return f"Restauré {destino.name} como estaba antes."
        anotar(f"sobrescribí {destino.name}", restaurar)
    else:
        def apartar() -> str:
            from axiom import carpetas

            if not destino.exists():
                return f"{destino.name} ya no estaba."
            aparte = carpetas.ruta_libre(carpetas.carpeta("respaldos") / "Archivos" / f"deshecho_{destino.name}")
            aparte.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(destino, aparte)
            return f"Saqué {destino.name}, que había creado yo (quedó en {aparte}, por si acaso)."
        anotar(f"creé {destino.name}", apartar)


@herramienta(riesgo="preguntar")
def deshacer_ultimo() -> str:
    """Vuelve atrás lo último que AXIOM cambió (por ahora: un archivo que sobrescribió o creó). Para «deshaz eso»,
    «vuelve atrás», «me equivoqué, déjalo como estaba»."""
    if not _pila:
        return "No tengo nada que deshacer."
    cambio = _pila.pop()
    try:
        return cambio.deshacer()
    except OSError as e:
        return f"No pude deshacer «{cambio.que}»: {e}"
