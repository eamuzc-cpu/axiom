"""Tu celular Android con NectarLink (repo en ~/Repos/nectarlink, app v0.1.4): el panel y lo que hay en el celu.

Dos piezas, cada una con su emparejamiento:
- El panel: la app NectarLink de Windows. abrir_panel() la abre o la trae al frente; se conecta sola con el celu que
  emparejaste en ella (notificaciones, mensajes, llamadas, pantalla del celu, apps en ventanas). «Abre el panel del celu»
  la abre al tiro (axiom/rapido.py).
- El enlace de AXIOM: el CLI de la repo con el subcomando `serve` (agregado para AXIOM el 31/10, compilado en
  target/release/nectarlink.exe). Es un segundo «PC» llamado AXIOM, emparejado aparte con el celu, que se queda conectado
  y trae las notificaciones completas al instante, SMS, llamadas, contactos, fotos, batería y ajustes rápidos. Una
  identidad no puede estar conectada dos veces: todos los comandos pasan por ese mismo proceso, y lo que necesita un
  proceso propio (emparejar, mirar la pantalla) lo pausa un momento.

Lo usa el servidor MCP servidores_mcp/telefono.py."""
import collections
import json
import os
import queue
import re
import subprocess
import threading
import time
import winreg
from datetime import datetime
from pathlib import Path

REPO = Path.home() / "Repos" / "nectarlink"
CLI = REPO / "target" / "release" / "nectarlink.exe"
INSTALADOR = REPO.parent / "nectarlink-release" / "Nectarlink-0.1.4-x64-setup.exe"
EXE_PANEL = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Nectarlink" / "nectarlink-desktop.exe"
OFERTAS = ("sms.show", "calls.show", "contacts.show", "photos.show")  # lo que un PC muestra (como la app de Windows)
PAGINAS = {"inicio": None, "timeline": "open-timeline", "ajustes": "open-settings", "guia": "open-guide"}
ESPERA = 60  # s por comando: el CLI espera hasta 20 s a que el celu se conecte, más lo que tarde en responder
SIN_PANEL = (f"No encontré la app NectarLink de Windows. Instálala con {INSTALADOR} (pide permiso de administrador) y "
             "emparéjala con el celu escaneando su QR desde la app NectarLink del teléfono.")
SIN_CLI = (f"Falta el enlace de AXIOM con el celu ({CLI}). Se compila en {REPO} con: "
           "cargo build --release -p nectarlink-cli")
SIN_PAREO = ("AXIOM todavía no está emparejado con tu celu. Dime «empareja el celu»: se abre una ventana con un QR que "
             "escaneas desde la app NectarLink del teléfono (Agregar PC).")
DESCONECTADO = ("El celu no se conectó en 20 s. Revisa que esté en la misma Wi-Fi que el PC y que la app NectarLink del "
                "celu esté activa (con la batería sin restricciones).")
SIN_PERMISO = ("El celu no le da permiso a AXIOM para eso: en la app NectarLink del celu, toca el PC «AXIOM» y enciende ese "
               "interruptor (y dale a la app el permiso de Android que pida).")
_ERRORES = (  # lo que dice el CLI -> qué hacer
    ("no paired device", SIN_PAREO),
    ("didn't come online", DESCONECTADO),
    ("denied", SIN_PERMISO),
    ("unsupported", "Tu celu no ofrece eso todavía: en la app NectarLink del celu puede faltar un permiso (notificaciones, "
                    "SMS, llamadas, contactos o fotos)."),
    ("didn't ask its user", "El celu no mostró el aviso para compartir su pantalla: desbloquéalo y vuelve a pedirlo."),
)
_DISPOSITIVO = re.compile(r"^(?P<nombre>.+?)\s+(?P<tipo>Phone|Tablet)\s+(?P<enlace>.+?)\s{2}(?P<id>\S+)(?:\s+\[wake\])?$")
_BATERIA = re.compile(r": battery (\d+)%( \(charging\))?$")


class NoDisponible(Exception):
    """Falta algo que el usuario tiene que hacer (instalar, compilar, emparejar): el mensaje dice qué."""


def exe_panel() -> Path | None:
    """Dónde quedó instalada la app de Windows (el instalador lo anota en HKLM\\Software\\Nectarlink)."""
    for vista in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"Software\Nectarlink", 0, winreg.KEY_READ | vista) as k:
                ruta = Path(winreg.QueryValueEx(k, "InstallDir")[0]) / EXE_PANEL.name
            if ruta.exists():
                return ruta
        except OSError:
            pass
    return EXE_PANEL if EXE_PANEL.exists() else None


def abrir_panel(pagina: str = "inicio") -> str:
    """Abre la app NectarLink (o la trae al frente si ya está abierta: la segunda vez solo la activa)."""
    exe = exe_panel()
    if exe is None:
        raise NoDisponible(SIN_PANEL)
    tarea = PAGINAS.get(pagina)
    subprocess.Popen([str(exe), *(["--task", tarea] if tarea else [])], close_fds=True,
                     creationflags=subprocess.DETACHED_PROCESS)
    return "Abrí el panel del celu (NectarLink)" + (f" en {pagina}" if tarea else "") + ": se conecta solo con tu celular."


def traducir(error: str) -> str:
    for pista, texto in _ERRORES:
        if pista in error.lower():
            return texto
    return error


def linea_notificacion(n: dict, numero: int) -> str:
    hora = datetime.fromtimestamp(n["when"] / 1000).strftime("%d/%m %H:%M") if n.get("when") else "--"
    partes = [f"{numero}. [{hora}] {n.get('app_name') or n.get('app')}"]
    for campo in ("title", "text", "sub"):
        if n.get(campo) and n[campo] not in " ".join(partes):
            partes.append(n[campo])
    mensajes = (n.get("conversation") or {}).get("messages") or []
    if mensajes:
        partes.append("chat: " + " / ".join(f"{m.get('sender') or 'tú'}: {m['text']}" for m in mensajes[-4:]))
    botones = [a["title"] + (" (responde con texto)" if a.get("reply") else "") for a in n.get("actions") or []]
    if botones:
        partes.append("botones: " + ", ".join(botones))
    return " · ".join(partes)


class Enlace:
    """El proceso `nectarlink serve` y lo que va llegando del celu."""

    def __init__(self, cli: Path = CLI, nombre: str = "AXIOM", descargas: Path | None = None, dispositivo: str = ""):
        self.cli, self.nombre, self.descargas, self.dispositivo = Path(cli), nombre, descargas, dispositivo
        self.notificaciones: dict[str, dict] = {}  # clave -> lo que el celu muestra ahora
        self.eventos: collections.deque = collections.deque(maxlen=40)  # (hora, texto): llamadas, batería, fotos…
        self.bateria = ""
        self.lista: list[str] = []  # claves en el orden de la última lista mostrada («responde la 2»)
        self._proceso: subprocess.Popen | None = None
        self._pareo: subprocess.Popen | None = None
        self._salida: queue.Queue = queue.Queue()
        self._candado = threading.RLock()  # un comando a la vez, y un solo proceso
        self._en_comando = False
        self._listo = threading.Event()
        self._con_lista = threading.Event()  # llegó la primera lista de notificaciones

    # ---------- el proceso ----------

    def _ofertas(self) -> list[str]:
        """En cada comando: un comando del CLI vuelve a anunciar lo que el PC muestra, y sin estas dejaría solo la suya."""
        return [x for oferta in OFERTAS for x in ("--offer", oferta)]

    def _globales(self) -> list[str]:
        return ["--name", self.nombre, *(["--downloads-dir", str(self.descargas)] if self.descargas else []),
                *self._ofertas()]

    def iniciar(self) -> None:
        with self._candado:
            if self._proceso is not None and self._proceso.poll() is None:
                return
            if not self.cli.exists():
                raise NoDisponible(SIN_CLI)
            if self._pareo is not None and self._pareo.poll() is None:
                raise NoDisponible("Estoy emparejando con el celu: termina de escanear el QR de la ventana y vuelve a pedirlo.")
            self._listo.clear()
            self._con_lista.clear()
            self._en_comando = False
            self.notificaciones.clear()
            self._proceso = subprocess.Popen(
                [str(self.cli), *self._globales(), "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=subprocess.CREATE_NO_WINDOW)
            threading.Thread(target=self._leer, args=(self._proceso,), daemon=True, name="telefono-enlace").start()
            if not self._listo.wait(20):
                self.detener()
                raise NoDisponible("El enlace con el celu no arrancó (nectarlink.exe serve no respondió).")

    def detener(self) -> None:
        with self._candado:
            proceso, self._proceso = self._proceso, None
        if proceso is not None and proceso.poll() is None:
            try:
                proceso.stdin.close()  # serve termina solo al cerrarse su entrada
                proceso.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                proceso.kill()

    def _leer(self, proceso: subprocess.Popen) -> None:
        for linea in proceso.stdout:
            if proceso is not self._proceso:
                return  # uno que ya se detuvo: lo suyo no se mezcla con el proceso nuevo
            linea = linea.rstrip("\n")
            dato = None
            if linea.startswith("{"):
                try:
                    dato = json.loads(linea)
                except ValueError:
                    pass
            if isinstance(dato, dict) and "ev" in dato:
                self._evento(dato)
            elif isinstance(dato, dict) and dato.get("started"):  # de aquí al «done», todo es del comando
                self._en_comando = True
            elif isinstance(dato, dict) and dato.get("done"):
                self._en_comando = False
                self._salida.put(dato)
            elif self._en_comando:
                self._salida.put(linea)
            elif linea.strip():
                self._anotar(linea.strip())
        if proceso is self._proceso:
            self._salida.put({"done": True, "error": "el enlace con el celu se cerró"})

    def _anotar(self, texto: str) -> None:
        self.eventos.append((time.time(), texto))
        m = _BATERIA.search(texto)
        if m:
            self.bateria = f"{m[1]} %" + (" (cargando)" if m[2] else "")

    def _evento(self, d: dict) -> None:
        tipo, celu = d["ev"], d.get("device", "")
        if tipo == "ready":
            self._listo.set()
        elif tipo == "notifications":
            otras = {k: n for k, n in self.notificaciones.items() if n.get("device") != celu}
            self.notificaciones = otras | {n["key"]: {**n, "device": celu} for n in d.get("items", [])}
            self._con_lista.set()
        elif tipo == "notification":
            n = {**d["item"], "device": celu}
            self.notificaciones[n["key"]] = n
            self._anotar(f"notificación de {n.get('app_name')}: {n.get('title') or n.get('text') or ''}")
        elif tipo == "notification_removed":
            self.notificaciones.pop(d.get("key", ""), None)

    def comando(self, *args) -> str:
        """Un comando del CLI sobre la conexión abierta; devuelve lo que imprimió."""
        with self._candado:
            self.iniciar()
            while not self._salida.empty():
                self._salida.get_nowait()
            lineas = []
            try:
                self._proceso.stdin.write(json.dumps([*self._ofertas(), *map(str, args)]) + "\n")
                self._proceso.stdin.flush()
                while not isinstance(item := self._salida.get(timeout=ESPERA), dict):
                    lineas.append(item)
            except queue.Empty:
                self.detener()  # su «done» llegaría en medio del próximo comando: mejor empezar de cero
                raise RuntimeError("el celu no respondió a tiempo") from None
            except OSError as e:
                self.detener()
                raise RuntimeError(f"el enlace con el celu se cayó ({e})") from None
        if item.get("error"):
            raise RuntimeError(traducir(item["error"]))
        return "\n".join(lineas).strip()

    def _celulares(self) -> list[re.Match]:
        return [m for linea in self.comando("devices", "--wait", "0").splitlines() if (m := _DISPOSITIVO.match(linea.strip()))]

    def celu(self) -> str:
        """El id del celular emparejado con AXIOM (config telefono.dispositivo, o el primero)."""
        if not self.dispositivo:
            celulares = self._celulares()
            if not celulares:
                raise NoDisponible(SIN_PAREO)
            self.dispositivo = celulares[0]["id"]
        return self.dispositivo

    def conexion(self) -> str:
        """online (…), connecting u offline: al tiro, sin esperar."""
        celu = self.celu()
        return next((m["enlace"] for m in self._celulares() if m["id"] == celu or m["nombre"] == celu), "offline")

    def _aparte(self, *args, ventana: bool = False, espera: float = 120):
        """Un comando en su propio proceso (con el enlace pausado: la misma identidad no se conecta dos veces)."""
        with self._candado:
            self.detener()
            comando = [str(self.cli), *self._globales(), *map(str, args)]
            if ventana:
                return subprocess.Popen(["cmd", "/c", *comando, "&", "pause"], creationflags=subprocess.CREATE_NEW_CONSOLE)
            return subprocess.run(comando, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  timeout=espera, creationflags=subprocess.CREATE_NO_WINDOW)

    # ---------- lo que piden las herramientas ----------

    def ver_notificaciones(self, app: str = "", cantidad: int = 15) -> str:
        self.celu()  # sin emparejar: lo dice al tiro
        if not self._con_lista.wait(10):  # recién conectado, la primera lista llega en 1-3 s
            if self.conexion().startswith("online"):
                return ("El celu está conectado pero no me manda sus notificaciones: en la app NectarLink del celu dale el "
                        "permiso de notificaciones y, en el PC «AXIOM», enciende «Notificaciones».")
            return DESCONECTADO
        hay = sorted(self.notificaciones.values(), key=lambda n: n.get("when", 0), reverse=True)
        if app:
            hay = [n for n in hay if app.lower() in f"{n.get('app_name', '')} {n.get('app', '')}".lower()]
        hay = hay[:cantidad]
        self.lista = [n["key"] for n in hay]
        if not hay:
            return f"No hay notificaciones{' de ' + app if app else ''} en el celu."
        return "\n".join(linea_notificacion(n, i) for i, n in enumerate(hay, 1))

    def estado(self) -> str:
        celu = self.celu()
        partes = [f"Conexión con AXIOM: {self.conexion()}"]
        if self.bateria:
            partes.append(f"Batería: {self.bateria}")
        try:
            partes.append("Ajustes rápidos: " + (self.comando("toggles", celu) or "sin datos"))
        except RuntimeError as e:
            partes.append(f"Ajustes rápidos: {e}")
        partes.append(f"Notificaciones en el celu: {len(self.notificaciones)}")
        if self.eventos:
            partes.append("Últimos avisos:\n" + "\n".join(f"{time.strftime('%H:%M', time.localtime(t))} {x}"
                                                          for t, x in list(self.eventos)[-8:]))
        return "\n".join(partes)

    def notificacion(self, numero: int, accion: str, texto: str = "") -> str:
        if not 1 <= numero <= len(self.lista):
            return "Primero muéstrame las notificaciones (el número es el de esa lista)."
        clave = self.lista[numero - 1]
        n = self.notificaciones.get(clave)
        if n is None:
            return "Esa notificación ya no está en el celu."
        nombre = n.get("title") or n.get("app_name")
        if accion == "descartar":
            self.comando("dismiss", n["device"], clave)
            return f"Listo, descarté la de {nombre}."
        botones = n.get("actions") or []
        if accion == "responder":
            boton = next((a for a in botones if a.get("reply")), None)
            if boton is None:
                return f"La notificación de {nombre} no se puede responder desde el PC."
            if not texto.strip():
                return "¿Qué le respondo?"
            self.comando("act", n["device"], clave, boton["id"], "--reply", texto)
            return f"Respondí a {nombre}: «{texto}»."
        boton = next((a for a in botones if a["title"].lower() == accion.lower()), None)
        if boton is None:
            return f"Esa notificación no tiene el botón «{accion}». Tiene: {', '.join(a['title'] for a in botones) or 'ninguno'}."
        self.comando("act", n["device"], clave, boton["id"])
        return f"Listo: «{boton['title']}» en la de {nombre}."

    def mensajes(self, conversacion: str = "", cantidad: int = 10) -> str:
        celu = self.celu()
        hilos = self.comando("sms", celu, "threads", "--limit", 30 if conversacion else cantidad)
        if not conversacion:
            return hilos or "No hay conversaciones de SMS en el celu."
        ids = [(m[1], linea) for linea in hilos.splitlines() if (m := re.match(r"\[([^\]]+)\]", linea))]
        hilo = next((i for i, _l in ids if i == conversacion), None) or \
            next((i for i, linea in ids if conversacion.lower() in linea.lower()), None)
        if hilo is None:
            return f"No encontré una conversación con «{conversacion}». Estas son las últimas:\n{hilos}"
        return self.comando("sms", celu, "show", hilo, "--limit", cantidad) or "Esa conversación está vacía."

    def fotos(self, cantidad: int = 5, bajar: bool = True) -> str:
        celu = self.celu()
        lista = self.comando("photos", celu, "list", "--limit", cantidad)
        if not bajar or not lista:
            return lista or "No encontré fotos en el celu."
        ids = [linea.split()[0] for linea in lista.splitlines() if linea.strip()]
        return f"Bajé {len(ids)} al PC:\n" + self.comando("photos", celu, "get", *ids)

    def pantalla(self, carpeta: Path) -> str:
        """Graba 3 s de la pantalla del celu y saca el último cuadro como PNG (con ffmpeg). Devuelve la ruta."""
        celu = self.celu()
        carpeta.mkdir(parents=True, exist_ok=True)
        video, png = carpeta / "pantalla-celu.h264", carpeta / f"pantalla-celu-{time.strftime('%Y%m%d-%H%M%S')}.png"
        hecho = self._aparte("mirror", celu, video, "--seconds", 3, espera=90)
        if hecho.returncode != 0:
            salida = (hecho.stderr or hecho.stdout or "").strip()
            raise RuntimeError(traducir(salida.splitlines()[-1] if salida else "no llegó video del celu"))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "h264", "-i", str(video), "-update", "1", str(png)],
                       capture_output=True, timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
        video.unlink(missing_ok=True)
        if not png.exists():
            raise RuntimeError("llegó el video de la pantalla pero ffmpeg no pudo sacar la imagen")
        return str(png)

    def emparejar(self) -> str:
        if not self.cli.exists():
            raise NoDisponible(SIN_CLI)
        self.dispositivo = ""
        self._pareo = self._aparte("pair", ventana=True)
        return ("Abrí una ventana con un QR. En el celu: app NectarLink › Agregar PC (o el escáner QR) y escanéalo; "
                f"también puedes elegir «{self.nombre}» en la lista de PCs cercanos y confirmar el código de 6 dígitos. "
                "Cuando diga «Paired», cierra la ventana y pídeme lo que quieras del celu.")
