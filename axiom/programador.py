"""Tareas programadas ("todos los días a las 9 recuérdame X", "a las 18:30
avísame que salga"). Portado de v1: un hilo mira cada 20 s una lista en JSON.

Al vencer, la tarea entra como pedido con origen "programado": se dice en
voz alta, pero nada que pida confirmación puede ejecutarse (no hay nadie
mirando para confirmar)."""
import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Annotated

from axiom import disco
from axiom.herramientas import herramienta

REVISAR_CADA = 20  # segundos


class Programador:
    def __init__(self, ruta: Path, al_vencer):
        self._ruta = ruta
        self._al_vencer = al_vencer
        self._lock = threading.Lock()
        self._parar = threading.Event()
        try:
            self._tareas: list[dict] = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else []
        except ValueError:  # quedó a medias: AXIOM arranca igual y el archivo se guarda aparte
            ruta.replace(ruta.with_suffix(".dañado.json"))
            self._tareas = []

    def iniciar(self) -> None:
        threading.Thread(target=self._correr, daemon=True, name="programador").start()

    def detener(self) -> None:
        self._parar.set()

    def _guardar(self) -> None:
        disco.escribir(self._ruta, json.dumps(self._tareas, ensure_ascii=False, indent=2))

    @herramienta(riesgo="seguro")
    def programar_tarea(self, hora: Annotated[str, "HH:MM en 24 horas"], tarea: Annotated[str, "Qué hacer o recordar a esa hora"],
                        todos_los_dias: Annotated[bool, "true = se repite a diario; false = una sola vez"] = False) -> str:
        """Programa algo para más tarde: un recordatorio o un pedido que AXIOM hará solo a esa hora."""
        hora = datetime.strptime(hora, "%H:%M").strftime("%H:%M")  # valida y normaliza 9:05 -> 09:05
        with self._lock:
            self._tareas.append({"hora": hora, "tarea": tarea, "diaria": todos_los_dias, "ultima": None})
            self._guardar()
        cuando = "todos los días" if todos_los_dias else ("hoy" if hora > datetime.now().strftime("%H:%M") else "mañana")
        return f"Listo: {cuando} a las {hora}, {tarea}."

    @herramienta(riesgo="seguro")
    def tareas_programadas(self) -> str:
        """Lista las tareas programadas con su número."""
        with self._lock:
            return "\n".join(f"[{i}] {t['hora']} {'(diaria)' if t['diaria'] else '(una vez)'}: {t['tarea']}"
                             for i, t in enumerate(self._tareas)) or "No hay tareas programadas."

    @herramienta(riesgo="seguro")
    def borrar_tarea(self, numero: Annotated[int, "Número que muestra tareas_programadas"]) -> str:
        """Borra una tarea programada."""
        with self._lock:
            if not 0 <= numero < len(self._tareas):
                return f"No existe la tarea {numero}."
            t = self._tareas.pop(numero)
            self._guardar()
        return f"Borrada: {t['tarea']}."

    def revisar(self, ahora: datetime | None = None) -> list[str]:
        """Devuelve las tareas que vencen ahora (y las marca). Separado del hilo para poder probarlo."""
        ahora = ahora or datetime.now()
        hoy, hora = ahora.strftime("%Y-%m-%d"), ahora.strftime("%H:%M")
        vencidas = []
        with self._lock:
            for t in list(self._tareas):
                if t["hora"] == hora and t["ultima"] != hoy:
                    vencidas.append(t["tarea"])
                    if t["diaria"]:
                        t["ultima"] = hoy
                    else:
                        self._tareas.remove(t)
            if vencidas:
                self._guardar()
        return vencidas

    def _correr(self) -> None:
        while not self._parar.wait(REVISAR_CADA):
            for tarea in self.revisar():
                self._al_vencer(tarea)
