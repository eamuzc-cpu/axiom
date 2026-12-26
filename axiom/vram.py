"""REGLA DE LA VRAM (pedida por el usuario el 2026-10-30; vale para todo lo que se agregue a AXIOM):

    Todo modelo que AXIOM carga en la GPU —LLM, voz (TTS), oído (STT), visión o generación de imágenes, video o
    audio— se libera al terminar de usarlo. Nada queda cargado en reposo ocupando la tarjeta.

«Terminar» = `gpu.liberar_tras_s` segundos sin usarlo (60 por defecto: lo justo para seguir conversando sin recargar,
que cuesta 10-40 s según el modelo; 0 = al instante). ComfyUI hace lo suyo al terminar cada trabajo (/free,
gpu_comfy.liberar).

Quién la cumple: el cerebro local (llama-server, CerebroOpenAI._vigilar), Whisper y Gemma audio (voz/stt.py), la voz
Kokoro/Qwen (MotorGPU en voz/habla.py), MiniCPM de las cámaras (vision.py) y ComfyUI (gpu_comfy.py). Un modelo nuevo
que use VRAM se suelta con un Liberador: usar() cada vez que se usa, y su soltar() se llama solo."""
import threading

PLAZO_S = 60.0  # lo pone la app desde la config (gpu.liberar_tras_s) al arrancar y al guardar Configuración


def configurar(cfg: dict) -> None:
    global PLAZO_S
    PLAZO_S = max(0.0, float((cfg.get("gpu") or {}).get("liberar_tras_s", 60)))


def plazo() -> float:
    return PLAZO_S


class Liberador:
    """Llama soltar() cuando pasan plazo() segundos desde el último usar(). Si en ese momento ocupado() (a mitad de un
    pedido), vuelve a mirar en un segundo."""

    def __init__(self, soltar, ocupado=lambda: False):
        self._soltar, self._ocupado = soltar, ocupado
        self._timer: threading.Timer | None = None
        self._candado = threading.Lock()

    def usar(self) -> None:
        self._armar(plazo())

    def _armar(self, segundos: float) -> None:
        with self._candado:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(segundos, self._vencio)
            self._timer.daemon = True
            self._timer.start()

    def _vencio(self) -> None:
        if self._ocupado():
            self._armar(1.0)
            return
        try:
            self._soltar()
        except Exception:
            pass  # soltar es limpieza: nunca tumba a AXIOM

    def cancelar(self) -> None:
        with self._candado:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
