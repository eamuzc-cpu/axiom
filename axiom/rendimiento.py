"""Cuánto cuesta cada fuente de datos y cada ventana en vivo (tiempo y CPU por lectura), y si Windows está en
modo ahorro. Lo muestra Configuración > General > Rendimiento para decidir qué apagar."""
import ctypes
import threading
import time
import uuid
from dataclasses import dataclass

# Plan de energía «Economizador» de Windows (GUID fijo de Microsoft).
_PLAN_AHORRO = uuid.UUID("a1841308-3541-4fab-bc81-f71556f20b4a").bytes_le


@dataclass
class Costo:
    veces: int = 0
    errores: int = 0
    ms_total: float = 0.0
    cpu_ms_total: float = 0.0
    ultimo_ms: float = 0.0

    @property
    def ms_promedio(self) -> float:
        return self.ms_total / self.veces if self.veces else 0.0

    @property
    def cpu_ms_promedio(self) -> float:
        return self.cpu_ms_total / self.veces if self.veces else 0.0


class Estadisticas:
    """medir(nombre, fn) corre fn y anota su tiempo de reloj y su CPU (la de este hilo: lo que gasta un programa
    externo como nvidia-smi no entra en la CPU, sí en el tiempo). Se usa desde varios hilos."""

    def __init__(self):
        self._lock = threading.Lock()
        self._costos: dict[str, Costo] = {}
        self.desde = time.time()

    def medir(self, nombre: str, funcion):
        reloj, cpu = time.perf_counter(), time.thread_time()
        fallo = True
        try:
            resultado = funcion()
            fallo = False
            return resultado
        finally:
            ms, cpu_ms = (time.perf_counter() - reloj) * 1000, (time.thread_time() - cpu) * 1000
            with self._lock:
                c = self._costos.setdefault(nombre, Costo())
                c.veces += 1
                c.errores += fallo
                c.ms_total += ms
                c.cpu_ms_total += cpu_ms
                c.ultimo_ms = ms

    def foto(self) -> dict[str, Costo]:
        with self._lock:
            return {n: Costo(**vars(c)) for n, c in self._costos.items()}


COSTOS = Estadisticas()  # una para toda la app: fuentes de las tarjetas y ventanas del sistema


def resumen(costos: dict[str, Costo], segundos: float) -> list[tuple[str, str]]:
    """(nombre, texto) ordenado por CPU por minuto, el más caro primero."""
    minutos = max(segundos / 60, 1 / 60)
    filas = sorted(costos.items(), key=lambda kv: kv[1].cpu_ms_total, reverse=True)
    return [(n, f"{c.veces} lecturas · {c.ms_promedio:.0f} ms c/u · CPU {c.cpu_ms_promedio:.1f} ms c/u "
                f"({c.cpu_ms_total / minutos:.1f} ms/min)" + (f" · {c.errores} fallas" if c.errores else ""))
            for n, c in filas]


class _Energia(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte), ("BatteryFlag", ctypes.c_ubyte), ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte), ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]


pausar_en_ahorro = True  # hud.pausar_en_ahorro: lo pone el HUD al arrancar y al guardar la configuración
modo_juego = False  # el perfil gamer (axiom/perfil_pc.py): nada se lee solo mientras juegas


def pausado() -> bool:
    """¿Las lecturas automáticas (tarjetas y ventanas en vivo) deben esperar? Lo que pides igual se lee."""
    return modo_juego or (pausar_en_ahorro and en_ahorro())


def en_ahorro() -> bool:
    """¿Ahorro de batería encendido o plan de energía «Economizador»? En un PC de escritorio solo lo segundo."""
    try:
        energia = _Energia()
        if ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(energia)) and energia.SystemStatusFlag == 1:
            return True
        guid = ctypes.POINTER(ctypes.c_ubyte * 16)()
        if ctypes.windll.powrprof.PowerGetActiveScheme(None, ctypes.byref(guid)) != 0:
            return False
        try:
            return bytes(guid.contents) == _PLAN_AHORRO
        finally:
            ctypes.windll.kernel32.LocalFree(guid)
    except (AttributeError, OSError):  # fuera de Windows
        return False
