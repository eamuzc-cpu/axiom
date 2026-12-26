"""Enlaces inventados: los modelos (los chicos sobre todo) «completan» una respuesta con direcciones creíbles que no
existen (un documento de Google con un id al azar, un post con un número inventado). Un enlace profundo con un id
que nadie vio en este pedido (ni tú, ni una herramienta) se quita de la respuesta y se marca.

Portado de ultron-assistant (electron/brain/grounding.ts, MIT). Las direcciones simples (python.org/downloads)
no se tocan: solo las que llevan un id con pinta de azar."""
import re

_URL = re.compile(r"https?://[^\s<>\"'`)\]]+")
_SUELTA = re.compile(r"(?<![@\w./-])(?:[a-z0-9-]+\.)+[a-z]{2,}(?:/[^\s<>\"'`)\]]*)?", re.I)
_TRAMO = re.compile(r"[A-Za-z0-9_-]{16,}")
QUITADO = "[enlace quitado: no lo vi en ninguna fuente]"


def clave(url: str) -> str:
    url = re.sub(r"[.,;:!?*]+$", "", url)
    url = re.sub(r"#.*$", "", url).rstrip("/")
    return re.sub(r"^https?://(www\.)?", "", url, flags=re.I).lower()


def _parece_id(tramo: str) -> bool:
    """Un id salta entre dígitos, mayúsculas y minúsculas todo el rato («1BxiMVs0XRAqNtWg»); el nombre de una
    página casi nunca («World_War_II_casualties_1939»)."""
    s = re.sub(r"[_-]", "", tramo)
    if len(s) < 16:
        return False
    tipo = [0 if c.isdigit() else 1 if c.isupper() else 2 for c in s]
    return sum(a != b for a, b in zip(tipo, tipo[1:])) / len(s) >= 0.3


def claves_en(texto: str) -> set[str]:
    """Las direcciones de un texto (con o sin https://), normalizadas."""
    return {clave(u) for u in _URL.findall(texto or "")} | {clave(u) for u in _SUELTA.findall(texto or "")}


def inventado(url: str, vistos: set[str]) -> bool:
    sin_esquema = re.sub(r"^https?://[^/]+", "", url)
    return any(_parece_id(t) for t in _TRAMO.findall(sin_esquema)) and clave(url) not in vistos


def sin_inventados(respuesta: str, vistos: set[str], pedido: str = "") -> str:
    """La respuesta sin los enlaces profundos que nadie vio. vistos: lo que devolvieron las herramientas."""
    conocidos = set(vistos) | claves_en(pedido)
    return _URL.sub(lambda m: QUITADO if inventado(m.group(0), conocidos) else m.group(0), respuesta or "")
