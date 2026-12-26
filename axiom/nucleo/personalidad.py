"""Personalidad en el núcleo: modo (Axi / AXIOM) y humor salen de la config, se cambian por voz y se guardan
en config/ajustes.yaml; cada pedido lleva el bloque de personalidad; la voz cambia de ritmo con el modo.
También redacta los avisos de bienestar (saludo de la mañana y pausa)."""
import asyncio
import threading
from datetime import datetime

from num2words import num2words

from axiom import config
from axiom.nucleo.conversacion import _DIAS, _MESES
from axiom.personalidad import HUMOR_DEFECTO, MODOS, NOMBRE, bloque, comando


def tiempo_dicho(minutos: int) -> str:
    """125 -> «dos horas»; 100 -> «una hora y media»; 45 -> «cuarenta y cinco minutos»."""
    horas, resto = divmod(int(minutos), 60)
    if horas == 0:
        return f"{num2words(resto, lang='es')} minutos"
    if resto >= 45:
        horas, resto = horas + 1, 0
    base = "una hora" if horas == 1 else f"{num2words(horas, lang='es')} horas"
    return base + (" y media" if 15 <= resto < 45 else "")


def _campana() -> None:
    import winsound

    for frecuencia in (660, 880, 990):  # tres notas suben: «oye, mira»
        winsound.Beep(frecuencia, 140)


class PersonalidadMixin:
    def _modo(self) -> str:
        modo = config.obtener(self.cfg, "personalidad.modo", "axi")
        return modo if modo in MODOS else "axi"

    def _humor(self, modo: str | None = None) -> int:
        modo = modo or self._modo()
        try:
            return max(0, min(10, int(config.obtener(self.cfg, f"personalidad.humor_{modo}", HUMOR_DEFECTO[modo]))))
        except (TypeError, ValueError):
            return HUMOR_DEFECTO[modo]

    def _guardar_personalidad(self, **valores) -> None:
        self.cfg.setdefault("personalidad", {}).update(valores)
        try:
            config.guardar_ajustes(self.raiz, {f"personalidad.{k}": v for k, v in valores.items()})
        except OSError as e:  # sin guardar igual cambia en esta sesión
            self.bus.emitir("error", texto=f"no pude guardar la personalidad: {e}")

    def _anunciar_personalidad(self) -> None:
        modo = self._modo()
        self.bus.emitir("personalidad", modo=modo, humor=self._humor(modo))
        self.bus.emitir("estado", valor=f"modo {NOMBRE[modo]} · humor {self._humor(modo)}/10")

    def _cambiar_modo(self, modo: str) -> bool:
        """True si cambió. La voz toma el ritmo del modo nuevo al tiro."""
        if modo == self._modo():
            return False
        self._guardar_personalidad(modo=modo)
        self._voz_del_modo()
        self._anunciar_personalidad()
        self.bus.emitir("tono", valor=modo)  # el orbe: giro y rebote (Axi) o se asienta (AXIOM)
        return True

    def _voz_del_modo(self) -> None:
        if self.voz is None:
            return
        extra = config.obtener(self.cfg, f"personalidad.voz_{self._modo()}") or {}
        self.voz.ajustar_modo(int(extra.get("velocidad_pct", 0)), int(extra.get("tono_hz", 0)))

    def _comando_personalidad(self, texto: str) -> str | None:
        """«modo Axi», «más humor», «humor en 8»: se resuelven aquí, sin gastar una llamada al cerebro."""
        pedido = comando(texto)
        if not pedido:
            return None
        partes = []
        if "modo" in pedido:
            cambio = self._cambiar_modo(pedido["modo"])
            partes.append(self.frases.elegir("cambio_modo" if cambio else "ya_en_modo", self._modo()))
        if "humor" in pedido:
            modo, (op, n) = self._modo(), pedido["humor"]
            actual = self._humor(modo)
            nuevo = max(0, min(10, actual + n if op == "+" else actual - n if op == "-" else n))
            if nuevo != actual:
                self._guardar_personalidad(**{f"humor_{modo}": nuevo})
                self.bus.emitir("tono", valor="humor_sube" if nuevo > actual else "humor_baja")
            if nuevo == 0:
                categoria = "humor_cero"
            elif nuevo == actual == 10:
                categoria = "humor_tope"
            elif nuevo != actual:
                categoria = "humor_sube" if nuevo > actual else "humor_baja"
            else:
                categoria = "humor_igual"
            partes.append(self.frases.elegir(categoria, modo, humor=nuevo))
            self._anunciar_personalidad()
        return " ".join(p for p in partes if p) or f"Modo {NOMBRE[self._modo()]}, humor {self._humor()} de 10."

    def _contexto_personalidad(self) -> str:
        modo = self._modo()
        # La etiqueta de tono solo se pide si el orbe la va a usar: son ~15 tokens por respuesta.
        pedir_tono = bool(config.obtener(self.cfg, "hud.reacciones", True)) and config.obtener(
            self.cfg, "hud.intensidad_reacciones", 6) != 0
        return bloque(modo, self._humor(modo), self.frases.ejemplos(modo), self.gustos.lista(), pedir_tono)

    # ---------- bienestar ----------

    def _texto_aviso(self, tipo: str, minutos: int = 0) -> str:
        modo = self._modo()
        if tipo == "saludo":
            ahora = datetime.now()
            hoy = f"Hoy es {_DIAS[ahora.weekday()]} {ahora.day} de {_MESES[ahora.month - 1]}."
            partes = (self.frases.elegir("saludo_manana", modo) or "Buenos días.", hoy, self.frases.elegir("animo_manana", modo))
            return " ".join(p for p in partes if p)
        tiempo = tiempo_dicho(minutos)
        return self.frases.elegir("pausa", modo, tiempo=tiempo) or f"Llevas {tiempo} frente al PC: toma un break."

    def _aviso_pomodoro(self, evento: str, estado: dict) -> None:
        """Hilo del pomodoro -> campanita + frase propia + gesto del orbe (respira en el descanso, se asienta al volver
        al foco, celebra al terminar)."""
        modo, minutos = self._modo(), round(estado.get("total", 0) / 60)
        datos = {"minutos": minutos, "ciclo": estado.get("ciclo", 0), "ciclos": estado.get("ciclos", 0)}
        categoria, tono, defecto = {
            "fin_foco": ("pomodoro_fin_foco", "respirar", f"Terminó el foco. Toma {minutos} minutos de descanso."),
            "fin_descanso": ("pomodoro_fin_descanso", "axiom", f"Se acabó el descanso: {minutos} minutos de foco."),
        }.get(evento, ("pomodoro_fin", "alegre", "Pomodoro completo. Bien hecho."))
        texto = self.frases.elegir(categoria, modo, **datos) or defecto
        threading.Thread(target=_campana, daemon=True, name="campana").start()
        if self.bucle and self.cola:
            asyncio.run_coroutine_threadsafe(self.cola.put((texto, f"aviso:{tono}", None)), self.bucle)

    def _aviso_bienestar(self, tipo: str, minutos: int = 0) -> None:
        """Hilo de bienestar -> cola de AXIOM, como un pedido más pero que no pasa por un cerebro."""
        from axiom import rendimiento

        if not (self.bucle and self.cola) or rendimiento.modo_juego:  # jugando no se interrumpe con un break
            return
        if tipo == "pausa":
            threading.Thread(target=_campana, daemon=True, name="campana").start()
        # El tono va en el origen para que el orbe reaccione cuando AXIOM lo dice, no antes (puede haber cola).
        origen = f"aviso:{'saludo' if tipo == 'saludo' else 'respirar'}"
        asyncio.run_coroutine_threadsafe(self.cola.put((self._texto_aviso(tipo, minutos), origen, None)), self.bucle)
