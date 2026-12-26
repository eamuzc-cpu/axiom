"""Ver y operar apps que no tienen API (Fase 4).

Idea de Agent-S y UI-TARS: el cerebro decide QUÉ hacer; un modelo de visión
ubica DÓNDE está en la captura. Las acciones son un set cerrado (clic,
escribir, teclas, desplazar), nunca código libre, y clic/escribir/teclas
siempre piden confirmación.

Visión por API compatible con OpenAI con imágenes:
  por defecto Gemini (AXIOM_VISION_URL/MODELO en config: ajustes_plugins);
  local: un modelo de visión en llama.cpp (ej. UI-TARS-1.5-7B + mmproj),
  apuntando AXIOM_VISION_URL a http://127.0.0.1:8090/v1.
Con Gemini la captura sale del PC: por eso ver la pantalla queda en "vigilar".
Con varios monitores se mira el del cursor (o el de la ventana donde se hace clic). clic_en busca primero por nombre con
UI Automation (axiom/uia.py), gratis y sin captura; la visión queda de respaldo."""
import ctypes
import json
import os
import re
import time
from typing import Annotated

from axiom import teclado, toma, uia, ventanas_win32
from axiom.herramientas import herramienta
from axiom.vision import preguntar

try:  # coordenadas físicas, igual que la captura (Qt ya lo hace en modo HUD; ahí esto falla sin daño)
    ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
except (AttributeError, OSError):
    pass


# Teclado y ratón sintéticos: viven en axiom/teclado.py (los usa también el dictado). Nombres de antes para las pruebas.
_INPUT, _enviar, _tecla, _raton, _MOUSE, _RUEDA = teclado.INPUT, teclado.enviar, teclado.tecla, teclado.raton, teclado.MOUSE, teclado.RUEDA
codigos_teclas = teclado.codigos_teclas


# ---------- captura y visión ----------

def _ventana_del_usuario() -> int:
    """La ventana de adelante que no es de AXIOM (si escribiste en el chat, el foco está en AXIOM)."""
    import win32gui
    import win32process

    for h, _t in [(win32gui.GetForegroundWindow(), ""), *ventanas_win32.ventanas()]:
        if h and win32process.GetWindowThreadProcessId(h)[1] != os.getpid():
            return h
    return win32gui.GetForegroundWindow()


def _monitor(h: int | None = None) -> tuple[int, int, int, int]:
    """El monitor de esa ventana, o el del cursor: (izq, arriba, der, abajo) en píxeles del escritorio virtual."""
    import win32api
    import win32con

    monitor = (win32api.MonitorFromWindow(h, win32con.MONITOR_DEFAULTTONEAREST) if h
               else win32api.MonitorFromPoint(win32api.GetCursorPos(), win32con.MONITOR_DEFAULTTONEAREST))
    return tuple(win32api.GetMonitorInfo(monitor)["Monitor"])


def _captura(h: int | None = None):
    """(imagen, (izq, arriba)) del monitor donde está la ventana o el cursor: con dos monitores, el que miras."""
    from PIL import ImageGrab

    caja = _monitor(h)
    return ImageGrab.grab(bbox=caja, all_screens=True), caja[:2]


_vision = preguntar  # el modelo de visión vive en axiom/vision.py (lo usan también los archivos que le pasas)


ZOOM = (420, 300)  # el recorte de la segunda mirada (idea de opensky, app/zoom.js: mirar de cerca antes del clic)


def _ubicar_una_vez(imagen, elemento: str) -> tuple[int, int] | None:
    respuesta = _vision(imagen, (
        f'Find this element in the screenshot: "{elemento}". Reply ONLY with JSON '
        '{"x": <0-1000>, "y": <0-1000>} giving the CENTER of the element, normalized so 0 is the '
        'left/top edge and 1000 the right/bottom edge of the image. If it is not visible, reply {"x": null, "y": null}.'))
    m = re.search(r"\{.*\}", respuesta, re.S)
    try:
        datos = json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return None
    if not isinstance(datos.get("x"), (int, float)) or not isinstance(datos.get("y"), (int, float)):
        return None
    ancho, alto = imagen.size
    return round(datos["x"] / 1000 * ancho), round(datos["y"] / 1000 * alto)


def ubicar(imagen, elemento: str) -> tuple[int, int] | None:
    """Centro del elemento en píxeles de la imagen, o None si el modelo no lo ve. Dos miradas: toda la pantalla y,
    después, un recorte alrededor de lo hallado (en 1920 px un botón chico son pocos puntos de la grilla 0-1000).
    AXIOM_VISION_ZOOM=0 deja solo la primera."""
    punto = _ubicar_una_vez(imagen, elemento)
    if punto is None or os.environ.get("AXIOM_VISION_ZOOM", "1") == "0":
        return punto
    ancho, alto = ZOOM
    izq = min(max(0, punto[0] - ancho // 2), max(0, imagen.size[0] - ancho))
    arriba = min(max(0, punto[1] - alto // 2), max(0, imagen.size[1] - alto))
    recorte = imagen.crop((izq, arriba, izq + ancho, arriba + alto))
    try:
        cerca = _ubicar_una_vez(recorte, elemento)
    except Exception:  # noqa: BLE001 - la segunda mirada es una mejora: si falla, queda la primera
        return punto
    return punto if cerca is None else (izq + cerca[0], arriba + cerca[1])


# ---------- herramientas ----------

@herramienta(riesgo="vigilar")
def ver_pantalla(pregunta: Annotated[str, "Qué quieres saber de lo que se ve"] = "Describe qué hay en la pantalla.") -> str:
    """Mira la pantalla (el monitor donde está el cursor) y responde una pregunta sobre lo que se ve (ventanas, errores,
    textos)."""
    return _vision(_captura()[0], f"Responde en español, breve y concreto. {pregunta}")


# ---------- guardas (de opensky, app/controls/guard.js e input-guard.js, MIT) ----------

PARCHE = (240, 108)  # el recorte alrededor del clic que se compara antes y después
SIN_CAMBIO = ("Sin cambio visible cerca del clic. Revisa con ver_pantalla antes de seguir: no repitas el clic ni "
              "supongas que funcionó.")


def _parche(punto: tuple[int, int]):
    from PIL import ImageGrab

    ancho, alto = PARCHE
    x, y = punto
    return ImageGrab.grab(bbox=(x - ancho // 2, y - alto // 2, x + ancho // 2, y + alto // 2), all_screens=True)


def cambio(antes, despues) -> bool:
    """¿Cambió algo en el recorte? Una diferencia mínima (el cursor que parpadea) no cuenta."""
    from PIL import ImageChops

    if antes is None or despues is None or antes.size != despues.size:
        return True
    caja = ImageChops.difference(antes.convert("L"), despues.convert("L")).point(lambda v: 255 if v > 24 else 0).getbbox()
    return caja is not None and (caja[2] - caja[0]) * (caja[3] - caja[1]) > 40


def _adelante() -> int:
    import win32gui

    return win32gui.GetForegroundWindow()


def _es_de_axiom(h: int) -> bool:
    import win32process

    return bool(h) and win32process.GetWindowThreadProcessId(h)[1] == os.getpid()


def _al_frente_si_es_axiom() -> str:
    """Escribir o apretar teclas con el chat de AXIOM adelante iría al chat: primero vuelve a tu ventana. Devuelve un
    error si no se pudo, vacío si se puede seguir."""
    if not _es_de_axiom(_adelante()):
        return ""
    destino = _ventana_del_usuario()
    if destino and not _es_de_axiom(destino) and ventanas_win32.al_frente(destino):
        time.sleep(0.15)
        if not _es_de_axiom(_adelante()):
            return ""
    return "La ventana activa es la de AXIOM: haz clic primero en la ventana donde va (usa clic_en) y vuelve a intentar."


@herramienta(riesgo="preguntar")
def clic_en(elemento: Annotated[str, "Descripción visual del elemento, ej. 'botón Guardar de la ventana de Paint'"],
            boton: Annotated[str, "izquierdo, derecho o medio"] = "izquierdo", doble: bool = False) -> str:
    """Hace clic sobre un elemento visible en la pantalla, ubicándolo por su descripción. Primero lo busca por nombre en
    la ventana de adelante (UI Automation: al instante, sin captura y, si el control lo permite, sin mover tu ratón);
    si no, con el modelo de visión. Nunca lo repite solo: si no ves el cambio, revisa con ver_pantalla."""
    if boton not in _MOUSE:
        return "boton debe ser izquierdo, derecho o medio."
    if toma.tomado():
        return toma.AVISO
    ventana = _ventana_del_usuario()
    como = "por nombre"
    try:
        hallado = uia.apretar(ventana, elemento) if boton == "izquierdo" and not doble else uia.buscar_elemento(ventana, elemento)
    except Exception:  # una app que no expone UI Automation: queda la visión
        hallado = None
    if hallado and len(hallado) == 4 and hallado[3]:
        return f"Apreté '{hallado[2]}' sin mover el ratón (UI Automation). Mira la pantalla si necesitas confirmar el efecto."
    if hallado:
        punto = hallado[:2]
    else:
        imagen, (izq, arriba) = _captura(ventana)
        punto = ubicar(imagen, elemento)
        if punto is None:
            return f"No veo '{elemento}' en la pantalla. Usa ver_pantalla para revisar qué hay."
        punto, como = (punto[0] + izq, punto[1] + arriba), "por visión"
        if _ventana_del_usuario() != ventana:  # la visión tarda: si cambiaste de ventana, ese punto ya no es el botón
            return "La ventana de adelante cambió mientras buscaba el elemento: no hice el clic. Vuelve a pedirlo."
    try:
        antes = _parche(punto)
    except Exception:  # noqa: BLE001 - sin captura no se compara, pero el clic sigue
        antes = None
    ctypes.windll.user32.SetCursorPos(*punto)
    time.sleep(0.05)
    abajo, arriba = _MOUSE[boton]
    for _ in range(2 if doble else 1):
        _enviar(_raton(abajo), _raton(arriba))
        time.sleep(0.08)
    toma.marcar(punto)
    hecho = f"Clic {'doble ' if doble else ''}{boton} en '{elemento}' ({punto[0]}, {punto[1]}, ubicado {como})."
    if antes is not None:
        time.sleep(0.45)  # que la app alcance a repintar
        try:
            if not cambio(antes, _parche(punto)):
                hecho += " " + SIN_CAMBIO
        except Exception:  # noqa: BLE001
            pass
    return hecho


@herramienta(riesgo="preguntar")
def escribir_texto(texto: Annotated[str, "Texto a escribir donde está el cursor"]) -> str:
    """Escribe texto en la ventana activa, como si lo tecleara el usuario (acentos y ñ incluidos)."""
    if toma.tomado():
        return toma.AVISO
    if error := _al_frente_si_es_axiom():
        return error
    teclado.escribir(texto)
    return f"Escribí {len(texto)} caracteres."


@herramienta(riesgo="preguntar")
def presionar_teclas(combinacion: Annotated[str, "Ej. ctrl+s, alt+tab, enter, win+d, f5"]) -> str:
    """Presiona una tecla o un atajo de teclado en la ventana activa."""
    if toma.tomado():
        return toma.AVISO
    if error := _al_frente_si_es_axiom():
        return error
    teclado.presionar(combinacion)
    return f"Presioné {combinacion}."


@herramienta(riesgo="vigilar")
def desplazar(direccion: Annotated[str, "arriba o abajo"] = "abajo", pasos: int = 3) -> str:
    """Gira la rueda del ratón sobre donde esté el puntero."""
    _enviar(_raton(_RUEDA, (120 if direccion == "arriba" else -120) * max(1, min(pasos, 20))))
    return f"Desplacé {pasos} pasos hacia {direccion}."
