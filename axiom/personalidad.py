"""Personalidad de AXIOM: dos modos y una barra de humor.
  Axi   = relajado: cálido, distendido y bromista (recreación, navegar, charlar).
  AXIOM = enfocado: asertivo y al grano (trabajo, concentración).
Se cambia llamándolo por su nombre («Axi, …» / «AXIOM, …»), con «modo Axi» / «modo AXIOM» o en Configuración.
El humor (0-10) es de cada modo y se mueve por voz: «más humor», «menos bromas», «humor en 7».

Todo llega al cerebro como un bloque corto dentro de cada pedido (como la hora): sirve igual para los tres
cerebros y no borra el chat, cosa que sí pasaría al cambiar el prompt de sistema."""
import json
import random
import re
import time
import unicodedata
from pathlib import Path
from typing import Annotated

from axiom import disco
from axiom.config import leer_yaml
from axiom.herramientas import herramienta

MODOS = ("axi", "axiom")
NOMBRE = {"axi": "Axi", "axiom": "AXIOM"}
HUMOR_DEFECTO = {"axi": 7, "axiom": 2}
TONO = {
    "axi": "Modo Axi (relajado: recreación, navegación y charla). Cálido, cercano y distendido, como un amigo "
           "que te cae bien. Puedes usar chilenismos amables (bacán, al tiro, cachai) sin abusar.",
    "axiom": "Modo AXIOM (trabajo y concentración). Asertivo y enfocado: el resultado primero, frases cortas, "
             "sin relleno; si hay un siguiente paso obvio, propónlo en una frase.",
}
MAX_PALABRAS_COMANDO = 8  # «modo Axi» o «más humor» son cortos; un pedido largo que los nombra va al cerebro

_NUMEROS = {"cero": 0, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
            "ocho": 8, "nueve": 9, "diez": 10}
_A_AXI = re.compile(r"\bmodo\s+(?:axi|relajado|relax|recreo|distendido)\b", re.I)
_A_AXIOM = re.compile(r"\bmodo\s+(?:axiom|axi[oó]n|serio|concentraci[oó]n|enfocado|foco)\b", re.I)
_SIN_HUMOR = re.compile(r"\bsin\s+(?:bromas|humor|chistes)\b", re.I)
_MAS_HUMOR = re.compile(r"\b(?:m[aá]s|sube(?:\s+el)?)\s+(?:humor|bromas|chistes|bromista)\b|\bs[eé]\s+m[aá]s\s+bromista\b", re.I)
_MENOS_HUMOR = re.compile(r"\b(?:menos|baja(?:\s+el)?)\s+(?:humor|bromas|chistes|bromista)\b|\bs[eé]\s+m[aá]s\s+serio\b", re.I)
_NIVEL_HUMOR = re.compile(rf"\bhumor\s+(?:a|al|en)?\s*(\d{{1,2}}|{'|'.join(_NUMEROS)})\b", re.I)
# El nombre al principio («Axi, pon música», «oye AXIOM…»). «axi\b» no calza con «axiom».
_LLAMA_AXI = re.compile(r"^\W*(?:(?:hola|oye|ey|hey|eh|ok)\W+)?(?:axi|aksi|axy)(?!\w)", re.I)
_LLAMA_AXIOM = re.compile(r"^\W*(?:(?:hola|oye|ey|hey|eh|ok)\W+)?(?:axiom|axi[oó]n|aksiom)(?!\w)", re.I)


# «me gusta (mucho) que/cuando/cómo …»: se anota sin esperar al cerebro (Gemini dijo «¡Anotado!» sin llamar la
# herramienta, visto 2026-10-27). «no me gusta que…» no es un gusto.
_GUSTO = re.compile(r"(?<!no\s)\bme\s+(?:gusta|gust[oó]|encanta|encant[oó])(?:\s+(?:mucho|harto|bastante|caleta))?\s+"
                    r"(que|cuando|c[oó]mo)\s+(.+)", re.I)


def gusto_dicho(texto: str) -> str | None:
    """«me gusta mucho que me expliques con ejemplos» -> «que me expliques con ejemplos»."""
    m = _GUSTO.search(texto)
    if not m:
        return None
    resto = m.group(2).strip().rstrip(".!?¡¿ ")
    return f"{m.group(1).lower()} {resto}" if len(resto.split()) >= 2 else None


# Cómo transcribe la voz el nombre (visto en el registro: «eh aksi pone la musica»). «así» solo cuenta como «Axi»
# si es lo primero que dices y va seguido de coma («Así, pon música»): en medio de una frase es la palabra de siempre.
_VARIANTES_AXIOM = re.compile(r"\b(?:aksiom|acsiom|axion|axión|aksion|aksión|axium|aksium)\b", re.I)
_VARIANTES_AXI = re.compile(r"\b(?:aksi|aksí|aksy|axy|axí|axie|aksie|acsi|acsy|axxi|aqsi|akxi)\b", re.I)
_ASI_AL_INICIO = re.compile(r"^(\W*(?:(?:hola|oye|ey|eh|ok)\W+)?)as[ií],", re.I)
# Whisper el 29/10: «Hola Acción, oye…», «Oye, Action, ya generaste…» (AXIOM al llamarlo); «Gwen Image», «con Cuen»
# (Qwen); «con un sensor», «un censoret» (uncensored). Acción/Action solo cuenta al llamarlo: al principio.
_ACCION_AL_INICIO = re.compile(r"^(\W*(?:(?:hola|oye|ey|eh|ok)\W+)?)(?:acci[oó]n|action)\b", re.I)
_DE_IMAGENES = re.compile(r"\b(?:imagen(?:es)?|image|foto|fotos|flujo|edita\w*|genera\w*|comfy\w*|modelo)\b", re.I)
_VARIANTES_QWEN = re.compile(r"\b(?:gwen|cuen|güen|kwen|quen|kuen|qüen)\b", re.I)
_UNCENSORED = re.compile(r"\b(qwen|imagen|image)(\W+(?:con\s+)?)un\s*[sc]ensor\w*", re.I)


def normalizar_nombre(texto: str) -> str:
    """«eh aksi pon música» -> «eh Axi pon música»; «Axión, abre…» -> «AXIOM, abre…»; y en pedidos de imágenes,
    «Gwen» -> «Qwen» y «un sensor» -> «uncensored». Se aplica a lo que transcribe la voz, antes de todo: así el modo
    por nombre, las órdenes directas y el cerebro ven los nombres bien escritos."""
    texto = _VARIANTES_AXIOM.sub("AXIOM", texto)
    texto = _VARIANTES_AXI.sub("Axi", texto)
    texto = _ACCION_AL_INICIO.sub(r"\1AXIOM", texto)
    if _DE_IMAGENES.search(texto):
        texto = _UNCENSORED.sub(r"\1\2uncensored", _VARIANTES_QWEN.sub("Qwen", texto))
    return _ASI_AL_INICIO.sub(r"\1Axi,", texto)


def nivel_humor(humor: int) -> str:
    if humor <= 0:
        return "Sin bromas."
    if humor <= 3:
        return "Una broma muy ocasional, solo si encaja sola."
    if humor <= 6:
        return "Alguna broma ligera de vez en cuando."
    if humor <= 8:
        return "Bromea seguido, con juegos de palabras suaves."
    return "Muy bromista y juguetón, sin dejar de resolver."


def comando(texto: str) -> dict | None:
    """«modo Axi», «más humor», «humor en 8», «sin bromas»: se resuelven sin el cerebro.
    Devuelve {"modo": "axi"} y/o {"humor": ("+", 2) | ("-", 2) | ("=", 8)}, o None."""
    if len(texto.split()) > MAX_PALABRAS_COMANDO:
        return None
    pedido: dict = {}
    if _A_AXI.search(texto):
        pedido["modo"] = "axi"
    elif _A_AXIOM.search(texto):
        pedido["modo"] = "axiom"
    if m := _NIVEL_HUMOR.search(texto):
        valor = m.group(1).lower()
        pedido["humor"] = ("=", int(valor) if valor.isdigit() else _NUMEROS[valor])
    elif _SIN_HUMOR.search(texto):
        pedido["humor"] = ("=", 0)
    elif _MAS_HUMOR.search(texto):
        pedido["humor"] = ("+", 2)
    elif _MENOS_HUMOR.search(texto):
        pedido["humor"] = ("-", 2)
    return pedido or None


def modo_por_nombre(texto: str) -> str | None:
    """«Axi, …» -> axi; «AXIOM, …» -> axiom. Solo el nombre al principio, para no cambiar con «abre el proyecto axiom»."""
    if _LLAMA_AXIOM.search(texto):
        return "axiom"
    if _LLAMA_AXI.search(texto):
        return "axi"
    return None


def solo_nombre(texto: str) -> bool:
    """«Axi.» o «oye AXIOM»: lo llamaste y nada más."""
    resto = _LLAMA_AXIOM.sub("", texto, count=1) if _LLAMA_AXIOM.search(texto) else _LLAMA_AXI.sub("", texto, count=1)
    return not re.sub(r"[\W_]+", "", resto)


TONOS = ("alegre", "serio", "empatico", "exito", "neutro")
_ETIQUETA = re.compile(r"\s*\[\s*tono\s*:\s*([^\]\n]*?)\s*\]\s*", re.I)


def extraer_tono(texto: str) -> tuple[str, str]:
    """Quita la etiqueta [tono: …] que pide el bloque y dice qué tono marcó el cerebro. Va antes de mostrar,
    decir en voz alta o guardar la respuesta. Sin etiqueta, o con una que no se entiende: «neutro»."""
    texto = texto or ""
    marcas = _ETIQUETA.findall(texto)
    if not marcas:
        return texto, "neutro"
    limpio = _ETIQUETA.sub(" ", texto).strip()
    tono = "".join(c for c in unicodedata.normalize("NFKD", marcas[-1].lower()) if not unicodedata.combining(c))
    return limpio, tono if tono in TONOS else "neutro"


def bloque(modo: str, humor: int, ejemplos: list[str], gustos: list[str], pedir_tono: bool = False) -> str:
    """Lo que el cerebro recibe en cada pedido para sonar como el modo activo."""
    lineas = [f"[Personalidad: {TONO[modo]} Humor {humor}/10: {nivel_humor(humor)} El humor nunca reemplaza el "
              "resultado: nada de bromas con errores, datos sensibles ni acciones riesgosas."]
    if ejemplos:
        lineas.append("Así suenas (inspírate, no copies): " + " / ".join(f"«{e}»" for e in ejemplos))
    if gustos:  # un gusto dice CÓMO hacer algo; el 27/10 uno sobre música hizo abrir la app al pedir pararla
        lineas.append("Gustos del usuario que anotaste (dicen cómo hacer algo cuando el pedido lo pide; nunca son una "
                      "orden para hacer algo que no pidió ahora): "
                      + "; ".join(f"{i}. {g}" for i, g in enumerate(gustos, 1)))
    if pedir_tono:  # el orbe reacciona a esta etiqueta; AXIOM la quita antes de mostrar o decir la respuesta
        lineas.append("Termina tu respuesta con su tono, solo en la última línea: [tono: alegre] si bromeaste o "
                      "celebras, [tono: exito] si hiciste lo pedido, [tono: empatico] si el usuario está cansado o "
                      "frustrado, [tono: serio] o [tono: neutro] en el resto.")
    return "\n".join(lineas) + "]"


class _Datos(dict):
    def __missing__(self, clave):  # una marca sin dato queda tal cual en vez de romper la frase
        return "{" + clave + "}"


class Frases:
    """config/frases.yaml: frases propias por categoría y modo. Se relee sola si la editas."""

    def __init__(self, ruta: Path):
        self._ruta = ruta
        self._datos: dict = {}
        self._fecha = None
        self._ultima: dict[str, str] = {}

    def _actuales(self) -> dict:
        try:
            fecha = self._ruta.stat().st_mtime
        except OSError:
            return self._datos
        if fecha != self._fecha:
            try:
                self._datos, self._fecha = leer_yaml(self._ruta) or {}, fecha
            except Exception:
                pass  # un YAML mal escrito no deja a AXIOM mudo: sigue con las frases anteriores
        return self._datos

    def opciones(self, categoria: str, modo: str) -> list[str]:
        grupo = self._actuales().get(categoria) or {}
        return [str(f) for f in (grupo.get(modo) or grupo.get("axi") or []) if f]

    def elegir(self, categoria: str, modo: str, **datos) -> str:
        opciones = self.opciones(categoria, modo)
        if not opciones:
            return ""
        clave = f"{categoria}/{modo}"
        candidatas = [f for f in opciones if f != self._ultima.get(clave)] or opciones  # no repetir la última
        frase = random.choice(candidatas)
        self._ultima[clave] = frase
        return frase.format_map(_Datos(datos))

    def ejemplos(self, modo: str, cantidad: int = 3) -> list[str]:
        opciones = self.opciones("estilo", modo)
        return random.sample(opciones, min(cantidad, len(opciones)))


class Gustos:
    """Lo que al usuario le gustó que AXIOM hiciera (data/gustos.json). Va en cada pedido para repetirlo."""

    MAXIMO = 50

    def __init__(self, ruta: Path):
        self._ruta = ruta
        try:
            self._lista: list[dict] = json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else []
        except (OSError, ValueError):
            self._lista = []

    def _guardar(self) -> None:
        disco.escribir(self._ruta, json.dumps(self._lista, ensure_ascii=False, indent=1))

    def lista(self, cantidad: int = 15) -> list[str]:
        return [g["gusto"] for g in self._lista[-cantidad:]]

    @herramienta(riesgo="seguro")
    def anotar_gusto(self, gusto: Annotated[str, "Qué le gusta al usuario que hagas, en una frase corta y concreta"]) -> str:
        """Anota algo que al usuario le gustó que hicieras o cómo lo hiciste, para repetirlo desde ahora.
        Úsala cada vez que diga que algo le gusta («me gusta cuando…», «eso me encantó», «sigue así»)."""
        gusto = gusto.strip().rstrip(".")
        if not gusto:
            return "No anoté nada: el gusto venía vacío."
        if any(g["gusto"].lower() == gusto.lower() for g in self._lista):
            return f"Ya lo tenía anotado: {gusto}."
        self._lista = [*self._lista, {"fecha": time.strftime("%Y-%m-%d"), "gusto": gusto}][-self.MAXIMO:]
        self._guardar()
        return f"Anotado: {gusto}."

    @herramienta(riesgo="seguro")
    def olvidar_gusto(self, numero: Annotated[int, "Número del gusto en la lista de gustos anotados (empieza en 1)"]) -> str:
        """Borra un gusto anotado, cuando el usuario dice que ya no le gusta o que lo olvides."""
        visibles = self._lista[-15:]
        if not 1 <= numero <= len(visibles):
            return f"No hay un gusto número {numero}."
        gusto = visibles[numero - 1]
        self._lista.remove(gusto)
        self._guardar()
        return f"Olvidado: {gusto['gusto']}."
