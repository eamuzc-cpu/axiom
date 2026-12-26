"""Memoria a largo plazo ordenada (propuesta 2 del informe de mejoras, el patrón de Mem0 sin instalar Mem0): datos
sueltos que AXIOM guarda de ti, tus proyectos, tus decisiones y tus tareas, para recuperarlos cuando vienen al caso.

- Es distinta de `recordar` (axiom/memoria.py), que busca en las conversaciones enteras: aquí va lo que vale la pena
  saber siempre («mi proyecto Mi Tienda es para farmacias de barrio», «decidí usar Django»), corto y corregible.
- Cada pedido recibe solo los 3 recuerdos que más calzan con lo que pediste (búsqueda FTS5 en SQLite, local).
- Se guardan diciendo «recuerda que…» (sin cerebro, al tiro) o los guarda el cerebro con anotar_recuerdo; se
  corrigen y se borran por número. Nada sale del PC salvo lo que se pega al pedido del cerebro en uso."""
import re
import sqlite3
import time
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta
from axiom.secretos import ocultar_al_guardar as ocultar

TIPOS = ("persona", "proyecto", "decision", "tarea", "dato")
_VACIAS = {"para", "como", "esta", "este", "esto", "pero", "porque", "cuando", "donde", "tengo", "tiene", "quiero",
           "puedes", "hacer", "algo", "sobre", "desde", "hasta", "todo", "todos", "cual", "cuales", "favor", "ahora",
           "dime", "dame", "tambien", "solo", "mismo", "entre", "otra", "otro", "eres", "estoy", "están", "estan"}
RECUERDA = re.compile(r"^\W*(?:(?:axi|axiom|oye)\W+)?(?:(?:recuerda|acu[eé]rdate\s+de)\s+(?:que\s+)?|"
                      r"(?:anota|apunta|toma\s+nota\s+de)\s+que\s+)(?P<x>.{6,})$", re.I)


def recuerdo_dicho(texto: str) -> str | None:
    """«Axi, recuerda que mi cumpleaños es el 3 de mayo» -> «mi cumpleaños es el 3 de mayo». No son recuerdos:
    «recuérdame…» (un recordatorio a una hora: programar_tarea), «anota en Obsidian…» (la bóveda) ni una pregunta
    («¿recuerdas que te dije…?»)."""
    m = RECUERDA.match(texto or "")
    if not m or "?" in texto or "¿" in texto:
        return None
    return m.group("x").strip().rstrip(".")


def _palabras(texto: str) -> list[str]:
    return [p for p in re.findall(r"\w{4,}", (texto or "").lower()) if p not in _VACIAS][:12]


class Recuerdos:
    def __init__(self, ruta: Path):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(ruta, check_same_thread=False)
        self._db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS recuerdos USING fts5(tipo UNINDEXED, texto, "
                         "creado UNINDEXED, actualizado UNINDEXED)")

    def anotar(self, texto: str, tipo: str = "dato") -> int:
        texto = ocultar(" ".join((texto or "").split()))  # una clave dicha por error no queda guardada
        if not texto:
            raise ValueError("¿Qué recuerdo?")
        tipo = tipo if tipo in TIPOS else "dato"
        ahora = time.strftime("%Y-%m-%d %H:%M")
        with self._db:
            igual = self._db.execute("SELECT rowid FROM recuerdos WHERE lower(texto) = lower(?)", (texto,)).fetchone()
            if igual:  # ya estaba: solo se refresca la fecha
                self._db.execute("UPDATE recuerdos SET actualizado = ? WHERE rowid = ?", (ahora, igual[0]))
                return igual[0]
            return self._db.execute("INSERT INTO recuerdos VALUES (?, ?, ?, ?)", (tipo, texto, ahora, ahora)).lastrowid

    def buscar(self, consulta: str, limite: int = 8) -> list[tuple[int, str, str, str]]:
        """(número, tipo, texto, actualizado), los que más calzan primero."""
        terminos = " OR ".join(f'"{p}"' for p in _palabras(consulta))
        if not terminos:
            return []
        return self._db.execute("SELECT rowid, tipo, texto, actualizado FROM recuerdos WHERE recuerdos MATCH ? "
                                "ORDER BY rank LIMIT ?", (terminos, limite)).fetchall()

    def todos(self, tipo: str = "") -> list[tuple[int, str, str, str]]:
        consulta = "SELECT rowid, tipo, texto, actualizado FROM recuerdos" + (" WHERE tipo = ?" if tipo else "")
        return self._db.execute(consulta + " ORDER BY rowid", (tipo,) if tipo else ()).fetchall()

    def corregir(self, numero: int, texto: str) -> bool:
        with self._db:
            return self._db.execute("UPDATE recuerdos SET texto = ?, actualizado = ? WHERE rowid = ?",
                                    (ocultar(texto.strip()), time.strftime("%Y-%m-%d %H:%M"), numero)).rowcount > 0

    def olvidar(self, numero: int) -> bool:
        with self._db:
            return self._db.execute("DELETE FROM recuerdos WHERE rowid = ?", (numero,)).rowcount > 0

    def contexto(self, pedido: str, cuantos: int = 3) -> str:
        """El bloque para el cerebro: solo lo que calza con este pedido (no la memoria entera en cada pedido)."""
        filas = self.buscar(pedido, cuantos)
        if not filas:
            return ""
        return ("[Lo que recuerdo del usuario y viene al caso (#número, por si hay que corregirlo)]\n"
                + "\n".join(f"#{n} ({tipo}) {texto}" for n, tipo, texto, _ in filas) + "\n[Fin de los recuerdos]")

    @staticmethod
    def _lineas(filas) -> str:
        return "\n".join(f"#{n} ({tipo}, {fecha[:10]}) {texto}" for n, tipo, texto, fecha in filas)

    # ---------- herramientas ----------

    @herramienta(riesgo="seguro")
    def anotar_recuerdo(self, texto: Annotated[str, "El dato, corto y completo («su proyecto Mi Tienda es para "
                                                    "farmacias de barrio»)"],
                        tipo: Annotated[str, "persona (sobre el usuario), proyecto, decision, tarea o dato"] = "dato") -> str:
        """Guarda algo que vale la pena recordar del usuario para siempre: datos suyos, de sus proyectos, decisiones
        que tomó o tareas pendientes. Úsala cuando diga «recuerda que…» o cuente algo importante y duradero."""
        return f"Anotado (#{self.anotar(texto, tipo)})."

    @herramienta(riesgo="seguro")
    def buscar_recuerdos(self, consulta: Annotated[str, "De qué tema; vacío = todos"] = "",
                         tipo: Annotated[str, "Solo un tipo: persona, proyecto, decision, tarea o dato"] = "") -> str:
        """Lo que AXIOM recuerda del usuario (datos, proyectos, decisiones, tareas), con su número para corregir o
        borrar."""
        filas = self.buscar(consulta, 20) if consulta.strip() else self.todos(tipo if tipo in TIPOS else "")
        if tipo in TIPOS:
            filas = [f for f in filas if f[1] == tipo]
        return self._lineas(filas) or "No tengo recuerdos de eso."

    @herramienta(riesgo="seguro")
    def corregir_recuerdo(self, numero: Annotated[int, "El #número del recuerdo"],
                          texto: Annotated[str, "Cómo debe quedar"]) -> str:
        """Corrige un recuerdo que quedó mal o cambió."""
        return f"Corregido el #{numero}." if self.corregir(numero, texto) else f"No existe el recuerdo #{numero}."

    @herramienta(riesgo="seguro")
    def olvidar_recuerdo(self, numero: Annotated[int, "El #número del recuerdo"]) -> str:
        """Borra un recuerdo para siempre (cuando el usuario pide olvidarlo o ya no es cierto)."""
        return f"Olvidé el #{numero}." if self.olvidar(numero) else f"No existe el recuerdo #{numero}."
