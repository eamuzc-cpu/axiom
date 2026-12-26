"""Música: pausar, seguir, saltar y «qué suena», con el control multimedia de Windows (el de la pantalla de bloqueo).

Por qué no las teclas multimedia: pausa y reanudar son la MISMA tecla. Con la música ya en pausa, «para la música»
la volvía a poner. Este control sabe si algo suena, así «para» solo pausa y «sigue» solo reanuda.

Las órdenes cortas se resuelven sin el cerebro (pedido_de_musica): el 27/10 «Para la música, por favor» llegó a Gemini,
que leyó «para» como preposición y, con el gusto anotado «usar la app de YouTube Music cuando pida música», la abrió.
«Pon música» abre la app de escritorio configurada (musica.app) y le da play."""
import asyncio
import ctypes
import re
import subprocess
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta

SONANDO, EN_PAUSA = 4, 5  # GlobalSystemMediaTransportControlsSessionPlaybackStatus
_LLAMADO = r"^\W*(?:(?:hola|oye|ey|eh|ok)\W+)?(?:(?:axi|aksi|axiom|axi[oó]n)\W+)?(?:por\s+favor\W+)?"
_OBJETO = r"(?:\s+(?:a\s+)?(?:la|el|esta|esa)?\s*(?:m[uú]sica|canci[oó]n|video|reproducci[oó]n))"
_COLA = r"(?:\W+[\wáéíóúñ]+){0,3}\W*$"  # «por favor», «un rato», «ahora»…
_CORTESIA = r"(?:\W+(?:por\s+favor|porfa|gracias|ahora|ya))*\W*$"
_ORDENES = (  # el verbo va al principio: «busca un video para aprender inglés» no es «para»
    # Sin «la música/el video» detrás, solo cortesía: el 31/10 «Apaga el PC» (por Telegram) pausó la música.
    ("pausar", _LLAMADO + r"(?:p[aá]ra(?:la|lo)?|det[eé]n(?:la|lo)?|pausa(?:la|lo)?|pon(?:le|e)?\s+pausa|apaga|calla)"
               r"(?:" + _OBJETO + _COLA + r"|(?:\W+un\s+(?:rato|momento|segundo|poco))?" + _CORTESIA + ")"),
    ("seguir", _LLAMADO + r"(?:(?:sigue|contin[uú]a)" + _OBJETO + r"|reanuda(?:la|lo)?" + _OBJETO + r"?|"
               r"(?:dale|pon(?:le|e)?)\s+play" + _OBJETO + r"?|play|despausa)" + _COLA),
    ("siguiente", _LLAMADO + r"(?:siguiente(?:\s+canci[oó]n)?|(?:pasa|salta|cambia)(?:\s+(?:la\s+)?canci[oó]n)|"
                  r"pon\s+la\s+siguiente)" + _COLA),
    ("anterior", _LLAMADO + r"(?:(?:pon\s+|vuelve\s+a\s+)?la\s+anterior|canci[oó]n\s+anterior)" + _COLA),
    ("que_suena", _LLAMADO + r"qu[eé]\s+(?:est[aá]\s+sonando|suena|canci[oó]n\s+(?:es|est[aá]\s+sonando))" + _COLA),
    ("poner", _LLAMADO + r"pon(?:me|e)?\s+(?:la\s+|algo\s+de\s+|un\s+poco\s+de\s+)?m[uú]sica" + _CORTESIA),
)
MAX_PALABRAS = 8
# Las sesiones de los navegadores en el control de Windows (Firefox se anota con ese código). Un video de YouTube
# abierto en Chrome es la sesión «chrome.exe»; la app de música es otra («ytm-rs.exe», Aeri).
NAVEGADORES = ("chrome", "msedge", "brave", "opera", "vivaldi", "firefox", "308046b0af4a39cb")


def pedido_de_musica(texto: str) -> str | None:
    """«Para la música, por favor» -> «pausar». Solo órdenes cortas; lo demás va al cerebro."""
    if len(texto.split()) > MAX_PALABRAS:
        return None
    return next((accion for accion, patron in _ORDENES if re.search(patron, texto, re.I)), None)


def donde_de(texto: str) -> str:
    """De qué habla: «video» (el del navegador: YouTube en Chrome), «musica» (la app de música) o «» (lo que suene).
    El 29/10 «ponle play al video» con YouTube Music sonando respondía «ya está sonando» y no tocaba el video."""
    if re.search(r"\bvideos?\b|\byoutube\b(?!\s+music)", texto, re.I):
        return "video"
    return "musica" if re.search(r"\bm[uú]sica\b|\bcanci[oó]n\b|youtube\s+music|spotify", texto, re.I) else ""


def _de_navegador(sesion) -> bool:
    return any(n in sesion.source_app_user_model_id.lower() for n in NAVEGADORES)


# ---------- el control de Windows ----------

def _gestor():
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager

    return GlobalSystemMediaTransportControlsSessionManager.request_async()


async def _sesion(nombre_app: str = "", donde: str = ""):
    """Lo que suena; si nada suena, la sesión actual (pausada). Con nombre_app, la de esa app. donde: «video» = solo
    las de los navegadores, «musica» = solo las demás (la app de música)."""
    gestor = await _gestor()
    sesiones = list(gestor.get_sessions())
    if nombre_app:
        return next((s for s in sesiones if nombre_app.lower() in s.source_app_user_model_id.lower()), None)
    if donde:
        sesiones = [s for s in sesiones if _de_navegador(s) == (donde == "video")]
    sonando = [s for s in sesiones if s.get_playback_info().playback_status == SONANDO]
    if sonando:
        return sonando[0]
    return (sesiones[0] if sesiones else None) if donde else gestor.get_current_session()


def _video_con_teclas() -> str:
    """Un video que Windows aún no conoce (nunca sonó: Chrome bloqueó que partiera solo): su pestaña de YouTube al
    frente y «k», el atajo de YouTube para play. Nunca abre otra pestaña con el mismo video (lo hacía el 29/10)."""
    from axiom import uia
    from axiom.ventanas_win32 import al_frente, navegadores, teclas

    navs = navegadores()
    hallada = uia.seleccionar_pestana(navs, "- YouTube") if navs else None
    if hallada is None:
        return "No encontré ningún video de YouTube abierto en el navegador."
    h, nombre = hallada
    if not al_frente(h):
        return f"Encontré «{nombre}», pero no pude traer el navegador al frente."
    import time

    time.sleep(0.3)  # que la pestaña elegida quede a la vista antes de la tecla
    teclas(0x4B)  # k
    return f"Le di play a «{nombre.removesuffix(' - YouTube')}» en su pestaña."


async def _titulo(sesion) -> str:
    try:
        datos = await sesion.try_get_media_properties_async()
    except OSError:
        return ""
    if not datos or not datos.title:
        return ""
    return f"«{datos.title}»" + (f" de {datos.artist}" if datos.artist else "")


def _tecla(vk: int) -> None:
    """Sin el paquete winrt: la tecla multimedia (alterna, pero es mejor que nada)."""
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def video_ya_abierto(titulo: str) -> str | None:
    """Si ese video ya está en una pestaña del navegador, la trae al frente y le da play, sin abrir otra. None si no.
    El 29/10 «pon la pestaña de Entre Broma y Broma y ponle play» abrió el mismo video en una pestaña nueva."""
    from axiom import uia
    from axiom.apps import plano
    from axiom.ventanas_win32 import al_frente, navegadores

    buscado = plano(titulo).strip()[:60]
    navs = navegadores() if buscado else []
    if not navs:
        return None
    nombre = next((n for _h, n in uia.listar_pestanas(navs) if buscado in plano(n)), None)
    hallada = uia.seleccionar_pestana(navs, nombre) if nombre else None
    if hallada is None:
        return None
    al_frente(hallada[0])
    play = asyncio.run(controlar("seguir", donde="video"))  # lo llaman herramientas que corren en su propio hilo
    return f"«{hallada[1].removesuffix(' - YouTube')}» ya estaba abierto: puse su pestaña al frente. {play}"


async def controlar(accion: str, app: str = "", donde: str = "") -> str:
    try:
        sesion = await _sesion(donde=donde) if donde else await _sesion()
    except ImportError:
        _tecla({"pausar": 0xB3, "seguir": 0xB3, "siguiente": 0xB0, "anterior": 0xB1}.get(accion, 0xB3))
        return "Listo."
    if accion == "poner" and donde != "video":
        return await poner(app, sesion)
    que = "el video" if donde == "video" else "la música"
    if sesion is None:
        if donde == "video" and accion in ("seguir", "poner"):
            return await asyncio.to_thread(_video_con_teclas)
        return "No hay ningún video del navegador sonando ni en pausa." if donde == "video" else "No hay nada sonando ni en pausa."
    estado, titulo = sesion.get_playback_info().playback_status, await _titulo(sesion)
    if accion == "pausar":
        if estado != SONANDO:
            return f"{que.capitalize()} ya estaba en pausa."
        await sesion.try_pause_async()
        return f"Pausé {titulo}." if titulo else f"Pausé {que}."
    if accion in ("seguir", "poner"):
        if estado == SONANDO:
            return f"Ya está sonando {titulo}." if titulo else "Ya está sonando."
        await sesion.try_play_async()
        return f"Sigue {titulo}." if titulo else f"Sigue {que}."
    if accion in ("siguiente", "anterior"):
        await (sesion.try_skip_next_async() if accion == "siguiente" else sesion.try_skip_previous_async())
        await asyncio.sleep(0.8)  # el título cambia un momento después
        titulo = await _titulo(sesion)
        return f"Ahora suena {titulo}." if titulo else "Listo."
    if not titulo:
        return "No sé qué está sonando."
    return f"{'Suena' if estado == SONANDO else 'Está en pausa'} {titulo}."


async def poner(app: str, sesion=None) -> str:
    """«Pon música»: si hay algo en pausa, le da play; si no, abre la app de música (musica.app) y le da play."""
    if sesion is not None and sesion.get_playback_info().playback_status != SONANDO:
        await sesion.try_play_async()
        titulo = await _titulo(sesion)
        return f"Sigue {titulo}." if titulo else "Sigue la música."
    if sesion is not None:
        return "Ya está sonando música."
    if not app or not Path(app).exists():
        return "No hay nada en pausa y no tengo una app de música configurada (musica.app en la configuración)."
    subprocess.Popen([app], creationflags=0x00000008)  # DETACHED_PROCESS: sigue abierta aunque cierres AXIOM
    nombre = Path(app).stem
    for _ in range(30):  # hasta 15 s: la app tarda en registrar su sesión de música
        await asyncio.sleep(0.5)
        sesion = await _sesion(nombre)
        if sesion is not None:
            await asyncio.sleep(1.0)  # que termine de cargar la última canción
            await sesion.try_play_async()
            await asyncio.sleep(0.8)
            titulo = await _titulo(sesion)
            return f"Abrí {nombre} y puse play{': ' + titulo if titulo else ''}."
    return f"Abrí {nombre}, pero no alcancé a darle play: dale play tú o di «sigue la música»."


class Musica:
    def __init__(self, app=lambda: ""):
        self._app = app  # app() -> la ruta de la app de música de la config, leída en el momento

    @herramienta(riesgo="seguro")
    async def musica(self, accion: Annotated[str, "pausar, seguir, siguiente, anterior, que_suena o poner"],
                     donde: Annotated[str, "video = el video ya abierto en el navegador (YouTube en Chrome…); musica = "
                                           "la app de música; vacío = lo que esté sonando"] = "") -> str:
        """Controla la música o el video que ya está abierto (YouTube Music, Spotify, un video de YouTube en Chrome…),
        en su lugar, sin abrir nada: pausar solo pausa, seguir solo reanuda (play), siguiente y anterior cambian de
        canción, que_suena dice qué es, y poner abre la app de música y le da play. «Para la música» = pausar.
        «Ponle play al video (de YouTube) que está abierto» = seguir con donde=video (nunca reproducir: abre otra
        pestaña)."""
        if accion not in ("pausar", "seguir", "siguiente", "anterior", "que_suena", "poner"):
            raise ValueError("accion: pausar, seguir, siguiente, anterior, que_suena o poner.")
        if donde not in ("", "video", "musica"):
            raise ValueError("donde: video, musica o vacío.")
        return await controlar(accion, self._app(), donde)
