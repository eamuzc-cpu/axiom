"""data/hud.json: dónde quedó el orbe y el tamaño del chat. Se actualiza sin borrar lo demás."""
import json
from pathlib import Path


class EstadoHud:
    def __init__(self, ruta: Path):
        self.ruta = ruta

    def leer(self) -> dict:
        try:
            return json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def guardar(self, **valores) -> None:
        datos = {**self.leer(), **valores}
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.ruta.write_text(json.dumps(datos), encoding="utf-8")
