"""Modos de trabajo: «trabajo» = abrir de una vez tus apps, carpetas y páginas (config/modos.json).
Los usa la herramienta `modo` (voz y chat) y el botón «Modos» del panel, así ven la misma lista."""
import json
from pathlib import Path


def leer_modos(ruta: Path) -> dict[str, list[str]]:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(datos, dict):
        return {}
    return {str(nombre): [str(e) for e in elementos] for nombre, elementos in datos.items() if isinstance(elementos, list)}


def guardar_modos(ruta: Path, modos: dict[str, list[str]]) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps(modos, ensure_ascii=False, indent=1), encoding="utf-8")
