"""Configuración = config/axiom.yaml (valores por defecto, comentados) +
config/ajustes.yaml (lo que cambias en la ventana Configuración del HUD).
ajustes.yaml manda y guarda solo lo que difiere de axiom.yaml: así axiom.yaml
conserva sus comentarios y borrar ajustes.yaml vuelve todo a los valores por defecto."""
import copy
from pathlib import Path

import yaml

from axiom import disco


def leer_yaml(ruta: Path) -> dict:
    return (yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}) if ruta.exists() else {}


def fusionar(base: dict, encima: dict) -> dict:
    r = copy.deepcopy(base)
    for k, v in encima.items():
        r[k] = fusionar(r[k], v) if isinstance(v, dict) and isinstance(r.get(k), dict) else copy.deepcopy(v)
    return r


def cargar(raiz: Path) -> dict:
    return fusionar(leer_yaml(raiz / "config" / "axiom.yaml"), leer_yaml(raiz / "config" / "ajustes.yaml"))


def obtener(cfg: dict, ruta: str, defecto=None):
    """obtener(cfg, "voz.stt.modelo") -> cfg["voz"]["stt"]["modelo"], o defecto si falta algo."""
    for k in ruta.split("."):
        if not isinstance(cfg, dict) or k not in cfg:
            return defecto
        cfg = cfg[k]
    return cfg


def guardar_ajustes(raiz: Path, valores: dict) -> None:
    """valores = {"voz.microfono": "...", ...}. Lo que quede igual a axiom.yaml sale de ajustes.yaml."""
    base = leer_yaml(raiz / "config" / "axiom.yaml")
    ruta = raiz / "config" / "ajustes.yaml"
    ajustes = leer_yaml(ruta)
    for clave, valor in valores.items():
        *padres, hoja = clave.split(".")
        nodo = ajustes
        for p in padres:
            nodo = nodo.setdefault(p, {})
        if obtener(base, clave) == valor:
            nodo.pop(hoja, None)
        else:
            nodo[hoja] = valor
    disco.escribir(ruta, "# Lo escribe la ventana Configuración de AXIOM; manda sobre axiom.yaml.\n"
                    + yaml.safe_dump(_sin_vacios(ajustes), allow_unicode=True, sort_keys=False))


def _sin_vacios(d: dict) -> dict:
    limpio = {}
    for k, v in d.items():
        v = _sin_vacios(v) if isinstance(v, dict) else v
        if v != {}:
            limpio[k] = v
    return limpio
