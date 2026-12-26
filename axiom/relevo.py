"""Tomar el control (el «Take Control» de Meta Muse y ChatGPT Dots): cuando «navegar» choca con un captcha, un código
por SMS, una verificación en dos pasos o un inicio de sesión sin clave guardada, el agente no inventa ni se rinde: se
detiene y te pasa el navegador. AXIOM te avisa (voz, chat y Telegram con captura y botones) y espera a que digas
«listo» (por voz, en el chat, en Telegram o con el botón); después el agente revisa la página y sigue solo.

La respuesta llega mientras el pedido de «navegar» sigue en curso (la cola de pedidos está ocupada): por eso cada
entrada (voz, chat, Telegram) le pregunta primero a RELEVO.responder_texto, igual que con las confirmaciones."""
import asyncio
import re

ESPERA_S = 600  # 10 min para resolver el captcha o traer el código del teléfono
LISTO = re.compile(r"^\W*(?:(?:axi|axiom)\W+)?(?:listo|lista|ya|ya\s+est[aá]|hecho|termin[eé]|sigue|contin[uú]a|dale|"
                   r"ok(?:ey)?)\W*$", re.I)
NO_PUEDO = re.compile(r"^\W*(?:no|no\s+puedo|cancela(?:lo)?|olv[ií]dalo|d[eé]jalo)\W*$", re.I)


class Relevo:
    def __init__(self):
        self._futuro: asyncio.Future | None = None
        self._bucle: asyncio.AbstractEventLoop | None = None
        self.que_hacer = ""
        self.avisar = None  # async (que_hacer) -> None: la app lo conecta a la voz, el chat y Telegram

    @property
    def pendiente(self) -> bool:
        return self._futuro is not None and not self._futuro.done()

    async def pedir(self, que_hacer: str, espera: float = ESPERA_S) -> bool:
        """Espera a que el usuario termine. True = «listo»; False = «no puedo» o se venció el plazo."""
        self._bucle = asyncio.get_running_loop()
        self._futuro, self.que_hacer = self._bucle.create_future(), que_hacer
        try:
            if self.avisar is not None:
                await self.avisar(que_hacer)
            return await asyncio.wait_for(self._futuro, espera)
        except asyncio.TimeoutError:
            return False
        finally:
            self._futuro = None

    def responder(self, listo: bool) -> bool:
        """Desde cualquier hilo. True si había algo esperando."""
        futuro, bucle = self._futuro, self._bucle
        if futuro is None or futuro.done() or bucle is None:
            return False
        bucle.call_soon_threadsafe(lambda: futuro.done() or futuro.set_result(listo))
        return True

    def responder_texto(self, texto: str) -> bool:
        """«listo», «ya está», «sigue» / «no puedo»: si había un relevo esperando, lo contesta y se come el texto."""
        if not self.pendiente:
            return False
        if LISTO.match(texto or ""):
            return self.responder(True)
        if NO_PUEDO.match(texto or ""):
            return self.responder(False)
        return False


RELEVO = Relevo()
