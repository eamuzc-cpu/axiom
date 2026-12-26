"""Guardar un archivo entero o nada: si se corta la luz a mitad de camino, queda la versión anterior."""
import os
import tempfile
import time
from pathlib import Path


def escribir(ruta: Path, texto: str) -> None:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, prefix=f".{ruta.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        for intento in range(5):  # el antivirus o un lector pueden tenerlo abierto un instante
            try:
                os.replace(temporal, ruta)
                return
            except PermissionError:
                if intento == 4:
                    raise
                time.sleep(0.05)
    finally:
        Path(temporal).unlink(missing_ok=True)
