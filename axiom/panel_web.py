"""Panel central (propuesta 8 del informe de mejoras): una página local, de SOLO LECTURA, con lo que pasa en AXIOM:
cerebro y latencias (voz, primera palabra, total), acciones recientes (id, estado, duración), encargos, rutinas,
laboratorios, Claude Code, salud del PC (Guardián) y alertas. Sin dependencias nuevas: http.server de Python y una
página que se actualiza sola cada 5 s.

http://127.0.0.1:8767/?token=…  (solo este PC; el token, nuevo en cada arranque, evita que otra página web lo lea).
Se abre con «abre el panel». No tiene botones a propósito: actuar se hace por AXIOM y su Centinela (el panel no
duplica el control ni se salta los permisos)."""
import json
import secrets
import statistics
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from axiom.herramientas import herramienta
from axiom.http_local import ServidorLocal

PUERTO = 8777  # 8766/8767 los usa WSL (wslrelay) en este PC


class Metricas:
    """Oyente del bus: lo reciente de cada etapa, para el panel (en memoria; el detalle completo está en logs/)."""

    def __init__(self):
        self.respuestas: deque = deque(maxlen=40)
        self.acciones: deque = deque(maxlen=60)
        self.alertas: deque = deque(maxlen=30)
        self.audio: deque = deque(maxlen=40)

    def __call__(self, e: dict) -> None:
        hora = time.strftime("%H:%M:%S", time.localtime(e["hora"]))
        if e["tipo"] == "respuesta" and e.get("segundos") is not None:
            self.respuestas.append({"hora": hora, "cerebro": e.get("cerebro"), "modelo": e.get("modelo"),
                                    "segundos": round(e["segundos"], 2), "rapido": bool(e.get("rapido")),
                                    "primera": round(e["primera"], 2) if e.get("primera") is not None else None})
        elif e["tipo"] == "herramienta" and "id" in e:
            self.acciones.append({"hora": hora, "id": e["id"], "nombre": e["nombre"], "estado": e.get("estado"),
                                  "ms": e.get("ms"), "nivel": e.get("nivel"), "origen": e.get("origen"),
                                  "resultado": str(e.get("resultado", ""))[:140]})
        elif e["tipo"] == "audio":
            self.audio.append({"hora": hora, "ms": e.get("ms"), "motor": e.get("motor"), "segundos": e.get("segundos")})
        elif e["tipo"] == "error" or (e["tipo"] == "centinela" and e.get("evento") == "novedad"):
            self.alertas.append({"hora": hora, "texto": str(e.get("texto", ""))[:300]})

    def resumen(self) -> dict:
        def mediana(valores):
            valores = [v for v in valores if v is not None]
            return round(statistics.median(valores), 2) if valores else None

        cerebro = [r for r in self.respuestas if not r["rapido"]]
        return {"primera_palabra_s": mediana(r["primera"] for r in cerebro),
                "respuesta_s": mediana(r["segundos"] for r in cerebro),
                "orden_rapida_s": mediana(r["segundos"] for r in self.respuestas if r["rapido"]),
                "transcribir_ms": mediana(a["ms"] for a in self.audio),
                "acciones_ok": sum(a["estado"] == "ok" for a in self.acciones),
                "acciones_error": sum(a["estado"] == "error" for a in self.acciones),
                "acciones_denegadas": sum(a["estado"] == "denegado" for a in self.acciones)}


class Panel:
    def __init__(self, metricas: Metricas, estado=lambda: {}, puerto: int = PUERTO):
        """estado: () -> dict con lo demás (encargos, rutinas, Claude Code, PC…), lo arma la app."""
        self.metricas, self._estado, self.puerto = metricas, estado, puerto
        self.token = secrets.token_urlsafe(16)
        self._servidor: ServidorLocal | None = None
        self._cache: tuple[float, dict] = (0.0, {})
        self._candado = threading.Lock()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.puerto}/?token={self.token}"

    def datos(self) -> dict:
        with self._candado:  # varias pestañas abiertas no multiplican el trabajo: 3 s de caché
            if time.time() - self._cache[0] < 3:
                return self._cache[1]
            try:
                extra = self._estado()
            except Exception as e:  # una parte rota no deja el panel en blanco
                extra = {"error": str(e)}
            datos = {"hora": time.strftime("%H:%M:%S"), "metricas": self.metricas.resumen(),
                     "respuestas": list(self.metricas.respuestas)[-24:], "acciones": list(self.metricas.acciones)[-25:],
                     "alertas": list(self.metricas.alertas)[-10:], **extra}
            self._cache = (time.time(), datos)
            return datos

    def iniciar(self) -> bool:
        panel = self

        class Manejador(BaseHTTPRequestHandler):
            def do_GET(self):
                partes = urlparse(self.path)
                if not secrets.compare_digest(parse_qs(partes.query).get("token", [""])[0], panel.token):
                    self.send_response(403)
                    self.end_headers()
                    return
                if partes.path == "/estado.json":
                    cuerpo, tipo = json.dumps(panel.datos(), ensure_ascii=False, default=str).encode(), "application/json"
                else:
                    cuerpo, tipo = PAGINA.replace("__TOKEN__", panel.token).encode(), "text/html; charset=utf-8"
                self.send_response(200)
                self.send_header("Content-Type", tipo)
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(cuerpo)

            def log_message(self, *_):
                pass

        for puerto in range(self.puerto, self.puerto + 10):  # ocupado: el siguiente (el token cambia igual en cada arranque)
            try:
                self._servidor = ServidorLocal(("127.0.0.1", puerto), Manejador)
                self.puerto = puerto
                break
            except OSError:
                continue
        else:
            return False
        threading.Thread(target=self._servidor.serve_forever, daemon=True, name="panel").start()
        return True

    def detener(self) -> None:
        if self._servidor is not None:
            self._servidor.shutdown()

    @herramienta(riesgo="seguro")
    def abrir_panel(self) -> str:
        """Abre en el navegador el panel de AXIOM (solo lectura): latencias, últimas acciones, encargos, rutinas,
        laboratorios, Claude Code, salud del PC y alertas."""
        if self._servidor is None:
            return f"El panel no pudo arrancar (¿el puerto {self.puerto} está ocupado?)."
        webbrowser.open(self.url)
        return "Abrí el panel de AXIOM en el navegador."


# La página vive aparte (axiom/panel.html): HTML, CSS y JS de verdad, sin nada de internet (sirve sin conexión).
PAGINA = Path(__file__).with_name("panel.html").read_text(encoding="utf-8")
