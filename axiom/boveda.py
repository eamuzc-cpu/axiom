"""Memoria en tu bóveda de Obsidian (idea de Dodaios: memoria como wiki
local con citas, no una base vectorial).

- Diario: cada pedido y respuesta se agrega a AXIOM/diario/AAAA-MM-DD.md.
  Lo puedes leer, enlazar y corregir en Obsidian como cualquier nota.
- buscar_notas / leer_nota: AXIOM consulta toda la bóveda y cita [[la nota]].
- anotar: guarda una nota en AXIOM/notas/. Solo agrega, nunca reemplaza."""
import os
import re
import time
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta

_OMITIR = {"venv", "node_modules", "__pycache__", "site-packages", "dist", "build"}
_PALABRAS = re.compile(r"\w{3,}", re.UNICODE)


class Boveda:
    def __init__(self, raiz: Path, carpeta: str = "AXIOM", diario: bool = True):
        self.raiz = raiz.resolve()
        self.propia = self.raiz / carpeta
        self.diario = diario

    # ---------- diario (oyente del bus) ----------

    def __call__(self, evento: dict) -> None:
        if not self.diario or evento["tipo"] not in ("pedido", "respuesta"):
            return
        ruta = self.propia / "diario" / f"{time.strftime('%Y-%m-%d')}.md"
        nueva = not ruta.exists()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8") as f:
            if nueva:
                f.write(f"---\ntags: [axiom, diario]\n---\n# Diario de AXIOM · {time.strftime('%Y-%m-%d')}\n\n")
            if evento["tipo"] == "pedido":
                origen = evento.get("origen", "local")
                f.write(f"**{time.strftime('%H:%M')} · Tú{'' if origen == 'local' else f' ({origen})'}:** {evento['texto']}\n\n")
            else:
                f.write(f"**AXIOM · {evento.get('cerebro', '')}:** {evento['texto']}\n\n---\n\n")

    # ---------- herramientas ----------

    def _notas(self):
        for carpeta, subcarpetas, archivos in os.walk(self.raiz):
            subcarpetas[:] = [d for d in subcarpetas if not d.startswith(".") and d not in _OMITIR]
            for a in archivos:
                if a.endswith(".md"):
                    yield Path(carpeta) / a

    def _enlace(self, ruta: Path) -> str:
        return f"[[{ruta.relative_to(self.raiz).with_suffix('').as_posix()}]]"

    @herramienta(riesgo="seguro")
    def buscar_notas(self, consulta: Annotated[str, "Palabras clave a buscar en las notas"], cantidad: int = 6) -> str:
        """Busca en las notas de Obsidian del usuario y devuelve las más
        relevantes con un fragmento y el enlace [[nota]] para citarlas."""
        palabras = {p.lower() for p in _PALABRAS.findall(consulta)}
        if not palabras:
            return "Dame al menos una palabra de 3 letras o más."
        puntajes = []
        for ruta in self._notas():
            try:
                texto = ruta.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            bajo = texto.lower()
            aciertos = {p: bajo.count(p) for p in palabras}
            presentes = sum(1 for n in aciertos.values() if n)
            if presentes:
                titulo = ruta.stem.lower()
                puntaje = presentes * 10 + sum(min(n, 5) for n in aciertos.values()) + 15 * sum(p in titulo for p in palabras)
                puntajes.append((puntaje, ruta, texto, bajo))
        puntajes.sort(key=lambda x: -x[0])
        salida = []
        for _, ruta, texto, bajo in puntajes[:cantidad]:
            i = min((bajo.find(p) for p in palabras if p in bajo), default=0)
            fragmento = re.sub(r"\s+", " ", texto[max(0, i - 120): i + 240]).strip()
            salida.append(f"{self._enlace(ruta)}\n  …{fragmento}…")
        return "\n".join(salida) or f"No encontré notas con: {consulta}."

    @herramienta(riesgo="seguro")
    def leer_nota(self, nota: Annotated[str, "Nombre o ruta de la nota, como aparece en [[...]]"]) -> str:
        """Lee una nota de la bóveda de Obsidian."""
        nombre = nota.strip("[]").removesuffix(".md")
        ruta = (self.raiz / f"{nombre}.md").resolve()
        if not ruta.is_relative_to(self.raiz):
            return "Esa ruta está fuera de la bóveda."
        if not ruta.exists():  # [[nombre]] sin carpeta: se busca por nombre como hace Obsidian
            ruta = next((r for r in self._notas() if r.stem.lower() == Path(nombre).name.lower()), None)
            if ruta is None:
                return f"No existe la nota {nota}."
        texto = ruta.read_text(encoding="utf-8", errors="replace")
        return f"{self._enlace(ruta)}\n\n{texto[:8000]}" + ("\n[... recortado]" if len(texto) > 8000 else "")

    @herramienta(riesgo="vigilar")
    def anotar(self, titulo: Annotated[str, "Título de la nota"], contenido: Annotated[str, "Texto en markdown"]) -> str:
        """Guarda algo en una nota de Obsidian (AXIOM/notas/<titulo>.md). Si ya existe, agrega al final."""
        nombre = re.sub(r'[\\/:*?"<>|]', "-", titulo).strip() or "nota"
        ruta = self.propia / "notas" / f"{nombre}.md"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n\n{contenido.strip()}\n")
        return f"Anotado en {self._enlace(ruta)}."
