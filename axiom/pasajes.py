"""Lo de una página larga que trata de la pregunta. Antes leer_pagina cortaba en los primeros 8000 caracteres y la
respuesta que estaba más abajo nunca llegaba al cerebro.

Idea de ultron-assistant (electron/brain/passages.ts, MIT), que a su vez sigue a GPT Researcher y Crawl4AI: la página
se parte en pasajes, se ordenan con BM25 contra la pregunta y se guardan los mejores, en el orden de la página, sin
pasar el presupuesto. BM25 en Python puro: sin dependencias."""
import math
import re
import unicodedata

_PALABRA = re.compile(r"\w{3,}")
_VACIAS = set("los las del que por para con una uno unos unas como más pero sus este esta esto ese esa eso son fue "
              "the and for that with this from are was were have has not you your".split())


def _plano(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


def _terminos(texto: str) -> list[str]:
    return [p for p in _PALABRA.findall(_plano(texto)) if p not in _VACIAS]


def partir(texto: str, objetivo: int = 700) -> list[str]:
    """Pasajes de ~objetivo caracteres, juntando párrafos; un párrafo enorme se corta por oraciones."""
    pasajes, actual = [], ""
    for parrafo in re.split(r"\n\s*\n|\n", texto):
        parrafo = parrafo.strip()
        if not parrafo:
            continue
        trozos = [parrafo] if len(parrafo) <= objetivo * 2 else re.split(r"(?<=[.!?])\s+", parrafo)
        for trozo in trozos:
            if actual and len(actual) + len(trozo) > objetivo:
                pasajes.append(actual)
                actual = ""
            actual = f"{actual}\n{trozo}" if actual else trozo
    if actual:
        pasajes.append(actual)
    return pasajes


def enfocar(texto: str, pregunta: str, maximo: int, inicio: int = 600) -> tuple[str, bool]:
    """(texto, enfocado). Si cabe entero o no hay pregunta, el texto tal cual (o cortado). Si no: el comienzo de la
    página (título y contexto) más los pasajes con mejor BM25, en orden, separados por «[…]»."""
    if len(texto) <= maximo:
        return texto, False
    consulta = set(_terminos(pregunta))
    pasajes = partir(texto)
    if not consulta or len(pasajes) < 2:
        return texto[:maximo], False
    docs = [_terminos(p) for p in pasajes]
    promedio = sum(map(len, docs)) / len(docs) or 1
    df = {t: sum(1 for d in docs if t in d) for t in consulta}
    k1, b = 1.5, 0.75

    def bm25(doc: list[str]) -> float:
        total = 0.0
        for t in consulta:
            f = doc.count(t)
            if f:
                idf = math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
                total += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * len(doc) / promedio))
        return total

    puntajes = [bm25(d) for d in docs]
    if not any(puntajes):
        return texto[:maximo], False
    elegidos, usado = {0}, len(pasajes[0][:inicio])  # el comienzo siempre: dice de qué es la página
    for i in sorted(range(len(pasajes)), key=lambda i: -puntajes[i]):
        if puntajes[i] <= 0 or i in elegidos:
            continue
        if usado + len(pasajes[i]) + 5 > maximo:
            continue
        elegidos.add(i)
        usado += len(pasajes[i]) + 5
    partes, anterior = [], -1
    for i in sorted(elegidos):
        if anterior >= 0 and i != anterior + 1:
            partes.append("[…]")
        partes.append(pasajes[i][:inicio] if i == 0 else pasajes[i])
        anterior = i
    return "\n".join(partes), True
