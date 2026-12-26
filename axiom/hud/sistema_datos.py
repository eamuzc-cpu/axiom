"""Datos de las ventanas del PC (uso y temperaturas), discos, procesos y modelo local. Sin Qt: cada ventana los pide
desde su propio hilo. Lo que se lee de afuera se convierte con funciones puras, que se prueban sin hardware.

Medido en este PC (2026-10-27): la GPU da todo por nvidia-smi (temperatura incluida); la CPU no: Windows niega la
zona térmica ACPI sin ser administrador y LibreHardwareMonitor no está instalado. Con LibreHardwareMonitor abierto
(o AXIOM como administrador) la temperatura de la CPU aparece sola. La VRAM por proceso no existe en Windows (WDDM):
del modelo local se muestra la de toda la GPU."""
import ctypes
import subprocess
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

import psutil

_SIN_VENTANA = 0x08000000  # que nvidia-smi no abra una consola


@dataclass(frozen=True)
class Gpu:
    nombre: str
    temp: float | None
    uso: float | None
    vram_usada: float | None  # GB
    vram_total: float | None
    watts: float | None


@dataclass(frozen=True)
class UsoPC:
    cpu: float
    cpu_temp: float | None
    ram: float
    ram_usada: float  # GB
    ram_total: float
    gpu: Gpu | None


@dataclass(frozen=True)
class Disco:
    unidad: str
    nombre: str
    total: float  # GB
    libre: float

    @property
    def usado(self) -> float:
        return self.total - self.libre

    @property
    def porcentaje(self) -> float:
        return 100 * self.usado / self.total if self.total else 0.0


@dataclass(frozen=True)
class Proceso:
    nombre: str
    cuantos: int  # procesos con ese nombre (Chrome abre muchos)
    cpu: float  # % del total de la CPU
    ram_mb: float


@dataclass(frozen=True)
class EstadoModelo:
    modelo: str
    estado: str  # listo | cargando | apagado | externo (lo levantó otro programa)
    velocidad: float | None  # tok/s de la última respuesta
    tokens: int | None
    apaga_en: int | None  # s que faltan para el apagado automático
    gpu: Gpu | None


# ---------- GPU y CPU ----------

def _numero(texto: str) -> float | None:
    try:
        return float(texto)
    except ValueError:
        return None  # «[N/A]» o «[Not Supported]»


def leer_nvidia(salida: str) -> Gpu | None:
    """Una línea de nvidia-smi: nombre, temperatura, uso, memoria usada y total (MiB), watts."""
    lineas = salida.strip().splitlines()
    if not lineas:
        return None
    partes = [p.strip() for p in lineas[0].split(",")]
    if len(partes) < 6:
        return None
    nombre, temp, uso, usada, total, watts = partes[:6]
    usada_n, total_n = _numero(usada), _numero(total)
    return Gpu(nombre, _numero(temp), _numero(uso), usada_n / 1024 if usada_n is not None else None,
               total_n / 1024 if total_n is not None else None, _numero(watts))


def nvidia() -> Gpu | None:
    try:
        salida = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,power.draw",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4, creationflags=_SIN_VENTANA).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return leer_nvidia(salida)


class Termometro:
    """Temperatura de la CPU: LibreHardwareMonitor u OpenHardwareMonitor (si están abiertos) o la zona térmica ACPI
    (si AXIOM corre como administrador). Si nada responde, no vuelve a probar por un minuto: WMI no es gratis."""

    def __init__(self):
        self._sin_fuente_hasta = 0.0

    def leer(self) -> float | None:
        if time.monotonic() < self._sin_fuente_hasta:
            return None
        valor = self._consultar()
        if valor is None:
            self._sin_fuente_hasta = time.monotonic() + 60
        return valor

    @staticmethod
    def _consultar() -> float | None:
        try:
            import pythoncom
            import win32com.client
        except ImportError:
            return None
        pythoncom.CoInitialize()
        try:
            # Los objetos COM viven en _buscar y mueren cuando devuelve: soltarlos después de CoUninitialize daba
            # «Win32 exception occurred releasing IUnknown» (visto 2026-10-27; la misma trampa de axiom/com.py).
            return Termometro._buscar(win32com.client)
        finally:
            pythoncom.CoUninitialize()

    @staticmethod
    def _buscar(cliente) -> float | None:
        for espacio in ("root\\LibreHardwareMonitor", "root\\OpenHardwareMonitor"):
            try:
                wmi = cliente.GetObject(f"winmgmts:{espacio}")
                sensores = list(wmi.ExecQuery("SELECT Identifier, Value FROM Sensor WHERE SensorType='Temperature'"))
                valores = [float(s.Value) for s in sensores if "cpu" in str(s.Identifier).lower()]
                if valores:
                    return round(max(valores), 1)
            except Exception:
                pass  # ese programa no está abierto
        try:
            wmi = cliente.GetObject("winmgmts:root\\WMI")
            zonas = [z.CurrentTemperature / 10 - 273.15
                     for z in wmi.ExecQuery("SELECT CurrentTemperature FROM MSAcpi_ThermalZoneTemperature")]
            if zonas:
                return round(max(zonas), 1)
        except Exception:
            pass  # sin permisos de administrador: «Acceso denegado»
        return None


class MuestreoPC:
    def __init__(self):
        psutil.cpu_percent(None)  # la primera medición marca el punto de partida
        self.termometro = Termometro()

    def leer(self) -> UsoPC:
        memoria = psutil.virtual_memory()
        return UsoPC(psutil.cpu_percent(None), self.termometro.leer(), memoria.percent, memoria.used / 2**30,
                     memoria.total / 2**30, nvidia())


# ---------- discos ----------

def _etiqueta(unidad: str) -> str:
    nombre = ctypes.create_unicode_buffer(261)
    if ctypes.windll.kernel32.GetVolumeInformationW(unidad, nombre, 261, None, None, None, None, 0):
        return nombre.value
    return ""


def discos() -> list[Disco]:
    """Los discos fijos (C:, D:…), sin pendrives ni lectores."""
    salida = []
    for particion in psutil.disk_partitions(all=False):
        if "fixed" not in particion.opts:
            continue
        try:
            uso = psutil.disk_usage(particion.mountpoint)
        except OSError:
            continue
        salida.append(Disco(particion.device.rstrip("\\"), _etiqueta(particion.mountpoint), uso.total / 2**30, uso.free / 2**30))
    return salida


# ---------- procesos ----------

def agrupar(muestras: list[tuple[str, float, float]], nucleos: int, cantidad: int = 5, por: str = "cpu") -> list[Proceso]:
    """[(nombre, % de un núcleo, RAM MB)] -> los que más consumen, sumados por programa (todos los chrome.exe juntos)."""
    grupos: dict[str, list[float]] = {}
    for nombre, cpu, ram in muestras:
        g = grupos.setdefault(nombre, [0, 0.0, 0.0])
        g[0] += 1
        g[1] += cpu
        g[2] += ram
    procesos = [Proceso(nombre.removesuffix(".exe"), int(n), cpu / max(1, nucleos), ram) for nombre, (n, cpu, ram) in grupos.items()]
    clave = (lambda p: (p.cpu, p.ram_mb)) if por == "cpu" else (lambda p: (p.ram_mb, p.cpu))
    return sorted(procesos, key=clave, reverse=True)[:cantidad]


class MuestreoProcesos:
    """El % de CPU de un proceso se mide entre dos lecturas: la primera solo marca el punto de partida."""

    def __init__(self):
        for p in psutil.process_iter():
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass

    def leer(self, cantidad: int = 5, por: str = "cpu") -> list[Proceso]:
        muestras = []
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                if p.pid == 0:  # «System Idle Process»: el tiempo libre, no un programa
                    continue
                muestras.append((p.info["name"] or "?", p.cpu_percent(None), p.info["memory_info"].rss / 2**20))
            except (psutil.Error, AttributeError):
                continue
        return agrupar(muestras, psutil.cpu_count() or 1, cantidad, por)


# ---------- modelo local ----------

def _salud(base_url: str) -> str:
    """listo (200) | cargando (llama-server responde 503 mientras carga el modelo) | apagado."""
    try:
        with urllib.request.urlopen(base_url.rstrip("/").removesuffix("/v1") + "/health", timeout=1):
            return "listo"
    except urllib.error.HTTPError as e:
        return "cargando" if e.code == 503 else "apagado"
    except (OSError, ValueError):
        return "apagado"


def estado_modelo(cerebro, cfg: dict, salud=_salud, gpu=nvidia) -> EstadoModelo:
    """cerebro: el CerebroOpenAI local si ya se armó (o None); cfg: cerebros.local de la config."""
    estado = salud(cfg.get("base_url", "http://127.0.0.1:8090/v1"))
    if estado != "apagado" and getattr(cerebro, "_proceso", None) is None:  # responde, pero no lo levantó AXIOM
        estado = "externo"
    apaga_en = None
    tras = getattr(cerebro, "_apagar_tras_s", None)
    if tras and getattr(cerebro, "_proceso", None) is not None and not getattr(cerebro, "_en_vuelo", 0):
        apaga_en = max(0, int(tras - (time.monotonic() - cerebro._ultimo_uso)))
    return EstadoModelo(cfg.get("modelo", "?"), estado, getattr(cerebro, "velocidad", None),
                        getattr(cerebro, "tokens_ultima", None), apaga_en, gpu())
