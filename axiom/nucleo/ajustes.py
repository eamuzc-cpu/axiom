"""Ventana Configuración -> el núcleo relee config y .env sin reiniciar. Solo rearma lo que cambió."""
import asyncio
import os

from dotenv import dotenv_values, load_dotenv

from axiom import config


class AjustesMixin:
    async def aplicar_ajustes(self) -> None:
        """Ventana Configuración -> relee config y .env sin reiniciar. Solo rearma lo que cambió
        (rearmar el cerebro local recarga el modelo: ~20 s). Plugins y bóveda: al reiniciar AXIOM."""
        antes = self.cfg
        load_dotenv(self.raiz / ".env", override=True)
        self.cfg = config.cargar(self.raiz)
        env = dotenv_values(self.raiz / ".env")
        for clave, valor in (self.cfg.get("ajustes_plugins") or {}).items():
            if not env.get(clave):  # .env manda
                os.environ[clave] = str(valor)
        if self.cfg.get("permisos", "consulta") != self.centinela.modo:
            self.centinela.modo = self.cfg.get("permisos", "consulta")
            self.bus.emitir("permisos", modo=self.centinela.modo)
        for nombre in list(self._cerebros):
            if self.cfg["cerebros"].get(nombre) != antes["cerebros"].get(nombre):
                await self._descartar(nombre)
                if nombre == self.activo:
                    self._precalentar(nombre)
        cambio = lambda ruta: config.obtener(self.cfg, ruta) != config.obtener(antes, ruta)  # noqa: E731
        if cambio("habla") and self.con_voz:
            habla = self.cfg.get("habla", {})
            if self.voz:
                self.voz.cerrar()  # también su proceso de la GPU: la voz nueva arranca el suyo
            from axiom.voz.habla import Voz

            self.voz = Voz.desde_config(habla, self.raiz / "data" / "voz_cache") if habla.get("activa", True) else None
            self.confirmador._voz = self.voz
        if cambio("personalidad") or cambio("habla"):
            self._voz_del_modo()  # ritmo de voz del modo (y si cambiaste de modo en Configuración)
        # Motor, modelo de Gemini y modelo de corrección se cambian en vivo; el resto (incl. el modelo de Gemma que escucha)
        # recrea el micrófono y el transcriptor.
        from axiom import vram

        vram.configurar(self.cfg)  # la regla de la VRAM: el plazo nuevo vale desde el próximo uso de cada modelo
        for cerebro in self._cerebros.values():
            if getattr(cerebro, "_apagar_tras_s", None) is not None:  # el llama-server propio (cerebro local)
                cerebro._apagar_tras_s = vram.plazo()
        en_vivo = ("motor", "modelo_gemini", "modelo_correccion", "liberar_whisper_min")
        sin_vivo = lambda c: {k: v for k, v in (config.obtener(c, "voz.stt") or {}).items() if k not in en_vivo}  # noqa: E731
        stt_cambio = sin_vivo(self.cfg) != sin_vivo(antes)
        if self.stt:
            motor_antes = config.obtener(antes, "voz.stt.motor", "local")
            self.stt.motor = config.obtener(self.cfg, "voz.stt.motor", "local")
            self.stt.modelo_gemini = config.obtener(self.cfg, "voz.stt.modelo_gemini", "gemini-3.1-flash-lite")
            self.stt.modelo_correccion = config.obtener(self.cfg, "voz.stt.modelo_correccion", "gemma-4-12b")
            if self.stt.motor == "gemma-audio" and motor_antes != "gemma-audio":
                self._gpu_para_gemma()
                self.stt.precargar_gemma()
            elif self.stt.motor != "gemma-audio" and motor_antes == "gemma-audio":
                self.stt.soltar_gemma()
        if self.con_voz and (cambio("voz.microfono") or cambio("voz.palmadas") or cambio("voz.grabacion") or stt_cambio):
            if self.mic:
                await asyncio.to_thread(self.mic.detener)
                self.mic = None
            if cambio("voz.microfono"):
                from axiom.voz.microfono import reiniciar_portaudio

                if self.voz:
                    self.voz.callar()  # suelta PortAudio antes de reiniciarlo
                await asyncio.to_thread(reiniciar_portaudio)  # para ver lo conectado después (ej. audífonos Bluetooth)
            if stt_cambio and self.stt:
                await asyncio.to_thread(self.stt.cerrar)
                self.stt.soltar_whisper()  # si no, su VRAM seguía ocupada junto al transcriptor nuevo
                self.stt = None
            self._iniciar_microfono()
        self.bus.emitir("estado", valor="configuración aplicada")
