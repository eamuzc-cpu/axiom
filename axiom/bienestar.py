"""Bienestar: saludo de la mañana y aviso de pausa tras muchas horas seguidas en el PC.

El uso se mide con la última vez que tocaste teclado o mouse (GetLastInputInfo de Windows):
  - estás frente al PC si lo tocaste en los últimos 2 minutos;
  - si lo dejas 10 minutos, eso ya fue una pausa y el conteo vuelve a cero;
  - el saludo sale una vez al día, la primera vez que estás frente al PC entre las 5 y las 12.
Si sigues sin parar después del aviso, repite cada 30 minutos."""
import ctypes
import json
import threading
from datetime import datetime
from pathlib import Path

REVISAR_CADA = 30  # segundos
PRESENTE_S = 120  # tocaste el PC hace menos de esto = estás ahí
PAUSA_REAL_S = 600  # sin tocarlo esto = descansaste
REPETIR_S = 30 * 60
MANANA = (5, 12)  # horas en que se saluda


def segundos_inactivo() -> float:
    """Segundos desde la última tecla o movimiento del mouse (Windows)."""

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    ctypes.windll.kernel32.GetTickCount.restype = ctypes.c_uint32
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000.0  # el contador da la vuelta a los 49 días


class Bienestar:
    def __init__(self, ruta: Path, ajustes, avisar, inactivo=segundos_inactivo):
        """ajustes() -> dict con saludo_manana y pausa_cada_min (se lee en cada revisión: Configuración aplica al tiro).
        avisar(tipo, minutos) con tipo "saludo" o "pausa"."""
        self._ruta = ruta
        self._ajustes = ajustes
        self._avisar = avisar
        self._inactivo = inactivo
        self._parar = threading.Event()
        try:
            self._estado = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}
        except (OSError, ValueError):
            self._estado = {}
        self._desde: float | None = None  # inicio del tramo de uso seguido
        self._ultimo_aviso: float | None = None

    def iniciar(self) -> None:
        threading.Thread(target=self._correr, daemon=True, name="bienestar").start()

    def detener(self) -> None:
        self._parar.set()

    def revisar(self, ahora: datetime, inactivo_s: float) -> list[tuple[str, int]]:
        """Qué avisar ahora: [("saludo", 0)] y/o [("pausa", minutos_seguidos)]. Separado del hilo para probarlo."""
        cfg = self._ajustes() or {}
        t = ahora.timestamp()
        presente = inactivo_s < PRESENTE_S
        if inactivo_s >= PAUSA_REAL_S:  # descansó: el tramo vuelve a cero
            self._desde = self._ultimo_aviso = None
        elif presente and self._desde is None:
            self._desde = t
        avisos = []
        hoy = ahora.strftime("%Y-%m-%d")
        if (cfg.get("saludo_manana", True) and presente and MANANA[0] <= ahora.hour < MANANA[1]
                and self._estado.get("saludo") != hoy):
            self._estado["saludo"] = hoy
            self._guardar()
            avisos.append(("saludo", 0))
        cada = int(cfg.get("pausa_cada_min", 120) or 0) * 60
        if cada and presente and self._desde is not None:
            seguido = t - self._desde
            if seguido >= cada and (self._ultimo_aviso is None or t - self._ultimo_aviso >= REPETIR_S):
                self._ultimo_aviso = t
                avisos.append(("pausa", int(seguido // 60)))
        return avisos

    def marcar_saludo(self) -> None:
        """Hoy ya hubo bienvenida (axiom/bienvenida.py): no repetir el «buenos días»."""
        self._estado["saludo"] = datetime.now().strftime("%Y-%m-%d")
        self._guardar()

    def _guardar(self) -> None:
        try:
            self._ruta.parent.mkdir(parents=True, exist_ok=True)
            self._ruta.write_text(json.dumps(self._estado), encoding="utf-8")
        except OSError:
            pass  # sin guardar, a lo más saluda dos veces el mismo día

    def _correr(self) -> None:
        while not self._parar.wait(REVISAR_CADA):
            try:
                for tipo, minutos in self.revisar(datetime.now(), self._inactivo()):
                    self._avisar(tipo, minutos)
            except Exception as e:  # el bienestar nunca tumba a AXIOM
                print(f"[bienestar] {e}")
