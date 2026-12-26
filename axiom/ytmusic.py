"""YouTube Music con Aeri (ex ytm-rs, github.com/grapedjuice/ytm-rs, GPL-3.0): app nativa en Rust, ~130 MB de RAM y
57 MB en disco (la de Electron, pear-devs v3.12, usaba ~970 MB y 399 MB; se cambió el 2026-12-21).

AXIOM la maneja por su control remoto: un WebSocket solo en 127.0.0.1:26540 que manda el estado del reproductor como JSON
al conectar y cada vez que cambia, y recibe órdenes {"cmd": ...}. Viene apagado: lo enciende "remote_enabled" en su
app.ron (preparar_app). Buscar va directo a la API web de YouTube Music, la misma que usa la app. Lo usan el servidor
MCP (servidores_mcp/youtube_music.py), «pon X» de AXIOM y la herramienta reproducir."""
import json
import os
import subprocess
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

URL = "ws://127.0.0.1:26540"  # no «localhost»: puede resolver a IPv6, que la app no escucha
CONFIG_APP = Path(os.environ.get("APPDATA", "")) / "ytm-rs" / "data" / "app.ron"
EXE_APP = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Aeri" / "ytm-rs.exe"
BUSQUEDA = "https://music.youtube.com/youtubei/v1/search?prettyPrint=false"
CLIENTE_WEB = {"clientName": "WEB_REMIX", "clientVersion": "1.20261215.01.00", "hl": "es", "gl": "CL"}
FILTRO_CANCIONES = "EgWKAQIIAWoKEAkQBRAKEAMQBA%3D%3D"  # el filtro «Canciones» de la búsqueda de YouTube Music
NO_ACTIVADA = ("El control de Aeri (YouTube Music) no está activado. Dime «prepara YouTube Music» y lo enciendo "
               "(cierro la app unos segundos) o enciéndelo tú en Aeri: Configuración › Avanzado › Control remoto.")
SIN_APP = "No encontré Aeri, la app de YouTube Music (github.com/grapedjuice/ytm-rs)."
ESPERA_ARRANQUE = 20  # s: abre en ~2 s; la primera canción tarda ~5 s más en preparar el reproductor
ESPERA_CAMBIO = 8  # s para ver en el estado que una orden se cumplió


class NoDisponible(RuntimeError):
    pass


@dataclass(frozen=True)
class Tema:
    video_id: str
    titulo: str
    detalle: str = ""  # «Don Toliver • Lemonade • 3:15»
    actual: bool = False
    indice: int = -1  # su lugar en la cola de la app

    def es(self, video_id: str) -> bool:
        return video_id == self.video_id

    def linea(self) -> str:
        return f"{self.titulo}" + (f" — {self.detalle}" if self.detalle else "")


# ---------- leer lo que devuelve YouTube Music (JSON de su API interna) ----------

def _textos(nodo) -> str:
    return "".join(r.get("text", "") for r in (nodo or {}).get("runs", []))


def _buscar_clave(nodo, clave):
    """El primer valor de esa clave en cualquier profundidad."""
    if isinstance(nodo, dict):
        if clave in nodo:
            return nodo[clave]
        nodo = list(nodo.values())
    if isinstance(nodo, list):
        for hijo in nodo:
            if (valor := _buscar_clave(hijo, clave)) is not None:
                return valor
    return None


def _cada(nodo, clave):
    """Todos los nodos que están bajo esa clave, en orden."""
    if isinstance(nodo, dict):
        for k, v in nodo.items():
            if k == clave:
                yield v
            yield from _cada(v, clave)
    elif isinstance(nodo, list):
        for hijo in nodo:
            yield from _cada(hijo, clave)


def leer_busqueda(datos: dict, cantidad: int = 10) -> list[Tema]:
    """Los resultados que se pueden poner (con videoId): el destacado primero y luego la lista, sin repetir."""
    temas: list[Tema] = []
    for tarjeta in _cada(datos, "musicCardShelfRenderer"):  # el «resultado destacado»
        video = _buscar_clave(tarjeta.get("title", {}), "videoId") or _buscar_clave(tarjeta.get("onTap", {}), "videoId")
        if video:
            temas.append(Tema(video, _textos(tarjeta.get("title")), _textos(tarjeta.get("subtitle"))))
    for item in _cada(datos, "musicResponsiveListItemRenderer"):
        video = (item.get("playlistItemData") or {}).get("videoId") or _buscar_clave(item.get("overlay", {}), "videoId")
        columnas = [_textos(_buscar_clave(c, "text")) for c in item.get("flexColumns", [])]
        if video and columnas:
            temas.append(Tema(video, columnas[0], " • ".join(c for c in columnas[1:] if c)))
    vistos, unicos = set(), []
    for tema in temas:
        if tema.video_id not in vistos:
            vistos.add(tema.video_id)
            unicos.append(tema)
    return unicos[:cantidad]


def minutos(segundos) -> str:
    segundos = int(segundos or 0)
    return f"{segundos // 60}:{segundos % 60:02d}"


def _app_abierta() -> list:
    import psutil

    return [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() == EXE_APP.name.lower()]


def _buscar_en_youtube(texto: str, solo_canciones: bool) -> dict:
    cuerpo = {"context": {"client": CLIENTE_WEB}, "query": texto, **({"params": FILTRO_CANCIONES} if solo_canciones else {})}
    pedido = urllib.request.Request(BUSQUEDA, json.dumps(cuerpo).encode(), {
        "Content-Type": "application/json", "User-Agent": "Mozilla/5.0", "Origin": "https://music.youtube.com"})
    try:
        with urllib.request.urlopen(pedido, timeout=15) as r:
            return json.load(r)
    except OSError as e:
        raise RuntimeError(f"no pude buscar en YouTube Music ({e})") from e


# ---------- el cliente ----------

class YouTubeMusic:
    def __init__(self, url: str = URL, exe: Path = EXE_APP, config: Path = CONFIG_APP, buscador=_buscar_en_youtube):
        self.url, self._exe, self._config, self._buscador = url, Path(exe), Path(config), buscador

    def _conectar(self):
        from websockets.sync.client import connect

        try:
            return connect(self.url, open_timeout=3, close_timeout=1)
        except (OSError, TimeoutError) as e:
            raise NoDisponible(NO_ACTIVADA) from e

    def _orden(self, ordenes=(), listo=None, espera: float = ESPERA_CAMBIO) -> dict:
        """Manda las órdenes y devuelve el estado de la app: el primero que cumpla `listo`, o el último que llegó."""
        try:
            ws = self._conectar()
        except NoDisponible:
            self.asegurar()  # cerrada: se abre sola y se reintenta una vez
            ws = self._conectar()
        with ws:
            estado = json.loads(ws.recv(timeout=5))
            for orden in ordenes:
                ws.send(json.dumps(orden))
            if listo is None:
                return estado
            fin = time.monotonic() + espera
            while not listo(estado) and (resto := fin - time.monotonic()) > 0:
                try:
                    estado = json.loads(ws.recv(timeout=resto))
                except TimeoutError:
                    break
            return estado

    def asegurar(self) -> bool:
        """Que el control responda: si Aeri está cerrada, enciende su control y la abre. True si la tuvo que abrir.
        NoDisponible con el motivo si no se puede."""
        if self.disponible():
            return False
        if not self._exe.exists():
            raise NoDisponible(SIN_APP)
        if _app_abierta():  # abierta con el control apagado: hay que reiniciarla
            raise NoDisponible(NO_ACTIVADA)
        encender_control(self._config)
        os.startfile(self._exe)
        fin = time.monotonic() + ESPERA_ARRANQUE
        while not self.disponible():
            if time.monotonic() > fin:
                raise NoDisponible(f"Abrí Aeri, pero su control no respondió en {ESPERA_ARRANQUE} s.")
            time.sleep(0.3)
        return True

    def disponible(self) -> bool:
        try:
            with self._conectar():
                return True
        except NoDisponible:
            return False

    # ---------- funciones ----------

    def estado(self) -> str:
        e = self._orden()
        if not e.get("title"):
            return "No hay nada cargado en YouTube Music."
        partes = [f"{'Sonando' if e.get('playing') else 'En pausa'}: {e['title']} — {e.get('artist', '')}",
                  f"{minutos(e.get('position'))} de {minutos(e.get('duration'))}",
                  f"volumen {round((e.get('volume') or 0) * 100)} %"]
        if e.get("album"):
            partes.insert(1, f"álbum {e['album']}")
        if e.get("repeat") in ("all", "one"):
            partes.append("repite " + ("todo" if e["repeat"] == "all" else "esta canción"))
        if e.get("shuffle"):
            partes.append("aleatorio")
        if e.get("liked"):
            partes.append("te gusta")
        return " · ".join(partes) + "."

    def control(self, accion: str) -> str:
        if accion in ("pantalla_completa", "salir_pantalla_completa"):
            return "Aeri no deja que la pongan en pantalla completa desde fuera."
        if accion in ("play", "pausa", "alternar"):
            e = self._orden()
            if accion == "alternar" or e.get("playing") != (accion == "play"):
                self._orden([{"cmd": "toggle"}])
            return "Listo."
        if accion == "silenciar":
            e = self._orden()
            return self.volumen(0 if (e.get("volume") or 0) > 0 else 50)
        ordenes = {"siguiente": {"cmd": "next"}, "anterior": {"cmd": "prev"}, "me_gusta": {"cmd": "like", "value": True},
                   "no_me_gusta": {"cmd": "dislike", "value": True}, "aleatorio": {"cmd": "shuffle"}}
        if accion not in ordenes:
            raise ValueError(f"accion: {', '.join(['play', 'pausa', 'alternar', 'silenciar', *ordenes])}.")
        self._orden([ordenes[accion]])
        return {"me_gusta": "Marcada como «me gusta».", "no_me_gusta": "Marcada como «no me gusta».",
                "aleatorio": "Modo aleatorio cambiado."}.get(accion, "Listo.")

    def volumen(self, porcentaje: int = -1) -> str:
        if porcentaje < 0:
            return f"Volumen de YouTube Music: {round((self._orden().get('volume') or 0) * 100)} %."
        objetivo = max(0, min(100, porcentaje))
        e = self._orden([{"cmd": "set_volume", "value": objetivo / 100}],
                        lambda s: abs((s.get("volume") or 0) - objetivo / 100) < 0.01)
        return f"Volumen de YouTube Music: {round((e.get('volume') or 0) * 100)} %."

    def tiempo(self, accion: str, segundos: int) -> str:
        if accion not in ("ir_a", "adelantar", "retroceder"):
            raise ValueError("accion: ir_a, adelantar o retroceder.")
        segundos = max(0, int(segundos))
        if accion != "ir_a":
            actual = self._orden().get("position") or 0
            segundos = max(0, actual + (segundos if accion == "adelantar" else -segundos))
        self._orden([{"cmd": "seek", "value": segundos}])
        return "Listo."

    def repetir(self, modo: str) -> str:
        objetivo = {"no": "off", "todo": "all", "una": "one"}.get(modo)
        if objetivo is None:
            raise ValueError("modo: no, todo o una.")
        self._orden([{"cmd": "repeat", "value": objetivo}])
        return {"off": "Sin repetir.", "all": "Repitiendo toda la cola.", "one": "Repitiendo esta canción."}[objetivo]

    def buscar(self, texto: str, cantidad: int = 5, solo_canciones: bool = True) -> list[Tema]:
        temas = leer_busqueda(self._buscador(texto, solo_canciones) or {}, cantidad)
        if not temas and solo_canciones:  # un podcast o un video que no está como canción
            return self.buscar(texto, cantidad, solo_canciones=False)
        return temas

    def reproducir(self, busqueda: str, como: str = "ahora") -> str:
        """como: ahora (suena ya), siguiente (después de la actual) o al_final (al final de la cola)."""
        temas = self.buscar(busqueda, 1)
        if not temas:
            return f"No encontré «{busqueda}» en YouTube Music."
        tema = temas[0]
        encolar = {"cmd": "enqueue", "value": tema.video_id, "next": como != "al_final"}
        if como != "ahora":
            self._orden([encolar], lambda s: any(i.get("id") == tema.video_id for i in s.get("up_next", [])))
            return f"Agregué «{tema.titulo}» {'para después de la actual' if como == 'siguiente' else 'al final de la cola'}."
        e = self._orden([encolar], lambda s: any(i.get("id") == tema.video_id for i in s.get("up_next", [])))
        fila = next((i for i in e.get("up_next", []) if i.get("id") == tema.video_id), None)
        salto = {"cmd": "jump", "value": fila["index"], "id": tema.video_id} if fila else {"cmd": "next"}
        # Saltar ya la hace sonar, pero el primer estado llega con playing=false (medio segundo antes): se espera a que suene
        # para no apretar «pausa» por error. La primera canción tras abrir tarda ~5 s.
        e = self._orden([salto], lambda s: s.get("id") == tema.video_id and s.get("playing"), espera=12)
        if e.get("id") != tema.video_id:
            return f"Agregué «{tema.titulo}» a la cola de YouTube Music, pero no logré saltar a ella: está a continuación."
        if not e.get("playing"):
            self._orden([{"cmd": "toggle"}], lambda s: s.get("playing"))
        return f"Sonando en YouTube Music: {tema.linea()}."

    def cola(self, accion: str = "ver", indice: int = -1, hasta: int = -1) -> str:
        e = self._orden()
        filas = e.get("up_next", [])
        if accion == "ver":
            if not e.get("title") and not filas:
                return "La cola está vacía."
            lineas = [f"{e['index']}. ▶ {e['title']} — {e.get('artist', '')}"] if e.get("title") and e.get("index") is not None else []
            return "\n".join(lineas + [f"{i['index']}. {i['title']} — {i.get('artist', '')}" for i in filas])
        if accion == "limpiar":
            ordenes = [{"cmd": "remove", "value": i["index"], "id": i["id"]} for i in sorted(filas, key=lambda i: -i["index"])]
            self._orden(ordenes, lambda s: not s.get("up_next"))
            return "Quité las canciones que venían después de la actual."
        if indice < 0:
            raise ValueError("Dime el número de la canción en la cola (el que muestra ver).")
        if accion == "tocar":
            self._orden([{"cmd": "jump", "value": indice}])
            return f"Sonando la {indice} de la cola."
        if accion == "quitar":
            self._orden([{"cmd": "remove", "value": indice}])
            return f"Quité la {indice} de la cola."
        if accion == "mover":
            if hasta < 0:
                raise ValueError("Dime a qué posición moverla (hasta).")
            self._orden([{"cmd": "move", "value": indice, "to": hasta}])
            return f"Moví la {indice} a la posición {hasta}."
        raise ValueError("accion: ver, tocar, quitar, mover o limpiar.")


# ---------- encender el control remoto de la app ----------

def encender_control(config: Path = CONFIG_APP) -> None:
    """remote_enabled = "1" en el app.ron de Aeri (con la app cerrada: al salir, la app lo reescribe). Si la app nunca se
    abrió, no hay archivo: lo crea con solo esa línea y la app completa el resto."""
    try:
        texto = config.read_text(encoding="utf-8")
    except OSError:
        config.parent.mkdir(parents=True, exist_ok=True)
        config.write_text('{\n    "remote_enabled": "1",\n}\n', encoding="utf-8")
        return
    if '"remote_enabled": "1"' in texto:
        return
    nuevo = texto.replace('"remote_enabled": "0"', '"remote_enabled": "1"') if '"remote_enabled"' in texto \
        else texto.replace("{", '{\n    "remote_enabled": "1",', 1)
    temporal = config.with_suffix(".axiom.tmp")
    temporal.write_text(nuevo, encoding="utf-8")
    os.replace(temporal, config)


def preparar_app(exe: Path = EXE_APP, config: Path = CONFIG_APP, cliente: YouTubeMusic | None = None) -> str:
    """Cierra Aeri, enciende su control remoto y la vuelve a abrir. Lo pide el usuario: corta lo que suene unos segundos."""
    cliente = cliente or YouTubeMusic(exe=exe, config=config)
    if cliente.disponible():
        return "YouTube Music (Aeri) ya está listo para controlarlo."
    if not Path(exe).exists():
        return SIN_APP
    if _app_abierta():
        subprocess.run(["taskkill", "/IM", Path(exe).name], capture_output=True)  # como cerrar la ventana: guarda su config
        fin = time.monotonic() + 8
        while _app_abierta() and time.monotonic() < fin:
            time.sleep(0.3)
        if _app_abierta():  # se fue a la bandeja: hay que cerrarla del todo para que no pise la config
            subprocess.run(["taskkill", "/F", "/IM", Path(exe).name], capture_output=True)
            time.sleep(1)
    encender_control(config)
    os.startfile(exe)
    fin = time.monotonic() + ESPERA_ARRANQUE
    while not cliente.disponible() and time.monotonic() < fin:
        time.sleep(0.3)
    if not cliente.disponible():
        return "Encendí el control de Aeri, pero la app no respondió todavía. Dame unos segundos y vuelve a pedirlo."
    return "Listo: YouTube Music (Aeri) queda conectado a AXIOM (solo en este PC). Ya puedes pedirme canciones, cola…"
