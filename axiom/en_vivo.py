"""Respuesta que llega por partes (streaming): qué se muestra en el chat y qué se dice en voz alta mientras el cerebro
todavía escribe. Sin Qt ni audio: se prueba solo.

Lo que nunca se ve ni se dice: el razonamiento <think>…</think> de algunos modelos locales y la etiqueta [tono: …] que
el cerebro pone al final (la quita personalidad.extraer_tono). Tampoco a medio llegar: «[to» se retiene hasta saber."""
import re

_TONO = re.compile(r"\[\s*tono\s*:[^\]]*\]", re.I)
_PENSAR = re.compile(r"<think>.*?</think>", re.S)
_CODIGO = re.compile(r"```.*?```", re.S)
_FIN_DE_FRASE = re.compile(r"[.!?;:](?=\s)\s*|\n+")


def visible(texto: str) -> str:
    """Lo que se puede mostrar de lo que llegó hasta ahora."""
    texto = _PENSAR.sub("", texto).split("<think>")[0]  # un <think> sin cerrar: nada desde ahí
    texto = _TONO.sub("", texto)
    corte = texto.rfind("[")
    if corte >= 0 and "]" not in texto[corte:]:
        resto = re.sub(r"\s", "", texto[corte:].lower())
        if "[tono:".startswith(resto) or resto.startswith("[tono:"):
            texto = texto[:corte]
    return texto


class Cortador:
    """Trozos que llegan -> trozos de frases completas listos para decir. Un bloque de código se dice «código en
    pantalla» (y se espera a que cierre)."""

    def __init__(self):
        self._texto = ""
        self._dicho = 0  # caracteres de lo decible ya entregados

    def agregar(self, trozo: str) -> str:
        self._texto += trozo
        return self._sacar(final=False)

    def terminar(self) -> str:
        return self._sacar(final=True)

    def _sacar(self, final: bool) -> str:
        decible = _CODIGO.sub(" (código en pantalla). ", visible(self._texto))
        if decible.count("```") % 2:  # un bloque a medio llegar
            decible = decible[:decible.rfind("```")]
        nuevo = decible[self._dicho:]
        corte = len(nuevo) if final else max((m.end() for m in _FIN_DE_FRASE.finditer(nuevo)), default=0)
        self._dicho += corte
        return nuevo[:corte].strip()
