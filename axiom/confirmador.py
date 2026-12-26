"""Confirmaciones del Centinela: se responden por teclado o por voz (sin
palmadas: el micrófono graba solo la respuesta). Lo que no sea un sí claro,
o el silencio durante 30 s, cuenta como NO."""
import asyncio
import re

_SI = re.compile(r"^\W*(s[ií]|s|dale|confirmo|hazlo|adelante|ok|okay|claro|de acuerdo|ya)\b", re.I)
_NO = re.compile(r"\bno\b", re.I)
ESPERA = 30


def es_afirmativo(texto: str) -> bool:
    return bool(_SI.search(texto)) and not _NO.search(texto)


class Confirmador:
    def __init__(self, bus, voz=None):
        self._bus = bus
        self._voz = voz
        self.microfono = None  # lo asigna la app cuando hay micrófono
        self._futuro: asyncio.Future | None = None
        self._turno = asyncio.Lock()  # una pregunta a la vez

    @property
    def esperando(self) -> bool:
        return self._futuro is not None and not self._futuro.done()

    async def pedir(self, detalle: str, resumen: str) -> bool:
        async with self._turno:
            self._futuro = asyncio.get_running_loop().create_future()
            try:  # todo adentro: si algo falla, el finally igual cierra la confirmación y esconde la tarjeta
                self._bus.emitir("confirmar", texto=detalle, resumen=resumen)
                self._bus.emitir("fase", valor="confirmando")
                if self._voz:
                    try:
                        await asyncio.to_thread(self._voz.decir, f"Quiero usar {resumen.replace('_', ' ')}. ¿Confirmas?")
                    except Exception:
                        pass  # sin parlantes se confirma igual con los botones (antes la falla dejaba todo colgado: visto)
                if self.microfono:
                    self.microfono.grabar_ahora()
                return await asyncio.wait_for(self._futuro, ESPERA)
            except asyncio.TimeoutError:
                self._bus.emitir("estado", valor="confirmación vencida: no se ejecuta")
                return False
            finally:
                self._futuro = None
                self._bus.emitir("confirmado")
                self._bus.emitir("fase", valor="pensando")

    def responder(self, texto: str) -> bool:
        """True si el texto se usó como respuesta a una confirmación pendiente."""
        if not self.esperando:
            return False
        self._futuro.set_result(es_afirmativo(texto))
        return True
