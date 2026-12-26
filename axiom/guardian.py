"""AXIOM Guardián (propuesta 3 del informe de mejoras): mira tendencias del PC, no solo el momento, y avisa ANTES de
que algo falle. Una muestra por minuto (psutil + nvidia-smi), 24 h de historial en data/guardian.json.

Qué detecta:
  disco   el espacio libre baja: «C: se llena en ~3 días a este ritmo»
  fuga    un programa que no para de crecer en RAM (+1 GB en 30 min, casi sin bajar): posible fuga de memoria
  ram     RAM sobre el 90 % 5 minutos seguidos, con quién la ocupa
  cpu     CPU sobre el 90 % 10 minutos seguidos
  gpu     temperatura sobre el umbral 3 minutos seguidos
Solo sugiere: nunca cierra procesos ni termina trabajos solo (lo que sugiere, si lo pides, pasa por el Centinela).
Cada alerta, una vez por hora. Con ahorro de batería no mide (axiom/rendimiento.py)."""
import json
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from axiom.herramientas import herramienta

CADA_S = 60
HISTORIA = 24 * 60  # muestras (24 h)
REPETIR_S = 3600


@dataclass
class Alerta:
    clave: str
    texto: str
    sugerencia: str = ""


def pendiente(puntos: list[tuple[float, float]]) -> float:
    """Pendiente de mínimos cuadrados (unidades por segundo)."""
    n = len(puntos)
    if n < 2:
        return 0.0
    mt, mv = sum(t for t, _ in puntos) / n, sum(v for _, v in puntos) / n
    den = sum((t - mt) ** 2 for t, _ in puntos)
    return sum((t - mt) * (v - mv) for t, v in puntos) / den if den else 0.0


def medir() -> dict:
    import psutil

    from axiom.hud.sistema_datos import discos, nvidia

    procesos = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            procesos.append((p.info["name"] or "?", p.info["pid"], p.info["memory_info"].rss / 2**20))
        except (psutil.Error, AttributeError):
            continue
    gpu = nvidia()
    return {"t": time.time(), "cpu": psutil.cpu_percent(interval=0.5), "ram": psutil.virtual_memory().percent,
            "gpu_temp": getattr(gpu, "temp", None), "discos": {d.unidad: round(d.libre, 2) for d in discos()},
            "top": [list(p) for p in sorted(procesos, key=lambda p: -p[2])[:8]]}


class Guardian:
    def __init__(self, ruta: Path, ajustes=lambda: {}, avisar=None, medir=medir, pausado=lambda: False):
        """avisar(alerta): la app lo manda al HUD y, si no estás frente al PC, a Telegram."""
        self.ruta, self._ajustes, self._avisar, self._medir, self._pausado = Path(ruta), ajustes, avisar, medir, pausado
        self.muestras: deque = deque(maxlen=HISTORIA)
        self._alertado: dict[str, float] = {}
        self._parar = threading.Event()
        try:
            self.muestras.extend(json.loads(self.ruta.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    # ---------- análisis (puro: se prueba con muestras inventadas) ----------

    def analizar(self, ahora: float | None = None) -> list[Alerta]:
        m = list(self.muestras)
        if len(m) < 3:
            return []
        ajustes = self._ajustes()
        alertas = []
        ultimo = m[-1]
        recientes = [x for x in m if x["t"] >= ultimo["t"] - 3 * 3600]
        for unidad, libre in ultimo["discos"].items():
            puntos = [(x["t"], x["discos"][unidad]) for x in recientes if unidad in x.get("discos", {})]
            if len(puntos) < 30:
                continue
            caida = -pendiente(puntos) * 86400  # GB por día
            if caida > 0.5 and libre / caida < float(ajustes.get("disco_dias", 7)):
                dias = libre / caida
                cuando = f"~{dias:.0f} días" if dias >= 1.5 else f"~{dias * 24:.0f} horas"
                alertas.append(Alerta(f"disco{unidad}", f"💾 {unidad} se llena en {cuando} a este ritmo "
                                      f"(quedan {libre:.1f} GB, baja {caida:.1f} GB al día).".replace(".", ",", 2),
                                      f"mira qué ocupa más con «qué ocupa espacio en {unidad}» o limpia temporales"))
        ventana = [x for x in m if x["t"] >= ultimo["t"] - 30 * 60]
        if len(ventana) >= 20:
            alertas += self._fugas(ventana, float(ajustes.get("fuga_gb", 1.0)))
        for clave, campo, umbral, minutos, texto in (
                ("ram", "ram", float(ajustes.get("ram_pct", 90)), 5, "🧠 La RAM lleva {m} min sobre {u:.0f} %"),
                ("cpu", "cpu", float(ajustes.get("cpu_pct", 90)), 10, "🔥 La CPU lleva {m} min sobre {u:.0f} %"),
                ("gpu", "gpu_temp", float(ajustes.get("temperatura_gpu", 85)), 3, "🌡️ La GPU lleva {m} min sobre {u:.0f} °C")):
            tramo = m[-minutos:]
            if len(tramo) == minutos and all((x.get(campo) or 0) >= umbral for x in tramo):
                quien = ultimo["top"][0][0] if ultimo.get("top") else "?"
                sugerencia = (f"lo que más ocupa ahora es {quien}" if clave == "ram" else
                              "revisa «procesos por cpu»" if clave == "cpu" else "baja la carga o el perfil de energía")
                alertas.append(Alerta(clave, texto.format(m=minutos, u=umbral) + ".", sugerencia))
        return alertas

    @staticmethod
    def _fugas(ventana: list[dict], umbral_gb: float, propio: int | None = None) -> list[Alerta]:
        """Un mismo proceso (nombre + pid) que crece más de umbral_gb y casi nunca baja: posible fuga de memoria.
        AXIOM mismo (su python.exe) no cuenta: el 29/10 avisó de sí mismo y sugería cerrarlo («cierra python.exe»)."""
        propio = os.getpid() if propio is None else propio
        series: dict[tuple, list[float]] = {}
        for x in ventana:
            for nombre, pid, mb in x.get("top", []):
                if pid != propio:
                    series.setdefault((nombre, pid), []).append(mb)
        alertas = []
        for (nombre, pid), mb in series.items():
            if len(mb) < 0.8 * len(ventana):
                continue
            subidas = sum(b >= a for a, b in zip(mb, mb[1:]))
            crecio = (mb[-1] - mb[0]) / 1024
            if crecio >= umbral_gb and subidas >= 0.8 * (len(mb) - 1):
                gb = f"{crecio:.1f}".replace(".", ",")  # antes la coma caía en «python,exe»
                alertas.append(Alerta(f"fuga{pid}", f"📈 {nombre} creció {gb} GB de RAM en 30 min y no baja: "
                                      f"posible fuga de memoria (pid {pid}).",
                                      f"si no lo estás usando, ciérralo y ábrelo de nuevo («cierra {nombre}»; pide permiso)"))
        return alertas

    def nuevas(self, ahora: float | None = None) -> list[Alerta]:
        """Las alertas que no se avisaron en la última hora."""
        ahora = ahora or time.time()
        salida = []
        for a in self.analizar():
            if ahora - self._alertado.get(a.clave, -1e9) >= REPETIR_S:
                self._alertado[a.clave] = ahora
                salida.append(a)
        return salida

    def resumen(self) -> str:
        if not self.muestras:
            return "Todavía no tengo mediciones (tomo una por minuto)."
        u = self.muestras[-1]
        partes = [f"CPU {u['cpu']:.0f} %", f"RAM {u['ram']:.0f} %"]
        if u.get("gpu_temp") is not None:
            partes.append(f"GPU {u['gpu_temp']:.0f} °C")
        partes += [f"{d} {libre:.0f} GB libres" for d, libre in u["discos"].items()]
        horas = (u["t"] - self.muestras[0]["t"]) / 3600
        alertas = self.analizar()
        lineas = [f"🛡️ Guardián · {' · '.join(partes)} (historial de {horas:.1f} h)"]
        if u.get("top"):
            lineas.append("Más RAM: " + ", ".join(f"{n} {mb / 1024:.1f} GB" for n, _p, mb in u["top"][:3]))
        lineas += [f"{a.texto} Sugerencia: {a.sugerencia}." for a in alertas] or ["Sin tendencias preocupantes."]
        return "\n".join(lineas)

    def para_panel(self) -> dict:
        """Lo del panel: valores de ahora, la última hora (para las curvas), discos con su total y alertas."""
        import psutil

        from axiom.hud.sistema_datos import discos

        u = self.muestras[-1] if self.muestras else {}
        hora = list(self.muestras)[-60:]
        return {"cpu": u.get("cpu", psutil.cpu_percent(interval=None)), "ram": psutil.virtual_memory().percent,
                "gpu_temp": u.get("gpu_temp"),
                "discos": [{"unidad": d.unidad, "libre": round(d.libre, 1), "total": round(d.total, 1)} for d in discos()],
                "top": [[nombre, round(mb / 1024, 1)] for nombre, _pid, mb in u.get("top", [])[:3]],
                "alertas": [{"texto": a.texto, "sugerencia": a.sugerencia} for a in self.analizar()],
                "serie_cpu": [x["cpu"] for x in hora], "serie_ram": [x["ram"] for x in hora],
                "horas": round((u["t"] - self.muestras[0]["t"]) / 3600, 1) if u else 0}

    # ---------- el hilo ----------

    def tick(self) -> list[Alerta]:
        if self._pausado():
            return []
        self.muestras.append(self._medir())
        nuevas = self.nuevas()
        if len(self.muestras) % 10 == 0:
            self._guardar()
        for a in nuevas:
            if self._avisar:
                self._avisar(a)
        return nuevas

    def _guardar(self) -> None:
        try:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            self.ruta.write_text(json.dumps(list(self.muestras)), encoding="utf-8")
        except OSError:
            pass

    def iniciar(self) -> None:
        threading.Thread(target=self._correr, daemon=True, name="guardian").start()

    def detener(self) -> None:
        self._parar.set()
        self._guardar()

    def _correr(self) -> None:
        while not self._parar.wait(CADA_S):
            try:
                self.tick()
            except Exception:  # una medición rota (nvidia-smi colgado) no apaga al guardián
                continue

    # ---------- herramienta ----------

    @herramienta(riesgo="seguro")
    def salud_pc(self) -> str:
        """Salud del PC con tendencias de las últimas horas: discos que se llenan, programas que no paran de crecer en
        RAM (posibles fugas), CPU, RAM y temperatura de la GPU sostenidas. Sugiere qué hacer; no cierra nada solo."""
        return self.resumen()
