"""Voz de entrada: el micrófono (palmadas o «hablar»), la transcripción y lo que se guarda de cada grabación.
Lo que AXIOM dice en voz alta (`_decir`) está en conversacion.py."""
import asyncio
import threading
import time

from axiom.personalidad import normalizar_nombre
from axiom.rapido import es_cancelacion
from axiom.relevo import RELEVO


def _pitido() -> None:
    import winsound

    winsound.Beep(880, 100)


class VozMixin:
    def escuchar(self) -> None:
        """Graba sin palmadas (botón del micrófono en el HUD, /escuchar)."""
        if not self.mic:
            self.bus.emitir("error", texto="micrófono apagado")
            return
        if self.voz:
            self.voz.callar()
        if self.mic_pausado:  # tocar el micrófono con la pausa puesta no grababa nada (visto): pedirlo la quita
            self.pausar_microfono(False)
        self.bus.emitir("palmadas")
        self.bus.emitir("fase", valor="escuchando")
        if self.stt:
            self.stt.preparar()  # Whisper carga mientras hablas
        self.mic.grabar_ahora()

    def pausar_microfono(self, pausado: bool) -> None:
        self.mic_pausado = pausado
        self.bus.emitir("microfono", pausado=pausado)

    def _iniciar_microfono(self) -> None:
        from axiom.voz.microfono import AjustesGrabacion, Microfono
        from axiom.voz.palmadas import AjustesPalmadas
        from axiom.voz.stt import Transcriptor

        voz = self.cfg.get("voz", {})
        bucle = self.bucle

        def avisar(texto: str) -> None:  # avisos del micrófono y la transcripción: a la consola y al registro
            print(texto)
            bucle.call_soon_threadsafe(lambda: self.bus.emitir("estado", valor=texto.removeprefix("[voz] ")))

        if self.stt is None:
            if voz.get("stt", {}).get("motor") == "gemma-audio":
                self._gpu_para_gemma()
            # liberar_whisper_min ya no existe: lo reemplazó la regla de la VRAM (gpu.liberar_tras_s, axiom/vram.py)
            self.stt = Transcriptor(**{k: v for k, v in voz.get("stt", {}).items() if k != "liberar_whisper_min"})
            self.stt.avisar = avisar
            self.stt.precargar()

        def al_oir_palmadas():
            threading.Thread(target=_pitido, daemon=True).start()
            self.stt.preparar()  # Whisper carga mientras hablas
            bucle.call_soon_threadsafe(self.bus.emitir, "palmadas")
            bucle.call_soon_threadsafe(lambda: self.bus.emitir("fase", valor="escuchando"))

        def al_oir_palabra():  # «AXIOM»: sin pitido, para seguir hablando de corrido («AXIOM, pon música»)
            self.stt.preparar()
            oido = self.mic.ultimo_disparo if self.mic is not None else None
            if oido is not None and voz.get("palabra", {}).get("guardar_disparos", True):
                # Los 2 s que la dispararon: `palabra_activacion.py rescatar` separa tus «AXIOM» de las falsas alarmas
                # (el 29/10, ~5 en media hora con un video de comedia sonando) y `entrenar` aprende de ambos.
                from axiom.voz.stt import guardar_wav

                threading.Thread(target=guardar_wav, args=(oido.astype("float32") / 32768,
                                 self.raiz / "data" / "palabra" / "disparos", 300), daemon=True).start()
            bucle.call_soon_threadsafe(lambda: self.bus.emitir("palmadas", por="palabra"))
            bucle.call_soon_threadsafe(lambda: self.bus.emitir("fase", valor="escuchando"))

        def al_no_oir():
            # call_soon_threadsafe no acepta argumentos con nombre: así tumbó el hilo del micrófono (visto 20:27).
            bucle.call_soon_threadsafe(lambda: self.bus.emitir("estado", valor="no escuché nada"))
            bucle.call_soon_threadsafe(lambda: self.bus.emitir("fase", valor="reposo"))

        from axiom.voz import palabra

        self.mic = Microfono(
            on_palmadas=al_oir_palmadas,
            on_audio=lambda audio: asyncio.run_coroutine_threadsafe(self._audio(audio), bucle),
            on_nada=al_no_oir,
            palmadas=AjustesPalmadas(**voz.get("palmadas", {})),
            grabacion=AjustesGrabacion(**voz.get("grabacion", {})),
            dispositivo=voz.get("microfono"),
            silenciado=lambda: self.mic_pausado or (self.voz is not None and self.voz.hablando.is_set()),
            avisar=avisar,
            palabra=palabra.crear(voz.get("palabra", {}), self.raiz, avisar),
            on_palabra=al_oir_palabra,
        )
        self.confirmador.microfono = self.mic
        self.mic.iniciar()

    async def _audio(self, audio) -> None:
        huella = getattr(self, "huella", None)
        if huella is not None and huella.muestras is not None:  # «aprende mi voz»: esta frase es una muestra
            aviso = await asyncio.to_thread(huella.agregar_muestra, audio)
            self.bus.emitir("fase", valor="reposo")
            await self.cola.put((aviso, "aviso", None))  # lo dice en voz alta, sin cerebro (procesar: origen «aviso»)
            return
        if huella is not None and not await asyncio.to_thread(huella.es_del_dueno, audio):
            self.bitacora.escribir("AUDIO", f"{len(audio) / 16000:.1f} s · no es tu voz (huella de voz): ignorada")
            self.bus.emitir("estado", valor="esa voz no es la tuya: la ignoré")
            self.bus.emitir("fase", valor="reposo")
            return
        self.bus.emitir("fase", valor="transcribiendo")
        try:
            inicio = time.monotonic()
            if self.stt.motor == "gemma-audio":
                await asyncio.to_thread(self._gpu_para_gemma)  # el modelo local no cabe junto a Gemma en 16 GB
            texto = await asyncio.to_thread(self.stt.transcribir, audio)
            self._registrar_audio(audio, texto, time.monotonic() - inicio)  # el registro guarda lo que se oyó tal cual
            if self._dictando:  # dictado al cursor: tal cual lo dijiste, sin cerebro y sin corregir nombres
                self._dictando = False
                await self._escribir_dictado(texto)
                return
            texto = normalizar_nombre(texto)  # «aksi», «axy», «aksy»… -> «Axi» antes de todo lo demás
        except Exception as e:  # viene de run_coroutine_threadsafe: sin esto el error se perdía en silencio
            self.bitacora.excepcion("la transcripción falló", type(e), e, e.__traceback__)
            self.bus.emitir("error", texto=f"no pude transcribir: {e}")
            self.bus.emitir("fase", valor="reposo")
            return
        self.bus.emitir("transcripcion", texto=texto)
        if not texto:
            self.bus.emitir("fase", valor="reposo")
        elif es_cancelacion(texto) and self.cancelar():  # «basta» corta al tiro, no espera en la cola
            self.bus.emitir("fase", valor="reposo")
        elif RELEVO.responder_texto(texto):  # «listo»: terminaste lo que navegar te pidió (captcha, código)
            self.bus.emitir("fase", valor="reposo")
        elif not self.confirmador.responder(texto):
            await self.cola.put((texto, "local", None))

    async def transcribir_archivo(self, ruta) -> str:
        """Una nota de voz (Telegram) -> texto, con el mismo motor que el micrófono (Gemma, Gemini o Whisper)."""
        import subprocess

        import imageio_ffmpeg
        import numpy as np

        pcm = await asyncio.to_thread(lambda: subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-i", str(ruta), "-f", "s16le", "-ac", "1",
             "-ar", "16000", "pipe:1"], capture_output=True, check=True).stdout)
        audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
        stt = self._transcriptor()
        if stt.motor == "gemma-audio":
            await asyncio.to_thread(self._gpu_para_gemma)  # el modelo local no cabe junto a Gemma en 16 GB
        texto = await asyncio.to_thread(stt.transcribir, audio)
        self.bitacora.escribir("AUDIO", f"nota de voz de Telegram · {len(audio) / 16000:.1f} s · {stt.uso} · «{texto[:60]}»")
        return normalizar_nombre(texto)

    def dictar(self) -> None:
        """Dictado al cursor (atajo hud.atajo_dictar o «Axi, dicta»): lo próximo que digas se escribe en la ventana
        donde tienes el cursor (Word, VS Code, WhatsApp, el navegador), sin pasar por el cerebro."""
        if not self.mic:
            self.bus.emitir("error", texto="micrófono apagado: no puedo dictar")
            return
        self._dictando = True
        self.bus.emitir("estado", valor="Dictado: habla y lo escribo donde está el cursor")
        self.escuchar()

    async def _escribir_dictado(self, texto: str) -> None:
        from axiom.teclado import escribir

        texto = texto.strip()
        if texto:
            try:
                await asyncio.to_thread(escribir, texto + " ")
                self.bus.emitir("estado", valor=f"Dicté {len(texto.split())} palabras")
            except Exception as e:  # una ventana de administrador al frente bloquea la entrada sintética
                self.bus.emitir("error", texto=f"no pude escribir el dictado: {e}")
        else:
            self.bus.emitir("estado", valor="no escuché nada que dictar")
        self.bus.emitir("fase", valor="reposo")

    def _registrar_audio(self, audio, texto: str, segundos: float) -> None:
        """Cada grabación al registro (duración, volumen, cuánto tardó) y a logs/audio/ (últimas 30):
        con eso se afina la transcripción con tu voz real en vez de a ciegas."""
        import numpy as np

        from axiom.voz.stt import guardar_wav

        archivo = ""
        if self.cfg.get("voz", {}).get("guardar_audio", True):
            archivo = " · " + guardar_wav(audio, self.raiz / "logs" / "audio").name
        pico = float(np.max(np.abs(audio))) if len(audio) else 0.0
        rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
        # Para el panel: medir cada etapa de la voz antes de cambiar componentes (informe de mejoras, propuesta 6).
        self.bus.emitir("audio", ms=round(segundos * 1000), motor=self.stt.uso, segundos=round(len(audio) / 16000, 1))
        self.bitacora.escribir("AUDIO", f"{len(audio) / 16000:.1f} s · pico {pico:.3f} · rms {rms:.4f} · "
                                        f"{self.stt.uso} transcribió en {segundos * 1000:.0f} ms"
                                        f"{' · sin filtro de voz' if self.stt.sin_filtro else ''} · "
                                        f"{'«' + texto[:60] + '»' if texto else 'vacío'}{archivo}")
