"""Las habilidades de Hermes Agent (github.com/NousResearch/hermes-agent, licencia MIT) en AXIOM.

- Las que Hermes trae activas y sirven en Windows vienen copiadas en skills/hermes/<categoría>/<nombre>/
  (tools/importar_hermes.py las vuelve a copiar desde un clon del repositorio).
- Las opcionales (149: finanzas, mlops, creativas, seguridad…) se instalan cuando las pides, desde GitHub, fijadas
  al COMMIT revisado el 29/10 (no lo que haya hoy en main): instalar_habilidad_hermes."""
import json
import re
import shutil
import urllib.request
from pathlib import Path
from typing import Annotated

import yaml

from axiom.herramientas import herramienta

REPO = "NousResearch/hermes-agent"
COMMIT = "088f657ecf77674c7b8e2ededf4e3576d82e042c"
# Activas en Hermes pero de su propio interior, o que AXIOM ya hace a su manera (puente a Claude Code, escritorio).
EXCLUIDAS = {"hermes-agent", "sdlc-review", "teams-meeting-pipeline", "claude-code", "codex", "computer-use"}
MAX_ARCHIVOS, MAX_BYTES = 80, 3 * 2**20
_IGNORAR = shutil.ignore_patterns("tests", "__pycache__", "*.pyc")


def copiar(origen: Path, destino: Path) -> None:
    if destino.exists():
        shutil.rmtree(destino)
    shutil.copytree(origen, destino, ignore=_IGNORAR)


def importar_local(raiz_hermes: Path, destino: Path) -> list[str]:
    """Copia las habilidades activas de un clon de Hermes que sirven en Windows (skills/hermes/<categoría>/<nombre>)."""
    from axiom.habilidades import leer_skill, para_windows

    copiadas = []
    for skill in sorted((raiz_hermes / "skills").rglob("SKILL.md")):
        meta, _ = leer_skill(skill)
        if not para_windows(meta) or meta["name"] in EXCLUIDAS:
            continue
        relativa = skill.parent.relative_to(raiz_hermes / "skills")
        copiar(skill.parent, destino / relativa)
        copiadas.append(relativa.as_posix())
    shutil.copy(raiz_hermes / "LICENSE", destino / "LICENSE")
    return copiadas


def _bajar(url: str, espera: float = 30) -> bytes:
    pedido = urllib.request.Request(url, headers={"User-Agent": "AXIOM", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(pedido, timeout=espera) as r:
        return r.read()


class HubHermes:
    def __init__(self, habilidades, cache: Path, bajar=_bajar):
        self.habilidades, self.cache, self._bajar = habilidades, cache, bajar

    def _arbol(self) -> list[str]:
        """Las rutas del repositorio en el commit fijo (una sola llamada a la API de GitHub; queda guardado)."""
        if self.cache.exists():
            return json.loads(self.cache.read_text(encoding="utf-8"))
        datos = json.loads(self._bajar(f"https://api.github.com/repos/{REPO}/git/trees/{COMMIT}?recursive=1", 60))
        rutas = [e["path"] for e in datos.get("tree", []) if e.get("type") == "blob"
                 and e["path"].startswith(("skills/", "optional-skills/"))]
        self.cache.parent.mkdir(parents=True, exist_ok=True)
        self.cache.write_text(json.dumps(rutas), encoding="utf-8")
        return rutas

    def catalogo(self) -> dict[str, str]:
        """nombre -> carpeta en el repositorio («optional-skills/finance/stocks»)."""
        return {m.group(2): m.group(1) for r in self._arbol()
                if (m := re.match(r"^((?:optional-)?skills/(?:[^/]+/)*?([^/]+))/SKILL\.md$", r))}

    @herramienta(riesgo="preguntar")
    def instalar_habilidad_hermes(self, nombre: Annotated[str, "El nombre de la habilidad de Hermes (ej. stocks, excalidraw, duckduckgo-search); vacío = ver cuáles hay"] = "") -> str:
        """Instala una habilidad oficial de Hermes Agent (del catálogo de 149 opcionales: finanzas, creatividad,
        investigación, mlops, productividad…) en skills/hermes. Se baja de GitHub en una versión revisada."""
        catalogo = self.catalogo()
        if not nombre.strip():
            return "Habilidades de Hermes que puedo instalar: " + ", ".join(sorted(n for n in catalogo
                                                                                if n not in self.habilidades.indice))
        carpeta = catalogo.get(nombre.strip())
        if carpeta is None:
            parecidas = [n for n in catalogo if nombre.lower() in n][:8]
            return f"No hay una habilidad de Hermes «{nombre}»." + (f" ¿Será {', '.join(parecidas)}?" if parecidas else "")
        archivos = [r for r in self._arbol() if r.startswith(carpeta + "/") and "/tests/" not in r[len(carpeta):]]
        if len(archivos) > MAX_ARCHIVOS:
            return f"«{nombre}» trae {len(archivos)} archivos: es demasiado grande para instalarla desde aquí."
        destino = self.habilidades.carpeta / "hermes" / carpeta.split("/", 1)[1]
        total, contenidos = 0, {}
        for ruta in archivos:
            datos = self._bajar(f"https://raw.githubusercontent.com/{REPO}/{COMMIT}/{ruta}")
            total += len(datos)
            if total > MAX_BYTES:
                return f"«{nombre}» pesa más de {MAX_BYTES // 2**20} MB: no la instalo desde aquí."
            contenidos[ruta[len(carpeta) + 1:]] = datos
        meta = yaml.safe_load(contenidos["SKILL.md"].decode("utf-8").split("---", 2)[1]) or {}
        if meta.get("platforms") and "windows" not in [str(p).lower() for p in meta["platforms"]]:
            return f"«{nombre}» es solo para {', '.join(meta['platforms'])}: no funciona en Windows."
        for relativa, datos in contenidos.items():
            archivo = (destino / relativa).resolve()
            if not archivo.is_relative_to(destino.resolve()):
                continue  # nunca fuera de su carpeta
            archivo.parent.mkdir(parents=True, exist_ok=True)
            archivo.write_bytes(datos)
        self.habilidades.recargar()
        return f"Instalé «{nombre}» de Hermes ({len(contenidos)} archivos): {meta.get('description', '')}"
