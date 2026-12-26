"""Pomodoro: ciclos de foco y descanso con aviso por voz al terminar cada tramo.

Vive en el núcleo (no en la ventana): sigue corriendo y avisando aunque cierres la ventana, y se maneja por voz
(«inicia un pomodoro de 30 minutos», «pausa el pomodoro», «¿cuánto me queda?»). La ventana solo lo muestra.
La cuenta usa el reloj monotónico: no se descuadra si cambia la hora de Windows."""
import threading
import time
from typing import Annotated

from axiom.herramientas import herramienta

FASES = ("quieto", "foco", "descanso")


class Pomodoro:
    def __init__(self, bus=None, avisar=None, reloj=time.monotonic):
        """avisar(evento, estado): evento = fin_foco | fin_descanso | fin (se dice en voz alta)."""
        self._bus = bus
        self._avisar = avisar
        self._reloj = reloj
        self._candado = threading.Lock()
        self._hilo: threading.Thread | None = None
        self.fase = "quieto"
        self.foco_s, self.descanso_s, self.ciclos, self.ciclo = 25 * 60, 5 * 60, 4, 0
        self._fin: float | None = None  # cuándo termina el tramo actual
        self._pausa: float | None = None  # lo que quedaba al pausar

    # ---------- control ----------

    def iniciar(self, foco_min: float = 25, descanso_min: float = 5, ciclos: int = 4) -> None:
        with self._candado:
            self.foco_s, self.descanso_s = max(60, foco_min * 60), max(60, descanso_min * 60)
            self.ciclos, self.ciclo, self.fase = max(1, int(ciclos)), 1, "foco"
            self._fin, self._pausa = self._reloj() + self.foco_s, None
        self._arrancar_hilo()

    def pausar(self) -> bool:
        with self._candado:
            if self.fase == "quieto" or self._pausa is not None:
                return False
            self._pausa, self._fin = max(0.0, self._fin - self._reloj()), None
            return True

    def reanudar(self) -> bool:
        with self._candado:
            if self._pausa is None:
                return False
            self._fin, self._pausa = self._reloj() + self._pausa, None
            return True

    def detener(self) -> None:
        with self._candado:
            self.fase, self.ciclo, self._fin, self._pausa = "quieto", 0, None, None

    def estado(self) -> dict:
        with self._candado:
            total = self.foco_s if self.fase == "foco" else self.descanso_s if self.fase == "descanso" else 0
            restante = self._pausa if self._pausa is not None else max(0.0, self._fin - self._reloj()) if self._fin else 0.0
            return {"fase": self.fase, "ciclo": self.ciclo, "ciclos": self.ciclos, "restante": restante, "total": total,
                    "pausado": self._pausa is not None}

    # ---------- el paso del tiempo ----------

    def revisar(self) -> list[str]:
        """Avanza de tramo si terminó. Devuelve los eventos (fin_foco, fin_descanso, fin). Separado del hilo para probarlo."""
        with self._candado:
            if self._fin is None or self._reloj() < self._fin:
                return []
            if self.fase == "foco" and self.ciclo < self.ciclos:
                self.fase, self._fin = "descanso", self._reloj() + self.descanso_s
                return ["fin_foco"]
            if self.fase == "descanso":
                self.fase, self.ciclo, self._fin = "foco", self.ciclo + 1, self._reloj() + self.foco_s
                return ["fin_descanso"]
            self.fase, self._fin = "quieto", None  # terminó el último foco: listo el pomodoro completo
            return ["fin"]

    def _arrancar_hilo(self) -> None:
        if self._hilo is None or not self._hilo.is_alive():
            self._hilo = threading.Thread(target=self._correr, daemon=True, name="pomodoro")
            self._hilo.start()

    def _correr(self) -> None:
        while self.fase != "quieto":
            for evento in self.revisar():
                if self._avisar:
                    self._avisar(evento, self.estado())
            time.sleep(0.5)

    # ---------- herramientas ----------

    @herramienta(riesgo="seguro")
    def iniciar_pomodoro(self, minutos_foco: Annotated[float, "Minutos de cada tramo de foco"] = 25,
                         minutos_descanso: Annotated[float, "Minutos de cada descanso"] = 5,
                         ciclos: Annotated[int, "Cuántos tramos de foco"] = 4) -> str:
        """Inicia un pomodoro (temporizador de foco con descansos) y lo muestra en pantalla. Avisa por voz al terminar
        cada tramo."""
        self.iniciar(minutos_foco, minutos_descanso, ciclos)
        if self._bus:
            self._bus.emitir("ventana", nombre="pomodoro", accion="mostrar")
        return f"Pomodoro iniciado: {ciclos} tramos de {minutos_foco:g} min de foco con {minutos_descanso:g} min de descanso."

    @herramienta(riesgo="seguro")
    def pausar_pomodoro(self, reanudar: Annotated[bool, "true = reanudar el que está en pausa"] = False) -> str:
        """Pausa el pomodoro en curso, o lo reanuda si reanudar es true."""
        if reanudar:
            return "Pomodoro reanudado." if self.reanudar() else "No hay un pomodoro en pausa."
        return "Pomodoro en pausa." if self.pausar() else "No hay un pomodoro corriendo."

    @herramienta(riesgo="seguro")
    def detener_pomodoro(self) -> str:
        """Detiene y descarta el pomodoro en curso."""
        self.detener()
        return "Pomodoro detenido."

    @herramienta(riesgo="seguro")
    def estado_pomodoro(self) -> str:
        """Cuánto le queda al pomodoro: tramo actual, minutos restantes y ciclo."""
        e = self.estado()
        if e["fase"] == "quieto":
            return "No hay un pomodoro corriendo."
        minutos, segundos = divmod(int(e["restante"]), 60)
        pausa = " (en pausa)" if e["pausado"] else ""
        return f"{e['fase'].capitalize()}{pausa}: quedan {minutos}:{segundos:02d}. Ciclo {e['ciclo']} de {e['ciclos']}."
