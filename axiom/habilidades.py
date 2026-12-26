"""Habilidades: instrucciones reutilizables en skills/**/SKILL.md, con el formato abierto agentskills.io (el mismo de
Claude, Hermes Agent y OpenJarvis):

    ---
    name: foto-producto
    description: Cuándo usarla, en una frase.
    platforms: [windows, linux]        # opcional: las que no dicen windows no se cargan
    metadata: {hermes: {category: productivity, tags: [...]}}
    ---
    Pasos, ejemplos, qué herramientas usar...

Pueden estar en categorías (skills/hermes/research/arxiv/SKILL.md, como Hermes) y traer archivos de apoyo
(references/, templates/, scripts/) que se leen con usar_habilidad(nombre, archivo). El cerebro ve solo el catálogo
(nombre + descripción) y lee la habilidad completa cuando el pedido calza.

Bucle de aprendizaje (de Hermes): AXIOM crea y mejora sus propias habilidades con gestionar_habilidad; quedan en
skills/aprendidas/ con `created_by: agent`. Las que vienen hechas (las tuyas, las de Hermes) no las toca."""
import re
import shutil
import time
import unicodedata
from pathlib import Path
from typing import Annotated

import yaml

from axiom.apps import PELIGROSOS, extension
from axiom.herramientas import herramienta

# Las habilidades de Hermes nombran las herramientas de Hermes; en AXIOM se llaman así.
EQUIVALENCIAS = (
    "terminal / execute_code → powershell · read_file → leer_archivo (leer_pdf, leer_word, leer_excel) · "
    "write_file / patch → escribir_archivo · search_files → buscar_archivos (nombres) o buscar_en_archivos "
    "(contenido) · web_search → buscar_web · web_extract → leer_pagina · vision_analyze → ver_imagen o ver_pantalla · "
    "image_generate → generar_imagen · browser_* → navegar · computer_use → ver_pantalla + clic_en + escribir_texto · "
    "delegate_task → delegar_tareas · todo_list → lista_de_tareas · memory → anotar_recuerdo · session_search → "
    "recordar · cronjob_manage → programar_tarea · send_message → enviar_a_telegram · skill_view → usar_habilidad · "
    "skill_manage → gestionar_habilidad · clarify → pregúntale al usuario en una frase")
NOMBRE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
MAX_DESCRIPCION = 120


def leer_skill(ruta: Path) -> tuple[dict, str]:
    texto = ruta.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n(.*)$", texto, re.S)
    if not m:
        raise ValueError(f"{ruta} no tiene frontmatter (--- name/description ---)")
    meta = yaml.safe_load(m.group(1)) or {}
    if not meta.get("name") or not meta.get("description"):
        raise ValueError(f"{ruta}: faltan name o description")
    return meta, m.group(2).strip()


def para_windows(meta: dict) -> bool:
    """`platforms:` de Hermes: sin la lista corre en todos; con ella, solo si trae windows."""
    plataformas = meta.get("platforms")
    return not plataformas or "windows" in [str(p).lower() for p in plataformas]


def categoria_de(meta: dict, ruta: Path, carpeta: Path) -> str:
    hermes = (meta.get("metadata") or {}).get("hermes") or {}
    if hermes.get("category") or meta.get("category"):
        return str(hermes.get("category") or meta.get("category"))
    partes = ruta.parent.relative_to(carpeta).parts
    return partes[-2] if len(partes) >= 2 else "general"


_VACIAS = {"del", "las", "los", "con", "para", "por", "una", "uno", "que"}


def _palabras(texto: str) -> set[str]:
    sin_tildes = unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()
    return {p for p in re.findall(r"[a-z0-9]{3,}", sin_tildes) if p not in _VACIAS}


class Habilidades:
    def __init__(self, carpeta: Path, bus=None):
        self.carpeta = carpeta
        self.bus = bus
        self.recargar()

    def recargar(self) -> None:
        self.indice: dict[str, tuple[str, Path]] = {}
        self.categorias: dict[str, str] = {}
        self.aprendidas: set[str] = set()
        self._activadores: dict[str, list[set[str]]] = {}
        for ruta in sorted(self.carpeta.rglob("SKILL.md")) if self.carpeta.exists() else []:
            if ".archivo" in ruta.parts:
                continue
            try:
                meta, _ = leer_skill(ruta)
            except (ValueError, yaml.YAMLError) as e:
                if self.bus:
                    self.bus.emitir("error", texto=f"habilidad no cargó: {e}")
                continue
            if not para_windows(meta) or meta["name"] in self.indice:
                continue
            self.indice[meta["name"]] = (" ".join(str(meta["description"]).split()), ruta)
            self.categorias[meta["name"]] = categoria_de(meta, ruta, self.carpeta)
            if meta.get("created_by") == "agent":
                self.aprendidas.add(meta["name"])
            # Las de Hermes no se adjuntan solas por el nombre («pdf», «maps», «github» saldrían en cualquier pedido):
            # las elige el cerebro desde el catálogo, salvo que traigan `activadores`.
            de_hermes = ruta.relative_to(self.carpeta).parts[0] == "hermes"
            frases = ([] if de_hermes else [meta["name"].replace("-", " ")]) + list(meta.get("activadores") or [])
            self._activadores[meta["name"]] = [_palabras(f) for f in frases if _palabras(f)]

    def coincidencia(self, pedido: str) -> str | None:
        """Determinista primero: si el pedido contiene el nombre de una habilidad (o uno de sus
        'activadores'), se adjunta sola. Un modelo de 4B rara vez decide leerla por su cuenta."""
        palabras = _palabras(pedido)
        for nombre, frases in self._activadores.items():
            if any(f <= palabras for f in frases):
                return nombre
        return None

    def instrucciones(self, nombre: str) -> str:
        return leer_skill(self.indice[nombre][1])[1]

    def catalogo(self) -> str:
        if not self.indice:
            return ""
        grupos: dict[str, list[str]] = {}
        for nombre, (descripcion, _r) in self.indice.items():
            grupos.setdefault(self.categorias[nombre], []).append(f"- {nombre}: {descripcion}")
        cuerpo = "\n".join(f"{categoria}:\n" + "\n".join(lineas) for categoria, lineas in sorted(grupos.items()))
        return (f"# Habilidades\n\nSi el pedido calza con una, léela primero con usar_habilidad. Si terminas algo de "
                f"varios pasos que valga repetir, guárdalo con gestionar_habilidad; si una habilidad estaba mal, "
                f"corrígela.\nLas que vienen de Hermes nombran sus herramientas; en AXIOM: {EQUIVALENCIAS}.\n{cuerpo}")

    @herramienta(riesgo="seguro")
    def usar_habilidad(self, nombre: Annotated[str, "Nombre exacto del catálogo de habilidades"],
                       archivo: Annotated[str, "Opcional: un archivo de apoyo de la habilidad (ej. references/api.md)"] = "") -> str:
        """Lee las instrucciones completas de una habilidad del catálogo antes de hacer la tarea, o uno de sus
        archivos de apoyo (references/, templates/, scripts/)."""
        if nombre not in self.indice:
            return f"No existe '{nombre}'. Disponibles: {', '.join(self.indice) or 'ninguna'}."
        _, ruta = self.indice[nombre]
        base = ruta.parent.resolve()
        if archivo:
            destino = (base / archivo).resolve()
            if not destino.is_relative_to(base) or not destino.is_file():
                return f"«{archivo}» no es un archivo de la habilidad {nombre}. Hay: {', '.join(self._apoyo(base))}."
            return destino.read_text(encoding="utf-8", errors="replace")
        _, cuerpo = leer_skill(ruta)
        extras = self._apoyo(base)
        return cuerpo + (f"\n\nArchivos de apoyo (léelos con archivo=…; los scripts corren desde {base}): "
                         f"{', '.join(extras)}" if extras else "")

    @staticmethod
    def _apoyo(base: Path) -> list[str]:
        return [p.relative_to(base).as_posix() for p in sorted(base.rglob("*"))
                if p.is_file() and p.name != "SKILL.md" and not p.name.startswith("MOC_")][:40]

    @herramienta(riesgo="seguro")
    def listar_habilidades(self, categoria: Annotated[str, "Opcional: solo esta categoría"] = "") -> str:
        """Las habilidades instaladas por categoría (las tuyas, las de Hermes y las que AXIOM aprendió)."""
        filas = [f"{self.categorias[n]} · {n}: {d}" + (" (aprendida)" if n in self.aprendidas else "")
                 for n, (d, _r) in sorted(self.indice.items(), key=lambda x: (self.categorias[x[0]], x[0]))
                 if not categoria or self.categorias[n] == categoria]
        return "\n".join(filas) or f"No hay habilidades{' en ' + categoria if categoria else ''}."

    # ---------- skill_manage de Hermes: el agente escribe y mejora sus propias habilidades ----------

    @herramienta(riesgo=lambda a, _c: "preguntar" if a.get("accion") == "escribir_archivo"
                 and extension(a.get("archivo", "")) in PELIGROSOS else "vigilar")  # un programa no se deja escrito sin ti
    def gestionar_habilidad(self, accion: Annotated[str, "crear, parchar, reescribir, escribir_archivo, borrar_archivo o archivar"],
                            nombre: Annotated[str, "En minúsculas con guiones (ej. ordenar-fotos-por-fecha)"],
                            descripcion: Annotated[str, "Con crear: cuándo usarla, en una frase corta"] = "",
                            contenido: Annotated[str, "crear/reescribir: las instrucciones; escribir_archivo: el archivo"] = "",
                            buscar: Annotated[str, "Con parchar: el texto exacto a reemplazar"] = "",
                            reemplazo: Annotated[str, "Con parchar: el texto nuevo"] = "",
                            archivo: Annotated[str, "Con escribir_archivo/borrar_archivo: ruta dentro de la habilidad"] = "") -> str:
        """Crea o mejora una habilidad propia de AXIOM (lo que aprendió haciendo): un procedimiento de varios pasos
        que funcionó, cómo resolvió un error difícil, una preferencia de cómo hacer algo. Solo toca las aprendidas
        (skills/aprendidas); las tuyas y las de Hermes no. archivar la saca del catálogo sin borrarla."""
        if not NOMBRE.match(nombre):
            raise ValueError("nombre: minúsculas, números y guiones, 2 a 64 letras (ej. ordenar-fotos-por-fecha).")
        carpeta = self.carpeta / "aprendidas" / nombre
        skill = carpeta / "SKILL.md"
        if accion == "crear":
            if nombre in self.indice:
                raise ValueError(f"Ya existe «{nombre}»: mejórala con parchar o reescribir.")
            descripcion = " ".join(descripcion.split())
            if not descripcion or len(descripcion) > MAX_DESCRIPCION or not contenido.strip():
                raise ValueError(f"crear pide descripcion (hasta {MAX_DESCRIPCION} letras) y contenido.")
            carpeta.mkdir(parents=True, exist_ok=True)
            meta = {"name": nombre, "description": descripcion, "created_by": "agent",
                    "created_at": time.strftime("%Y-%m-%d"), "platforms": ["windows"]}
            skill.write_text(f"---\n{yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)}---\n\n{contenido.strip()}\n",
                             encoding="utf-8")
            self.recargar()
            return f"Aprendí la habilidad «{nombre}»: {descripcion}"
        if nombre not in self.aprendidas:
            raise ValueError(f"«{nombre}» no es una habilidad aprendida por AXIOM: esa no la modifico.")
        ruta = self.indice[nombre][1]
        if accion in ("parchar", "reescribir"):
            meta, cuerpo = leer_skill(ruta)
            if accion == "parchar":
                if not buscar or cuerpo.count(buscar) != 1:
                    raise ValueError("parchar pide `buscar` con un texto que aparezca exactamente una vez.")
                cuerpo = cuerpo.replace(buscar, reemplazo)
            else:
                if not contenido.strip():
                    raise ValueError("reescribir pide el contenido nuevo.")
                cuerpo = contenido.strip()
            meta["updated_at"] = time.strftime("%Y-%m-%d")
            ruta.write_text(f"---\n{yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)}---\n\n{cuerpo}\n",
                            encoding="utf-8")
            return f"Mejoré la habilidad «{nombre}»."
        if accion in ("escribir_archivo", "borrar_archivo"):
            base = ruta.parent.resolve()
            destino = (base / archivo).resolve()
            if not archivo or not destino.is_relative_to(base) or destino.name == "SKILL.md":
                raise ValueError("archivo: una ruta dentro de la habilidad (ej. references/notas.md), no SKILL.md.")
            if accion == "borrar_archivo":
                destino.unlink(missing_ok=True)
                return f"Borré {archivo} de «{nombre}»."
            destino.parent.mkdir(parents=True, exist_ok=True)
            destino.write_text(contenido, encoding="utf-8")
            return f"Guardé {archivo} en «{nombre}»."
        if accion == "archivar":  # como el curator de Hermes: nunca se borra, se archiva
            archivo_dir = self.carpeta / "aprendidas" / ".archivo"
            archivo_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(ruta.parent), str(archivo_dir / f"{nombre}-{time.strftime('%Y%m%d%H%M%S')}"))
            self.recargar()
            return f"Archivé «{nombre}» (queda en skills/aprendidas/.archivo)."
        raise ValueError("accion: crear, parchar, reescribir, escribir_archivo, borrar_archivo o archivar.")
