"""Lo que AXIOM te manda solo por Telegram (Claude Code y el modo centinela): una captura de pantalla de cómo va todo,
con una frase de AXIOM arriba (config/frases.yaml) y el detalle abajo. Sin Telegram no hace nada.

  avisos.capturas: true          una captura con cada aviso
  avisos.captura_cada_s: 15      no más de una cada tanto (si terminan 10 descargas juntas, llega una sola foto)
Con la sesión bloqueada Windows no deja capturar: el aviso llega igual, solo con texto."""
import io
import threading
import time

PIE_MAX = 1024  # lo que Telegram acepta bajo una foto
ANCHO_MAX = 2560


def captura_jpeg(ventana: int | None = None) -> bytes | None:
    """El monitor donde está esa ventana (el de Claude Code) o el principal, en JPEG. None si no se puede (bloqueado)."""
    try:
        from PIL import ImageGrab

        caja = None
        if ventana:
            import win32api

            monitor = win32api.MonitorFromWindow(ventana, 2)  # MONITOR_DEFAULTTONEAREST
            caja = tuple(win32api.GetMonitorInfo(monitor)["Monitor"])
        imagen = ImageGrab.grab(bbox=caja, all_screens=caja is not None)
    except Exception:  # pantalla bloqueada, sin escritorio (servicio), ventana que ya no existe
        return None
    if imagen.width > ANCHO_MAX:
        imagen.thumbnail((ANCHO_MAX, ANCHO_MAX))
    salida = io.BytesIO()
    imagen.convert("RGB").save(salida, "JPEG", quality=80)
    return salida.getvalue()


class Avisos:
    def __init__(self, telegram=lambda: None, ajustes=lambda: {}, capturar=captura_jpeg, reloj=time.monotonic):
        """telegram: () -> PuertaTelegram o None (se pregunta cada vez: el bot arranca después)."""
        self._telegram, self._ajustes, self._capturar, self._reloj = telegram, ajustes, capturar, reloj
        self._ultima = -1e9
        self._candado = threading.Lock()

    @property
    def disponible(self) -> bool:
        tg = self._telegram()
        return bool(tg and tg.activo)

    def _captura(self, ventana: int | None) -> bytes | None:
        ajustes = self._ajustes()
        if not ajustes.get("capturas", True):
            return None
        with self._candado:
            ahora = self._reloj()
            if ahora - self._ultima < float(ajustes.get("captura_cada_s", 15)):
                return None
            self._ultima = ahora
        return self._capturar(ventana)

    def mandar(self, texto: str, botones=None, frase: str = "", ventana: int | None = None, captura: bool = True,
               extra: bytes | None = None, video: bytes | None = None, audio: bytes | None = None,
               nombre_audio: str = "audio.mp3") -> list[int]:
        """Captura + «frase» + texto, con los botones al final. Devuelve los ids de los mensajes (responder a cualquiera
        sirve para seguir con esa sesión de Claude). extra: la imagen del aviso (lo que generó ComfyUI): va ella como
        la foto, en vez de la captura de pantalla. video / audio: lo que generó ComfyUI, en vez de la foto."""
        tg = self._telegram()
        if not tg or not tg.activo:
            return []
        completo = f"{frase}\n\n{texto}" if frase else texto
        if video or audio:  # un video o audio de ComfyUI: va él, con el texto debajo (hasta 1024; si no, aparte)
            pie = completo if len(completo) <= PIE_MAX else frase or texto[:PIE_MAX - 1] + "…"
            ids = [tg.video(video, pie, botones) if video else tg.audio(audio, pie, nombre_audio, botones)]
            if len(completo) > PIE_MAX:
                ids.append(tg.avisar(texto))
            return [i for i in ids if i]
        imagen = extra or (self._captura(ventana) if captura else None)
        ids = []
        if imagen is None:
            ids.append(tg.avisar(completo, botones))
        elif len(completo) <= PIE_MAX:
            ids.append(tg.foto(imagen, completo, botones))
        else:  # la respuesta de Claude no cabe bajo la foto: la foto con la frase y el detalle aparte
            ids.append(tg.foto(imagen, frase or texto[:PIE_MAX - 1] + "…"))
            ids.append(tg.avisar(texto, botones))
        return [i for i in ids if i]
