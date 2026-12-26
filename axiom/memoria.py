"""Memoria de conversación en SQLite con búsqueda de texto completo (FTS5).
Es un oyente más del bus: guarda pedidos y respuestas sin que el resto lo sepa."""
import re
import sqlite3
import time
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta
from axiom.secretos import ocultar_al_guardar


class Memoria:
    def __init__(self, ruta: Path):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(ruta, check_same_thread=False)
        self._db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS turnos USING fts5(fecha UNINDEXED, rol UNINDEXED, cerebro UNINDEXED, texto)")

    def __call__(self, evento: dict) -> None:
        if evento["tipo"] == "pedido":
            self.guardar("usuario", evento["texto"], evento.get("origen", ""))
        elif evento["tipo"] == "respuesta":
            self.guardar("axiom", evento["texto"], evento.get("cerebro", ""))

    def guardar(self, rol: str, texto: str, cerebro: str = "") -> None:
        with self._db:
            # Una clave o tarjeta dicha en el chat no queda en la base (la busca «recordar» y llega al modelo).
            self._db.execute("INSERT INTO turnos VALUES (?, ?, ?, ?)", (time.strftime("%Y-%m-%d %H:%M"), rol, cerebro,
                                                                        ocultar_al_guardar(texto)))

    def buscar(self, consulta: str, limite: int = 8, desde: str = "") -> list[tuple]:
        # Palabras sueltas unidas con OR: la sintaxis de FTS5 rompe con signos como ¿ ? : "
        terminos = " OR ".join(f'"{p}"' for p in re.findall(r"\w{3,}", consulta))
        if not terminos:
            return []
        return self._db.execute(
            "SELECT fecha, rol, texto FROM turnos WHERE turnos MATCH ? AND fecha >= ? ORDER BY rank LIMIT ?",
            (terminos, desde, limite),
        ).fetchall()

    @herramienta(riesgo="seguro")
    def recordar(self, consulta: Annotated[str, "Palabras clave de lo que se habló"],
                 dias: Annotated[int, "Buscar solo en los últimos N días; 0 = todo"] = 0) -> str:
        """Busca en las conversaciones anteriores con AXIOM (todas, con fecha y hora)."""
        desde = time.strftime("%Y-%m-%d", time.localtime(time.time() - dias * 86400)) if dias else ""
        filas = self.buscar(consulta, 10, desde)
        if not filas:
            return f"No encontré conversaciones sobre: {consulta}."
        return "\n".join(f"[{fecha}] {'Usuario' if rol == 'usuario' else 'AXIOM'}: {texto[:300]}" for fecha, rol, texto in filas)
