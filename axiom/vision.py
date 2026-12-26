"""Preguntarle algo a un modelo de visión sobre una imagen (captura de pantalla o archivo que le pasas a AXIOM).

API compatible con OpenAI con imágenes: por defecto Gemini (AXIOM_VISION_URL/MODELO en config: ajustes_plugins);
local: un modelo de visión en llama.cpp apuntando AXIOM_VISION_URL a http://127.0.0.1:8090/v1.
Con Gemini la imagen sale del PC.

Las cámaras las mira MiniCPM-o 4.5 en tu GPU (clase MiniCPM, config `camaras:`): la imagen no sale del PC."""
import base64
import io
import os
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

LADO_MAX = 1280  # se achica antes de mandarla: más rápido y barato
RAIZ = Path(__file__).resolve().parents[1]


def a_dato_url(imagen) -> str:
    copia = imagen.convert("RGB")
    copia.thumbnail((LADO_MAX, LADO_MAX))
    buffer = io.BytesIO()
    copia.save(buffer, format="JPEG", quality=85)
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def preguntar(imagen, instruccion: str, url: str | None = None, modelo: str | None = None) -> str:
    """url/modelo: otro servidor (MiniCPM local); sin ellos, el de la config (Gemini por defecto)."""
    from openai import OpenAI

    url = url or os.environ.get("AXIOM_VISION_URL", "https://generativelanguage.googleapis.com/v1beta/openai/")
    clave = os.environ.get(os.environ.get("AXIOM_VISION_CLAVE_ENV", "GEMINI_API_KEY"), "") or "sin-clave"
    cliente = OpenAI(base_url=url, api_key=clave, timeout=90)
    # Medido 2026-10-15 ubicando un botón: flash-lite con razonamiento mínimo 1,3 s y exacto;
    # gemini-3-flash-preview 25 s con el mismo resultado.
    extra = {"reasoning_effort": "minimal"} if "googleapis" in url else {}
    r = cliente.chat.completions.create(
        model=modelo or os.environ.get("AXIOM_VISION_MODELO", "gemini-3.1-flash-lite"),
        messages=[{"role": "user", "content": [{"type": "text", "text": instruccion},
                                               {"type": "image_url", "image_url": {"url": a_dato_url(imagen)}}]}],
        **extra,
    )
    return (r.choices[0].message.content or "").strip()


class MiniCPM:
    """MiniCPM-o 4.5 (OpenBMB, 9B; aquí su GGUF Q5_K_M + el proyector de visión, ~6,5 GB) en un llama-server propio, solo
    para las cámaras (pedido 2026-10-30). Aparte del cerebro local (8090: --models-max 1 lo cambiaría por Gemma en cada
    pregunta, y su apagado automático no ve estos pedidos). Arranca al primer uso, se apaga tras gpu.liberar_tras_s sin
    uso (regla de la VRAM),
    con --fit on se acomoda a la VRAM que quede, y con ComfyUI abierto no arranca (regla de la GPU): mira Gemini y la
    respuesta lo dice."""

    def __init__(self, cfg):
        from axiom.vram import Liberador

        self._cfg = cfg  # () -> la config de AXIOM (se relee: Configuración la cambia en vivo)
        self._proceso: subprocess.Popen | None = None
        self._candado = threading.Lock()
        self._en_uso = 0
        self._liberador = Liberador(self.soltar, ocupado=lambda: self._en_uso > 0)  # regla de la VRAM (axiom/vram.py)

    def _ajustes(self) -> dict:
        from axiom import config

        cfg = self._cfg()
        a = dict(config.obtener(cfg, "camaras.minicpm") or {})
        a.setdefault("servidor", (config.obtener(cfg, "cerebros.local.arranque") or [""])[0])
        return a

    def mirar(self, imagen, instruccion: str) -> str:
        """Lo que ve una cámara: MiniCPM si está elegido (camaras.vision) y se puede; si no, Gemini."""
        from axiom import config

        if config.obtener(self._cfg(), "camaras.vision", "minicpm") != "minicpm":
            return preguntar(imagen, instruccion)
        self._en_uso += 1
        try:
            try:
                url = self._asegurar()
            except RuntimeError as e:
                return f"(Lo miró Gemini: {e}.) " + preguntar(imagen, instruccion)
            return preguntar(imagen, instruccion, url=url, modelo="minicpm-o-4.5")
        finally:
            self._en_uso -= 1
            self._liberador.usar()  # se suelta tras gpu.liberar_tras_s sin otra pregunta

    def _asegurar(self) -> str:
        from axiom import gpu_comfy
        from axiom.cerebros.openai_compat import _atar_a_axiom

        a = self._ajustes()
        base = f"http://127.0.0.1:{int(a.get('puerto', 8091))}"
        with self._candado:
            if self._proceso is not None and self._proceso.poll() is None:
                return base + "/v1"
            if gpu_comfy.abierto():
                raise RuntimeError("ComfyUI está usando la GPU")
            for clave in ("servidor", "modelo", "mmproj"):
                if not a.get(clave) or not Path(a[clave]).exists():
                    raise RuntimeError(f"no encontré {clave} de MiniCPM ({a.get(clave) or 'sin configurar'})")
            log = RAIZ / "logs" / "vision_local.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with open(log, "ab") as salida:
                self._proceso = subprocess.Popen(
                    [a["servidor"], "-m", a["modelo"], "--mmproj", a["mmproj"], "--host", "127.0.0.1",
                     "--port", str(int(a.get("puerto", 8091))), "-c", "4096", "--fit", "on", "--no-webui",
                     "--reasoning", "off"],  # el 4.5 trae modo thinking: sin él responde rápido para la cámara
                    stdout=salida, stderr=salida, creationflags=subprocess.CREATE_NO_WINDOW)
            _atar_a_axiom(self._proceso.pid)  # si AXIOM se cae, Windows lo cierra (y suelta la VRAM)
            limite = time.monotonic() + 180
            while time.monotonic() < limite:
                if self._proceso.poll() is not None:
                    self._proceso = None
                    raise RuntimeError("llama-server se cerró al cargar MiniCPM (ver logs/vision_local.log)")
                try:
                    with urllib.request.urlopen(base + "/health", timeout=2) as r:
                        if r.status == 200:
                            return base + "/v1"
                except OSError:
                    pass  # 503 mientras carga
                time.sleep(0.5)
        self.soltar()
        raise RuntimeError("MiniCPM no cargó en 3 minutos")

    def soltar(self) -> bool:
        """Cierra MiniCPM y suelta su VRAM (regla de la VRAM, ComfyUI, modo gamer, salir). Devuelve si corría."""
        self._liberador.cancelar()
        with self._candado:
            proceso, self._proceso = self._proceso, None
        if proceso is None or proceso.poll() is not None:
            return False
        proceso.kill()
        return True
