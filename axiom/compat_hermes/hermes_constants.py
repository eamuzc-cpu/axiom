"""Lo mínimo de `hermes_constants` de Hermes Agent que importan sus plugins: la carpeta de datos del plugin. En AXIOM
es data/hermes_home (así un plugin de Hermes guarda lo suyo sin tocar ~/.hermes ni el resto de AXIOM)."""
from pathlib import Path

_CASA = Path(__file__).resolve().parents[2] / "data" / "hermes_home"


def get_hermes_home() -> Path:
    _CASA.mkdir(parents=True, exist_ok=True)
    return _CASA


def display_hermes_home() -> str:
    return str(get_hermes_home())
