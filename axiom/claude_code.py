"""Claude Code visto desde AXIOM: qué hace cada sesión, avisarte cuando termina o pide permiso, y escribirle.

  Ganchos de Claude Code (tools/claude_hook.py, instalados en ~/.claude/settings.json)
    -> data/claude_code/eventos.jsonl -> ClaudeCode.revisar() (hilo propio, cada 1 s)
    -> estado por sesión: trabajando / esperando permiso / lista
    -> aviso por Telegram (con botones Sí / No / Pantalla) o burbuja en el HUD

Escribirle: axiom/terminal.py mete el texto y el Enter directo en la consola de esa sesión (sin foco: anda con la
ventana minimizada o el PC bloqueado). El progreso sale del transcript de la sesión (lo último que hizo: edita x,
ejecuta y…), no de más ganchos: cada gancho demora a Claude.

Cuándo avisa por Telegram (claude_code.avisar):
  auto     -> si el pedido llegó por Telegram, si el modo centinela está activo o si llevas
              claude_code.ausente_min sin tocar teclado ni mouse; si estás al frente, solo la burbuja del HUD
  siempre / nunca
Instalar o quitar los ganchos: python -m axiom.claude_code instalar | desinstalar | estado"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

from axiom import carpetas, terminal
from axiom.herramientas import herramienta
from axiom.rapido import CARPETAS, plano
from axiom.secretos import ocultar

RAIZ = Path(__file__).resolve().parents[1]
EVENTOS = RAIZ / "data" / "claude_code" / "eventos.jsonl"
GANCHO = RAIZ / "tools" / "claude_hook.py"
AJUSTES_CLAUDE = Path.home() / ".claude" / "settings.json"
EVENTOS_GANCHO = ("SessionStart", "UserPromptSubmit", "Notification", "Stop", "SessionEnd")
LEER_COLA = 400_000  # bytes del final del transcript que se leen para el progreso (hay líneas de varios MB)
ESCRITO_VALE_S = 30  # un pedido que entra antes de esto después de escribirlo AXIOM, lo escribió AXIOM
LARGO_REMOTO = 3500  # Telegram corta en 4096
_MARCA_TAREA = {"completed": "✔", "in_progress": "▶"}
_SIN_PANTALLA = re.compile(r"stream-json|(?:^|\s)(?:-p|--print)(?:\s|$)")
PENDIENTE_VALE_S = 600  # «¿en cuál sesión?» se puede contestar durante 10 min
ESPERA_ABRIR_S = 45  # lo que se espera a que una sesión nueva quede lista
PROYECTOS = ["~/Desktop", "~/Documents"]  # dónde buscar «abre Claude Code en ventas»


class SinElegir(ValueError):
    """No se sabe a qué sesión: hay varias (opciones = sus ids, en el orden de la lista) o ninguna (opciones = [])."""

    def __init__(self, mensaje: str, opciones: list[str]):
        super().__init__(mensaje)
        self.opciones = opciones


@dataclass
class Pendiente:
    """Un pedido para Claude esperando que digas a qué sesión va."""
    texto: str
    via: str
    enter: bool
    opciones: list
    hora: float


def teclas_para_confiar(pantalla: str) -> list[str]:
    """La pregunta de confianza viene marcada en «No, exit» (Enter cerraba la sesión, visto): se baja a «Yes»."""
    marcada = re.search(r"(?m)^\s*[>❯]\s*(.+)$", pantalla.lower())
    return ["enter"] if marcada and "yes" in marcada.group(1) else ["abajo", "enter"]


def ejecutable_claude() -> str | None:
    instalado = Path.home() / ".local" / "bin" / "claude.exe"
    return shutil.which("claude") or (str(instalado) if instalado.exists() else None)


def escribir_ajustes_ganchos() -> Path:
    """Los ganchos de AXIOM en un archivo aparte, para `claude --settings` (sesiones que abre AXIOM sin los globales)."""
    ruta = EVENTOS.parent / "ganchos.json"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(json.dumps({"hooks": {e: [{"hooks": [gancho()]}] for e in EVENTOS_GANCHO}}), encoding="utf-8")
    return ruta


def carpetas_recientes(raiz: Path = Path.home() / ".claude" / "projects", cuantas: int = 80) -> list[Path]:
    """Las carpetas donde ya usaste Claude Code (sale del «cwd» de cada proyecto), las más recientes primero."""
    try:
        proyectos = sorted((p for p in raiz.iterdir() if p.is_dir()), key=lambda p: -p.stat().st_mtime)[:cuantas]
    except OSError:
        return []
    vistas = []
    for proyecto in proyectos:
        try:
            transcript = max(proyecto.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)
            with open(transcript, encoding="utf-8", errors="replace") as f:
                for _, linea in zip(range(40), f):
                    m = re.search(r'"cwd":"((?:[^"\\]|\\.)*)"', linea)
                    if m:
                        ruta = Path(json.loads(f'"{m.group(1)}"'))
                        if ruta.is_dir():
                            vistas.append(ruta)
                        break
        except (OSError, ValueError):
            continue
    return vistas


def subcarpetas(raices: list[Path], niveles: int = 2) -> list[Path]:
    salida, nivel = [], [r for r in raices if r.is_dir()]
    for _ in range(niveles):
        siguiente = []
        for carpeta in nivel:
            try:
                siguiente += [Path(e.path) for e in os.scandir(carpeta) if e.is_dir() and not e.name.startswith(".")]
            except OSError:
                continue
        salida += siguiente
        nivel = siguiente
    return salida


# ---------- ganchos en ~/.claude/settings.json ----------

def gancho() -> dict:
    """command + args: Claude Code lo ejecuta sin pasar por un shell. En este PC no hay Git Bash y los ganchos
    van por PowerShell, donde «"python" "script"» entre comillas no se puede leer (visto)."""
    python = RAIZ / ".venv" / "Scripts" / "python.exe"
    return {"type": "command", "command": (python if python.exists() else Path(sys.executable)).as_posix(),
            "args": [GANCHO.as_posix()], "timeout": 10}


def _es_nuestro(grupo: dict) -> bool:
    return any("claude_hook.py" in f"{h.get('command', '')} {h.get('args', '')}" for h in grupo.get("hooks", []))


def _leer_ajustes(ruta: Path) -> dict:
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else {}


def _guardar_ajustes(ruta: Path, ajustes: dict) -> None:
    respaldo = ruta.with_name(ruta.name + ".antes-de-axiom")
    if ruta.exists() and not respaldo.exists():
        shutil.copy2(ruta, respaldo)  # el original, una sola vez: lo que tenías antes de AXIOM
    temporal = ruta.with_name(ruta.name + ".axiom-tmp")
    temporal.write_text(json.dumps(ajustes, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporal.replace(ruta)  # de una vez: Claude Code nunca lee un archivo a medio escribir


def ganchos_instalados(ruta: Path = AJUSTES_CLAUDE) -> bool:
    try:
        hooks = _leer_ajustes(ruta).get("hooks", {})
    except (OSError, ValueError):
        return False
    return all(any(_es_nuestro(g) for g in hooks.get(e, [])) for e in EVENTOS_GANCHO)


def instalar_ganchos(ruta: Path = AJUSTES_CLAUDE) -> str:
    """Agrega (o renueva) los ganchos de AXIOM sin tocar los demás. Rige para las sesiones que se abran después."""
    ajustes = _leer_ajustes(ruta)
    hooks = ajustes.setdefault("hooks", {})
    for evento in EVENTOS_GANCHO:
        grupos = [g for g in hooks.get(evento, []) if not _es_nuestro(g)]
        grupos.append({"hooks": [gancho()]})
        hooks[evento] = grupos
    ruta.parent.mkdir(parents=True, exist_ok=True)
    _guardar_ajustes(ruta, ajustes)
    return f"Ganchos de AXIOM instalados en {ruta}. Valen para las sesiones de Claude Code que abras desde ahora."


def desinstalar_ganchos(ruta: Path = AJUSTES_CLAUDE) -> str:
    ajustes = _leer_ajustes(ruta)
    hooks = ajustes.get("hooks", {})
    for evento in list(hooks):
        hooks[evento] = [g for g in hooks[evento] if not _es_nuestro(g)]
        if not hooks[evento]:
            del hooks[evento]
    _guardar_ajustes(ruta, ajustes)
    return "Ganchos de AXIOM quitados de Claude Code."


# ---------- procesos y transcript ----------

def procesos_claude() -> dict[int, str]:
    """{pid: carpeta} de las sesiones de Claude Code abiertas en una terminal (no la app de escritorio, que también
    se llama claude.exe, ni los claude que corre otro claude)."""
    import psutil

    encontrados = {}
    for p in psutil.process_iter(["pid", "name", "exe", "cmdline"]):
        try:
            nombre, exe = (p.info["name"] or "").lower(), (p.info["exe"] or "").lower()
            linea = " ".join(p.info["cmdline"] or [])
            if not (nombre == "claude.exe" and "windowsapps" not in exe and "--type=" not in linea
                    or nombre == "node.exe" and "claude-code" in linea):
                continue
            if _SIN_PANTALLA.search(linea):  # el cerebro «claude» de AXIOM (Agent SDK) o un claude -p: no hay dónde escribir
                continue
            padre = p.parent()
            if padre is not None and padre.name().lower() in ("claude.exe", "node.exe"):
                continue
            encontrados[p.info["pid"]] = p.cwd()
        except (psutil.Error, OSError):
            pass
    return encontrados


def _inicio_proceso(pid: int) -> float:
    import psutil

    try:
        return psutil.Process(pid).create_time()
    except psutil.Error:
        return 0.0


def _vivo(pid: int | None) -> bool:
    if not pid:
        return False
    import psutil

    return psutil.pid_exists(pid)


def _corto(texto: str, largo: int) -> str:
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= largo else texto[:largo - 1] + "…"


def describir(nombre: str, entrada: dict) -> str:
    """Una herramienta de Claude en palabras: «edita app.py», «ejecuta: pytest -q»."""
    entrada = entrada if isinstance(entrada, dict) else {}
    archivo = Path(str(entrada.get("file_path") or entrada.get("notebook_path") or "")).name
    verbos = {"Edit": "edita", "MultiEdit": "edita", "Write": "escribe", "Read": "lee", "NotebookEdit": "edita"}
    if nombre in verbos:
        return f"{verbos[nombre]} {archivo}"
    if nombre in ("Bash", "PowerShell"):
        return "ejecuta: " + _corto(entrada.get("description") or entrada.get("command", ""), 70)
    if nombre in ("Grep", "Glob"):
        return "busca " + _corto(entrada.get("pattern", ""), 50)
    if nombre in ("Agent", "Task"):
        return "subagente: " + _corto(entrada.get("description", ""), 60)
    if nombre == "WebSearch":
        return "busca en la web: " + _corto(entrada.get("query", ""), 60)
    if nombre == "WebFetch":
        return "lee " + _corto(entrada.get("url", ""), 60)
    if nombre == "TodoWrite":
        return "actualiza su lista de tareas"
    return nombre.split("__")[-1] if nombre.startswith("mcp__") else nombre


def _hora(marca) -> float:
    try:
        return datetime.fromisoformat(str(marca).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def leer_transcript(ruta: str, desde: float = 0.0) -> dict:
    """De lo que Claude hizo desde `desde`: acciones (últimas primero al final), su último texto, el título de la sesión
    y la lista de tareas (TodoWrite) si la usa."""
    resultado = {"acciones": [], "texto": "", "titulo": "", "tareas": [], "modificado": 0.0, "error": ""}
    try:
        archivo = Path(ruta)
        resultado["modificado"] = archivo.stat().st_mtime
        with open(archivo, "rb") as f:
            f.seek(max(0, archivo.stat().st_size - LEER_COLA))
            crudo = f.read()
    except OSError:
        return resultado
    lineas = crudo.split(b"\n")[1:] if len(crudo) >= LEER_COLA else crudo.split(b"\n")  # la 1.ª puede venir cortada
    for linea in lineas:
        try:
            d = json.loads(linea)
        except ValueError:
            continue
        if d.get("type") == "ai-title":
            resultado["titulo"] = d.get("aiTitle", "") or resultado["titulo"]
        if d.get("type") != "assistant" or d.get("isSidechain") or _hora(d.get("timestamp")) < desde:
            continue
        bloques = [b for b in (d.get("message") or {}).get("content") or [] if isinstance(b, dict)]
        if d.get("isApiErrorMessage"):  # «API Error: …», «You've hit your session limit · resets 1:30pm»
            resultado["error"] = " ".join(b.get("text", "") for b in bloques).strip() or str(d.get("error") or "error")
            continue
        resultado["error"] = ""  # Claude siguió después del error: ya no cuenta
        for bloque in bloques:
            if bloque.get("type") == "text" and bloque.get("text", "").strip():
                resultado["texto"] = bloque["text"].strip()
            elif bloque.get("type") == "tool_use":
                resultado["acciones"].append(describir(bloque.get("name", ""), bloque.get("input") or {}))
                if bloque.get("name") == "TodoWrite":
                    resultado["tareas"] = (bloque.get("input") or {}).get("todos") or []
    return resultado


def duracion(segundos: float) -> str:
    segundos = int(max(0, segundos))
    if segundos < 60:
        return f"{segundos} s"
    if segundos < 3600:
        return f"{segundos // 60} min {segundos % 60:02d} s" if segundos < 600 else f"{segundos // 60} min"
    return f"{segundos // 3600} h {segundos % 3600 // 60:02d} min"


# ---------- frases ----------

_PARA_CLAUDE = re.compile(r"^\W*(?:(?:oye|ey|ok)\W+)?(?:(?:axi|aksi|axiom|axion)\W+)?(?:por\s+favor\W+)?"
                          r"(?:dile|pidele|escribele|mandale|pasale|ordenale|encargale)\s+a\s+claude(?:\s+code)?"
                          r"(?:\s+que)?\s+(?P<t>.+)$|^\W*claude\s+code\s*[:,]\s*(?P<t2>.+)$", re.I | re.S)
_ESTADO = re.compile(r"^\W*(?:(?:axi|axiom)\W+)?(?:que\s+(?:esta\s+haciendo|hace)|como\s+va|en\s+que\s+va|"
                     r"(?:ya\s+)?termino)\s+claude(?:\s+code)?\W*$|^\W*(?:estado|progreso)\s+de\s+claude(?:\s+code)?\W*$", re.I)
_PANTALLA = re.compile(r"^\W*(?:(?:axi|axiom)\W+)?(?:que\s+(?:dice|hay\s+en|sale\s+en)|muestrame|lee(?:me)?)\s+"
                       r"(?:la\s+(?:pantalla|consola)\s+de\s+)?claude\s+code\W*$", re.I)
# «abre una sesión nueva de Claude Code en ventas y dile que haga…». «abre claude» a secas sigue abriendo claude.ai.
_ABRIR_CLAUDE = re.compile(
    r"^\W*(?:(?:oye|ey|ok)\W+)?(?:(?:axi|aksi|axiom|axion)\W+)?(?:por\s+favor\W+)?"
    r"(?:abre(?:me)?|inicia|lanza|crea|empieza|levanta|arranca)\s+(?:una?\s+|otra\s+)?(?:nueva\s+)?"
    r"(?P<tipo>(?:sesion|pestana|ventana|instancia|terminal|consola)\s+(?:nueva\s+)?(?:de\s+|con\s+)?)?"
    r"claude(?P<code>\s+code)?(?:\s+nuev[oa])?"
    r"(?:\s+en\s+(?:la\s+carpeta\s+(?:de\s+)?|el\s+proyecto\s+(?:de\s+)?)?(?P<c>.+?))?"
    r"(?:\s*,?\s*(?:y\s+)?(?:dile|pidele|escribele|mandale|pasale)(?:\s+que)?\s+(?P<t>.+))?\W*$", re.I | re.S)


def _original(texto: str, m: re.Match, grupo: str) -> str:
    """El grupo con tildes y mayúsculas como lo dijiste (plano() cambia letra por letra: las posiciones calzan)."""
    return texto[m.start(grupo):m.end(grupo)].strip(" .,;:!?¿¡") if m.group(grupo) is not None else ""


def pedido_para_claude(texto: str) -> tuple[str, dict] | None:
    """La herramienta y sus argumentos: «dile a Claude que corra los tests» -> escribir_en_claude_code;
    «abre Claude Code en ventas y dile que…» -> abrir_claude_code; «qué está haciendo Claude» -> estado_claude_code;
    «qué dice Claude Code» -> ver_claude_code. Sin límite de palabras: el pedido para Claude puede ser largo."""
    base = plano(texto or "")
    m = _ABRIR_CLAUDE.match(base)
    if m and (m.group("tipo") or m.group("code")):
        return "abrir_claude_code", {"carpeta": _original(texto, m, "c"), "pedido": _original(texto, m, "t")}
    m = _PARA_CLAUDE.match(base)
    if m:
        return "escribir_en_claude_code", {"texto": _original(texto, m, "t" if m.group("t") is not None else "t2")}
    if _ESTADO.match(base):
        return "estado_claude_code", {}
    if _PANTALLA.match(base):
        return "ver_claude_code", {}
    return None


_NUMERO_SOLO = re.compile(r"^\W*(?:(?:la|el|opcion|numero|nro|sesion)\s+)?(?P<n>\d{1,3}|uno|una|dos|tres|cuatro|cinco|"
                          r"seis|siete|ocho|nueve|diez|primera|segunda|tercera|cuarta|quinta)\W*$")
_EN_PALABRAS = {"uno": 1, "una": 1, "primera": 1, "dos": 2, "segunda": 2, "tres": 3, "tercera": 3, "cuatro": 4,
                "cuarta": 4, "cinco": 5, "quinta": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10}


def numero_solo(texto: str) -> int | None:
    """«2», «la dos», «opción 3», «la segunda» -> el número; cualquier otra cosa -> None."""
    m = _NUMERO_SOLO.match(plano(texto or "").strip())
    if not m:
        return None
    n = m.group("n")
    return int(n) if n.isdigit() else _EN_PALABRAS[n]


_NUEVA = re.compile(r"^\W*(?:si|dale|ok|okey|ya|bueno|nueva|otra|una\s+nueva|abre(?:la)?\s+(?:una\s+)?(?:nueva|otra)|"
                    r"abrela|abre\s+una|en\s+una\s+nueva)\W*$")
_NO = re.compile(r"^\W*(?:no|nada|cancela(?:lo)?|olvidalo|deja(?:lo)?|ninguna)\W*$")


# ---------- sesiones ----------

@dataclass
class Sesion:
    id: str
    cwd: str = ""
    pid: int | None = None
    transcript: str = ""
    estado: str = "lista"  # trabajando | esperando | lista
    desde: float = 0.0  # cuándo empezó el pedido en curso (o el estado)
    pedido: str = ""
    aviso: str = ""  # qué permiso espera
    respuesta: str = ""
    duracion: float = 0.0  # lo que tardó el último pedido
    via: str = ""  # quién escribió el pedido en curso: telegram | axiom | "" (tú, en la terminal)
    visto: float = 0.0
    titulo: str = ""
    error: str = ""  # el error de la API que lo dejó parado (límite de uso, sin conexión…), ya avisado

    @property
    def nombre(self) -> str:
        return Path(self.cwd).name or self.cwd or "sesión"


class ClaudeCode:
    def __init__(self, bus=None, ajustes=lambda: {}, avisar=None, origen=lambda: "local", decir=None, frase=None,
                 eventos: Path = EVENTOS, procesos=procesos_claude, inactivo=None, ganchos=ganchos_instalados,
                 ventana=terminal.ventana):
        """avisar(texto, botones, frase, ventana) -> ids de los mensajes de Telegram (axiom.avisos.Avisos.mandar: con
        captura de pantalla). botones = [[(texto, dato)]].
        decir(texto): lo dice AXIOM en voz alta (cuando el pedido se lo diste a AXIOM por voz).
        frase(categoria, **datos): la frase de AXIOM que encabeza el aviso (config/frases.yaml, según el modo)."""
        if inactivo is None:
            from axiom.bienestar import segundos_inactivo as inactivo
        self.bus, self.ajustes, self._avisar, self._origen, self._decir = bus, ajustes, avisar, origen, decir
        self._frase, self._ventana = frase or (lambda _c, **_d: ""), ventana
        self._revisado_errores = 0.0
        self.eventos, self._procesos, self._inactivo, self._ganchos = Path(eventos), procesos, inactivo, ganchos
        self.sesiones: dict[str, Sesion] = {}
        self.actual: str | None = None  # la elegida con /usar (o la que abrió AXIOM)
        self.pendiente: Pendiente | None = None  # «¿en cuál sesión?» esperando tu respuesta
        self.centinela = lambda: False  # la app lo cambia por «el modo centinela está activo»
        self.observadores: list = []  # (evento, sesión) en cada aviso: termino | permiso | error (el dueto, axiom/dueto.py)
        self.vigiladas: set[str] = set()  # «avísame cuando Claude termine»: su próximo aviso va a Telegram (vigilar)
        self._escrito: dict[int, tuple[float, str]] = {}  # pid -> (cuándo, via) de lo último que escribió AXIOM
        self._mensajes: dict[int, str] = {}  # id de mensaje de Telegram -> sesión (responderle = escribirle a esa)
        self._pos: int | None = None
        self._inicio = time.time()
        self._candado = threading.RLock()
        self._parar = threading.Event()

    # ---------- eventos de los ganchos ----------

    def iniciar(self) -> None:
        threading.Thread(target=self._bucle, daemon=True, name="claude-code").start()

    def detener(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        while not self._parar.wait(1.0):
            try:
                self.revisar()
                if time.monotonic() - self._revisado_errores >= 10:
                    self._revisado_errores = time.monotonic()
                    self.revisar_errores()
            except Exception as e:  # un evento raro no apaga la vigilancia
                if self.bus:
                    self.bus.emitir("error", texto=f"Claude Code: {e}")

    def revisar_errores(self) -> None:
        """Un error de la API (límite de uso, sin internet) deja a Claude parado sin que llegue el Stop: se ve en el
        transcript de las sesiones que estaban trabajando."""
        with self._candado:
            trabajando = [s for s in self.sesiones.values() if s.estado == "trabajando" and s.transcript]
        for s in trabajando:
            error = leer_transcript(s.transcript, s.desde)["error"]
            if error and error != s.error:
                with self._candado:
                    s.estado, s.error, s.duracion = "lista", error, time.time() - s.desde
                self._avisar_error(s)
                s.via = ""

    def revisar(self) -> None:
        """Lee los eventos nuevos. La primera vez repasa los últimos para saber en qué está cada sesión abierta,
        sin avisar de lo que pasó antes de que AXIOM arrancara."""
        try:
            tam = self.eventos.stat().st_size
        except OSError:
            return
        if self._pos is None or tam < self._pos:  # recién arrancado, o el gancho rotó el archivo
            self._pos = max(0, tam - 200_000) if self._pos is None else 0
        if tam == self._pos:
            return
        with open(self.eventos, "rb") as f:
            f.seek(self._pos)
            crudo = f.read()
        fin = crudo.rfind(b"\n") + 1  # una línea a medio escribir queda para la próxima vuelta
        self._pos += fin
        for linea in crudo[:fin].splitlines():
            try:
                self.evento(json.loads(linea))
            except ValueError:
                continue

    def evento(self, e: dict) -> None:
        """Aplica el evento y, si toca, avisa: el aviso (captura + Telegram, varios segundos) va fuera del candado
        para no frenar a /claude ni al panel mientras tanto."""
        aviso = self._aplicar(e)
        if aviso is not None:
            aviso[0](aviso[1])
            evento = {self._avisar_termino: "termino", self._avisar_permiso: "permiso"}.get(aviso[0], "error")
            for observar in self.observadores:
                observar(evento, aviso[1])
            if aviso[0] != self._avisar_permiso:
                aviso[1].via = ""  # el pedido terminó: el próximo es tuyo hasta que AXIOM escriba otro
                self.vigiladas.discard(aviso[1].id)  # ya se avisó lo que pediste vigilar

    def _aplicar(self, e: dict):
        sid = e.get("session_id")
        if not sid:
            return None
        nombre, hora, antiguo = e.get("hook_event_name", ""), float(e.get("hora") or time.time()), \
            float(e.get("hora") or 0) < self._inicio
        with self._candado:
            s = self.sesiones.get(sid) or Sesion(sid)
            self.sesiones[sid] = s
            s.cwd = e.get("cwd") or s.cwd
            s.pid = e.get("pid") or s.pid
            s.transcript = e.get("transcript_path") or s.transcript
            s.visto = hora
            if nombre == "SessionEnd":
                self.sesiones.pop(sid, None)
                return None
            if nombre == "SessionStart":
                s.estado, s.desde = "lista", hora
                return None
            if nombre == "UserPromptSubmit":
                escrito = self._escrito.pop(s.pid, None) if s.pid else None
                s.via = escrito[1] if escrito and hora - escrito[0] < ESCRITO_VALE_S else ""
                s.estado, s.desde, s.pedido, s.aviso, s.error = "trabajando", hora, e.get("prompt", ""), "", ""
                return None
            if nombre == "Notification":
                if e.get("notification_type") == "idle_prompt" or "waiting for your input" in e.get("message", ""):
                    return None  # «Claude espera tu mensaje»: ya se avisó con el Stop
                s.estado, s.aviso = "esperando", e.get("message", "Claude necesita tu permiso")
                return None if antiguo else (self._avisar_permiso, s)
            if nombre == "Stop":
                ya_avisado = s.error and s.estado == "lista"
                s.estado, s.aviso = "lista", ""
                s.duracion = hora - s.desde if s.desde else 0.0
                datos = leer_transcript(s.transcript, s.desde)
                s.respuesta = e.get("last_assistant_message") or datos["texto"]
                s.titulo = datos["titulo"] or s.titulo  # el tema (título de su ventana): elegir() también busca por él
                if antiguo or ya_avisado:
                    s.via = ""
                    return None
                if datos["error"]:
                    s.error = datos["error"]
                    return self._avisar_error, s
                return self._avisar_termino, s
        return None

    # ---------- avisos ----------

    def _remoto(self, s: Sesion) -> bool:
        return s.via == "telegram"

    def _por_telegram(self, s: Sesion) -> bool:
        modo = str(self.ajustes().get("avisar", "auto")).lower()
        if self._remoto(s) or s.id in self.vigiladas or modo == "siempre":
            return True
        if modo == "nunca":
            return False
        ausente = float(self.ajustes().get("ausente_min", 3)) * 60
        return self.centinela() or self._inactivo() >= ausente

    def _mandar(self, s: Sesion, texto: str, botones=None, categoria: str = "", **datos) -> None:
        """Al Telegram, con la captura del monitor donde está Claude y la frase de AXIOM. Responder a cualquiera de los
        mensajes que salen = escribirle a esa sesión."""
        if self._avisar is None:
            return
        frase = self._frase(categoria, sesion=s.nombre, **datos) if categoria else ""
        ventana = self._ventana(s.pid) if s.pid else None
        # ocultar(): una clave que salió en pantalla no viaja al teléfono
        for mensaje in self._avisar(ocultar(texto), botones, frase, ventana) or []:
            self._mensajes[mensaje] = s.id
        while len(self._mensajes) > 100:
            self._mensajes.pop(next(iter(self._mensajes)))

    def texto_termino(self, s: Sesion, largo: int) -> str:
        partes = [f"✅ Claude Code terminó · {s.nombre} · {duracion(s.duracion)}"]
        if s.pedido:
            partes.append("📝 " + _corto(s.pedido, 200))
        if s.respuesta:
            respuesta = s.respuesta.strip()
            partes.append("\n" + (respuesta if len(respuesta) <= largo else respuesta[:largo] + "…\n(sigue: /ver)"))
        return "\n".join(partes)

    def _avisar_termino(self, s: Sesion) -> None:
        if self.bus:
            self.bus.emitir("claude_code", evento="termino", sesion=s.nombre, duracion=duracion(s.duracion),
                            texto=_corto(s.respuesta, 300))
        if s.via == "axiom" and self._decir:  # se lo pediste a AXIOM por voz: te avisa igual
            self._decir(f"Claude terminó en {s.nombre}.")
        if self._por_telegram(s):
            largo = LARGO_REMOTO if self._remoto(s) else int(self.ajustes().get("largo_respuesta", 1500))
            self._mandar(s, self.texto_termino(s, largo) + "\n\n↩️ Responde a este mensaje para seguir con Claude.",
                         [[("👀 Pantalla", f"cc:ver:{s.id}"), ("📋 Progreso", f"cc:prog:{s.id}")]],
                         "aviso_claude_termino", tiempo=duracion(s.duracion))

    def _avisar_permiso(self, s: Sesion) -> None:
        if self.bus:
            self.bus.emitir("claude_code", evento="permiso", sesion=s.nombre, texto=s.aviso)
        if not self._por_telegram(s):
            return
        pantalla = ""
        if s.pid:
            try:
                pantalla = "\n\n" + terminal.leer(s.pid, 18)
            except (OSError, ValueError):
                pass
        self._mandar(s, f"⚠️ Claude Code pide permiso · {s.nombre}\n{s.aviso}{pantalla}",
                     [[("✅ Sí", f"cc:si:{s.id}"), ("❌ No", f"cc:no:{s.id}"), ("👀 Pantalla", f"cc:ver:{s.id}")]],
                     "aviso_claude_permiso", permiso=s.aviso)

    def _avisar_error(self, s: Sesion) -> None:
        if self.bus:
            self.bus.emitir("claude_code", evento="error", sesion=s.nombre, texto=s.error)
        if self._por_telegram(s):
            self._mandar(s, f"❌ Claude Code se detuvo por un error · {s.nombre} · {duracion(s.duracion)}\n{s.error}"
                         + (f"\n📝 {_corto(s.pedido, 200)}" if s.pedido else "")
                         + "\n\n↩️ Responde a este mensaje para pedirle que siga (por ejemplo: «sigue»).",
                         [[("👀 Pantalla", f"cc:ver:{s.id}"), ("📋 Progreso", f"cc:prog:{s.id}")]],
                         "aviso_claude_error", error=_corto(s.error, 120))

    # ---------- consultas ----------

    def vivas(self) -> list[Sesion]:
        """Las sesiones abiertas: las que avisan por gancho y las que se abrieron antes de instalarlos (sin datos)."""
        procesos = self._procesos()
        with self._candado:
            for sid, s in list(self.sesiones.items()):
                if s.pid and s.pid not in procesos and not _vivo(s.pid):
                    del self.sesiones[sid]  # se cerró sin SessionEnd (ventana cerrada con la X)
            conocidos = {s.pid for s in self.sesiones.values()}
            sueltas = [Sesion(f"pid{pid}", cwd=cwd, pid=pid, estado="?", desde=_inicio_proceso(pid))
                       for pid, cwd in procesos.items() if pid not in conocidos]
            return sorted(self.sesiones.values(), key=lambda s: -s.visto) + sueltas

    def vigilar(self, cual: str = "") -> str:
        """«Vigila la sesión de Claude y avísame»: el próximo aviso de esa sesión (terminó, error o permiso) va a
        Telegram aunque estés frente al PC. Antes el modo vigía buscaba una carpeta o un programa llamado «Claude
        Code», no lo encontraba y AXIOM decía que no había sesión (29-31/10). SinElegir si no se sabe cuál."""
        s = self.elegir(cual)
        if s.estado == "?":
            return f"La sesión {s.nombre} no tiene los ganchos de AXIOM: no sé cuándo termina (instálalos en Configuración > Claude Code)."
        with self._candado:
            self.vigiladas.add(s.id)
        ahora = ("" if s.estado != "lista" else
                 " Ahora está lista: si dejó algo corriendo en su terminal (una descarga, unas pruebas), Claude vuelve "
                 "a avisar cuando eso termine.")
        return f"Vigilo Claude Code en {s.nombre} ({self.linea(s)}): te aviso por Telegram cuando termine.{ahora}"

    def sesion_de_mensaje(self, mensaje_id: int) -> str | None:
        return self._mensajes.get(mensaje_id)

    def elegir(self, cual: str = "") -> Sesion:
        """Por número de /claude, por id, por nombre de carpeta o título; si no, la elegida con /usar (o la que abrió
        AXIOM) o la más reciente con consola. SinElegir (con las opciones) si no se puede saber."""
        vivas = self.vivas()
        if not vivas:
            raise SinElegir("No hay ninguna sesión de Claude Code abierta.", [])
        cual = (cual or "").strip()
        if cual:
            if cual.isdigit() and 1 <= int(cual) <= len(vivas):
                return vivas[int(cual) - 1]
            for s in vivas:
                if cual in (s.id, f"pid{s.pid}") or plano(cual) in (plano(s.nombre), plano(s.titulo)) or \
                        len(cual) >= 3 and plano(cual) in plano(f"{s.nombre} {s.titulo} {s.cwd}"):
                    return s
            raise SinElegir(f"No encontré la sesión «{cual}».\n" + self.lista(vivas), [s.id for s in vivas])
        for s in vivas:
            if self.actual in (s.id, f"pid{s.pid}"):
                return s
        con_consola = [s for s in vivas if s.pid]
        if len(con_consola) == 1 or con_consola and con_consola[0].visto:
            return con_consola[0]
        raise SinElegir("Hay varias sesiones de Claude Code abiertas. ¿En cuál?\n" + self.lista(vivas),
                        [s.id for s in vivas])

    def linea(self, s: Sesion, ahora: float | None = None) -> str:
        ahora = ahora or time.time()
        if s.estado == "?":  # la hora distingue dos sesiones de la misma carpeta
            abierta = f" · abierta {datetime.fromtimestamp(s.desde):%d/%m %H:%M}" if s.desde else ""
            return f"❔ {s.nombre}{abierta} · sin ganchos (puedo escribirle, pero no sé cuándo termina)"
        if s.estado == "trabajando":
            hecho = leer_transcript(s.transcript, s.desde)["acciones"] if s.transcript else []
            return f"⏳ {s.nombre} · trabajando {duracion(ahora - s.desde)}" + (f" · {hecho[-1]}" if hecho else "")
        if s.estado == "esperando":
            if s.transcript and leer_transcript(s.transcript)["modificado"] > s.visto + 3:
                return f"⏳ {s.nombre} · trabajando {duracion(ahora - s.desde)} (ya respondiste el permiso)"
            return f"⚠️ {s.nombre} · espera tu permiso: {_corto(s.aviso, 80)}"
        if s.error:
            return f"❌ {s.nombre} · se detuvo por un error: {_corto(s.error, 90)}"
        hace = f" hace {duracion(ahora - s.visto)}" if s.visto else ""
        return f"💤 {s.nombre} · lista (terminó{hace}, tardó {duracion(s.duracion)})" if s.duracion else f"💤 {s.nombre} · lista"

    def lista(self, vivas: list[Sesion] | None = None) -> str:
        vivas = self.vivas() if vivas is None else vivas
        if not vivas:
            return "No hay sesiones de Claude Code abiertas."
        marca = lambda s: " ◀" if s.id == self.actual else ""  # noqa: E731
        return "\n".join(f"{i}. {self.linea(s)}{marca(s)}" for i, s in enumerate(vivas, 1))

    def progreso(self, s: Sesion, cuantas: int = 8) -> str:
        datos = leer_transcript(s.transcript, s.desde) if s.transcript else {}
        partes = [self.linea(s)]
        if datos.get("titulo"):
            partes.append(f"Tema: {datos['titulo']}")
        if s.pedido:
            partes.append("📝 " + _corto(s.pedido, 300))
        tareas = datos.get("tareas") or []
        if tareas:
            hechas = sum(t.get("status") == "completed" for t in tareas)
            partes.append(f"Tareas {hechas}/{len(tareas)}:")
            partes += [f"{_MARCA_TAREA.get(t.get('status'), '·')} {_corto(t.get('content', ''), 80)}" for t in tareas[:12]]
        acciones = datos.get("acciones") or []
        if acciones:
            partes.append(f"Últimas acciones ({len(acciones)} en este pedido):")
            partes += [f"• {a}" for a in acciones[-cuantas:]]
        return "\n".join(partes)

    def pantalla(self, cual: str = "", lineas: int = 30) -> str:
        s = self.elegir(cual)
        if not s.pid:
            raise ValueError(f"La sesión {s.nombre} no tiene consola (¿es de la app de escritorio?).")
        return ocultar(terminal.leer(s.pid, lineas)) or "(la pantalla está en blanco)"

    # ---------- escribirle ----------

    def escribir(self, texto: str, cual: str = "", via: str = "axiom", enter: bool = True) -> str:
        """Si no se sabe a qué sesión, queda la pregunta pendiente: tu próximo mensaje («2», «la dos», «nueva», «no»)
        la contesta (resolver_pendiente) en vez de ir al cerebro."""
        texto = (texto or "").strip()
        if not texto:
            raise ValueError("¿Qué le escribo a Claude?")
        try:
            s = self.elegir(cual)
        except SinElegir as e:
            self.pendiente = Pendiente(texto, via, enter, e.opciones, time.time())
            pista = (f"Responde con el número (1 a {len(e.opciones)}), «nueva» para abrir otra sesión o «no»."
                     if e.opciones else "¿Abro una sesión nueva para eso? Responde «sí» o «no».")
            raise SinElegir(f"{e}\n\n{pista}", e.opciones) from None
        if not s.pid:
            raise ValueError(f"La sesión {s.nombre} no tiene consola (¿es de la app de escritorio?).")
        if s.estado == "esperando" and "ya respondiste" not in self.linea(s):
            raise ValueError(f"Claude ({s.nombre}) está esperando que respondas un permiso: {s.aviso}. "
                             "Respóndele primero (Sí / No, o /tecla).")
        terminal.escribir(s.pid, texto, enter)
        if enter:
            self._escrito[s.pid] = (time.time(), via)
        ocupado = s.estado == "trabajando"
        return (f"Listo, se lo escribí a Claude Code en {s.nombre}."
                + (" Estaba trabajando: lo toma apenas termine lo que está haciendo." if ocupado else "")
                + (" Ojo: esa sesión se abrió sin los ganchos de AXIOM, así que no sabré cuándo termina "
                   "(ábrela con /nueva o instala los ganchos)." if s.estado == "?" else ""))

    def resolver_pendiente(self, texto: str) -> str | None:
        """Tu respuesta a «¿en cuál sesión?»: un número, el nombre de la carpeta, «nueva» o «no». None = no era una
        respuesta a eso (la pregunta se descarta y el mensaje sigue su camino normal)."""
        p, self.pendiente = self.pendiente, None
        if p is None or time.time() - p.hora > PENDIENTE_VALE_S:
            return None
        base = plano(texto or "").strip()
        if _NO.match(base):
            return "Ok, no le escribo nada a Claude."
        if _NUEVA.match(base) and (not p.opciones or not base.startswith(("si", "ok", "ya", "dale", "bueno"))):
            return self.abrir("", p.texto, p.via)
        n = numero_solo(texto)
        if n is not None:
            if not 1 <= n <= len(p.opciones):
                self.pendiente = p  # sigue pendiente: era un número, pero fuera de la lista
                return f"No hay sesión {n}: elige entre 1 y {len(p.opciones)}, «nueva» o «no»."
            elegida = p.opciones[n - 1]
        else:
            elegida = next((sid for sid in p.opciones for s in self.vivas() if s.id == sid
                            and base and base in plano(f"{s.nombre} {s.titulo}")), None)
            if elegida is None:
                return None
        try:
            respuesta = self.escribir(p.texto, elegida, p.via, p.enter)
        except SinElegir:  # esa sesión se cerró mientras tanto
            self.pendiente = None
            return "Esa sesión ya no está abierta. Mándame el pedido de nuevo (o «nueva» para abrir otra)."
        self.actual = elegida
        return respuesta + " Desde ahora uso esa sesión (cámbiala con /usar)."

    # ---------- abrir una sesión nueva ----------

    def carpeta_para(self, nombre: str = "") -> Path:
        """Dónde abrir: vacío = claude_code.carpeta_nueva (Documentos/AXIOM/Encargos); una ruta; «descargas»; o el
        nombre de un proyecto donde ya usaste Claude Code o que esté en el Escritorio o Documentos."""
        nombre = (nombre or "").strip().strip('"')
        if not nombre:
            ruta = self.ajustes().get("carpeta_nueva")
            return Path(ruta).expanduser() if ruta else carpetas.carpeta("claude")
        ruta = Path(CARPETAS.get(plano(nombre), nombre)).expanduser()
        if ruta.is_dir():
            return ruta
        buscado = plano(nombre)
        raices = [Path(r).expanduser() for r in self.ajustes().get("proyectos") or PROYECTOS]
        candidatas = list(dict.fromkeys(carpetas_recientes() + subcarpetas(raices)))
        exactas = [c for c in candidatas if plano(c.name) == buscado]
        parecidas = [c for c in candidatas if buscado in plano(c.name)]
        if exactas or len(parecidas) == 1:
            return (exactas or parecidas)[0]
        if parecidas:
            raise ValueError(f"Hay varias carpetas que se llaman parecido a «{nombre}»: "
                             + ", ".join(str(c) for c in parecidas[:5]) + ". Dime la ruta completa.")
        raise ValueError(f"No encontré la carpeta «{nombre}». Dime la ruta completa, o pide la sesión sin carpeta "
                         f"(se abre en {self.carpeta_para()}).")

    def abrir(self, carpeta: str = "", pedido: str = "", via: str = "axiom", extra: list[str] | None = None) -> str:
        """Abre Claude Code en su propia ventana (independiente de AXIOM: no se cierra con él), acepta la pregunta de
        «¿confías en esta carpeta?», espera a que esté lista y, si hay pedido, se lo escribe. Queda como la sesión actual.
        extra: argumentos solo para esta sesión (el laboratorio: --permission-mode acceptEdits, porque es una copia)."""
        exe = ejecutable_claude()
        if exe is None:
            raise ValueError("No encontré Claude Code (claude.exe) en este PC.")
        ruta = self.carpeta_para(carpeta)
        ruta.mkdir(parents=True, exist_ok=True)
        argumentos = [exe, *[str(a) for a in self.ajustes().get("argumentos") or []], *(extra or [])]
        if not self._ganchos():  # sin los ganchos globales, esta sesión trae los suyos: AXIOM igual sabe cuándo termina
            argumentos += ["--settings", str(escribir_ajustes_ganchos())]
        antes = set(self._procesos())
        self._lanzar(argumentos, ruta)
        pid = self._esperar_nueva(antes, ruta)
        if pid is None:
            return f"Abrí Claude Code en {ruta}, pero no lo vi arrancar a los {ESPERA_ABRIR_S} s. Revisa la ventana."
        self.actual = f"pid{pid}"
        respuesta = f"Abrí Claude Code en {ruta}."
        if pedido:
            respuesta += " " + self.escribir(pedido, f"pid{pid}", via)
        return respuesta + " Lo que mandes con /claude o «dile a Claude que…» va a esta sesión."

    def nueva(self, texto: str = "", via: str = "telegram") -> str:
        """/nueva en Telegram: «» · «ventas» · «ventas: haz X» · «C:\\x\\y: haz X» · «haz X» (si no es una carpeta,
        es el pedido y se abre en la carpeta por defecto)."""
        texto = (texto or "").strip()
        i = texto.find(":", 2 if re.match(r"^[A-Za-z]:[\\/]", texto) else 0)  # el «:» de «C:\» no separa nada
        carpeta, pedido = (texto[:i].strip(), texto[i + 1:].strip()) if i >= 0 else (texto, "")
        if carpeta and (not pedido or len(carpeta.split()) > 2):
            try:
                self.carpeta_para(carpeta)
            except ValueError:  # no era una carpeta: todo es el pedido («responde solo con la palabra: x»)
                carpeta, pedido = "", texto
        return self.abrir(carpeta, pedido, via)

    def _sesion_de_pid(self, pid: int) -> Sesion | None:
        with self._candado:
            return next((s for s in self.sesiones.values() if s.pid == pid), None)

    def _lanzar(self, argumentos: list[str], carpeta: Path) -> None:
        """Por `start`: la sesión queda sin padre. Si fuera hija de AXIOM, salir de AXIOM la mataría (es_de_axiom)."""
        entorno = {k: v for k, v in os.environ.items() if not k.upper().startswith(("CLAUDE_CODE", "CLAUDECODE"))}
        # «Claude Code» con espacio: start toma como título solo el primer argumento con comillas (ver plugins/comfyui)
        subprocess.Popen(["cmd", "/c", "start", "Claude Code", "/D", str(carpeta), *argumentos], env=entorno,
                         creationflags=subprocess.CREATE_NO_WINDOW)

    def _esperar_nueva(self, antes: set, carpeta: Path) -> int | None:
        """El pid de la sesión nueva, ya lista para recibir un pedido (o None si no apareció)."""
        limite = time.time() + ESPERA_ABRIR_S
        pid, confiada = None, 0.0
        while time.time() < limite:
            time.sleep(1)
            if pid is None:
                nuevas = [p for p, cwd in self._procesos().items() if p not in antes
                          and Path(cwd).resolve() == carpeta.resolve()]
                pid = nuevas[0] if nuevas else None
                continue
            if self._sesion_de_pid(pid):  # llegó su SessionStart: ya está escuchando
                time.sleep(1.5)
                return pid
            try:
                pantalla = terminal.leer(pid, 40).lower()
            except OSError:
                continue
            if "trust" in pantalla:  # «Is this a project you created or one you trust?»: la abriste tú, pidiéndola
                if time.time() - confiada > 4:  # si no tomó la tecla, otra vez
                    terminal.teclas(pid, teclas_para_confiar(pantalla))
                    confiada = time.time()
            elif "────" in pantalla and re.search(r"(?m)^\s*[>❯]", pantalla):
                time.sleep(1.5)
                return pid
        return pid

    def teclas(self, nombres: list[str], cual: str = "") -> str:
        s = self.elegir(cual)
        if not s.pid:
            raise ValueError(f"La sesión {s.nombre} no tiene consola.")
        validas = [terminal.nombre_tecla(n) for n in nombres]
        if not nombres or None in validas:
            raise ValueError("Teclas válidas: " + ", ".join(terminal.TECLAS))
        terminal.teclas(s.pid, validas)
        if s.estado == "esperando":
            s.estado, s.aviso = "trabajando", ""  # respondiste el permiso: sigue trabajando hasta el próximo Stop
        return f"Tecla{'s' if len(validas) > 1 else ''} {' '.join(validas)} en {s.nombre}."

    # ---------- herramientas para los cerebros ----------

    @herramienta(riesgo="seguro")
    def estado_claude_code(self, sesion: Annotated[str, "Número, carpeta o nombre de la sesión; vacío = todas"] = "") -> str:
        """Qué está haciendo Claude Code (el programa de la terminal) en cada sesión abierta: trabajando, esperando
        permiso o listo, cuánto lleva y sus últimas acciones."""
        if not sesion:
            vivas = self.vivas()
            activas = [s for s in vivas if s.estado in ("trabajando", "esperando")]
            return "\n\n".join([self.lista(vivas)] + [self.progreso(s, 5) for s in activas[:2]])
        try:
            return self.progreso(self.elegir(sesion))
        except ValueError as e:
            return str(e)

    @herramienta(riesgo="preguntar")
    def escribir_en_claude_code(self, texto: Annotated[str, "Lo que se le escribe a Claude Code, tal cual"],
                                sesion: Annotated[str, "Número, carpeta o nombre de la sesión; vacío = la última activa"] = "",
                                enviar: Annotated[bool, "true = apretar Enter para que lo haga"] = True) -> str:
        """Escribe un pedido en la terminal de Claude Code y aprieta Enter para que trabaje (aunque la ventana esté
        minimizada). Avisa por Telegram cuando termine si el usuario está lejos."""
        try:
            return self.escribir(texto, sesion, "telegram" if self._origen() == "telegram" else "axiom", enviar)
        except SinElegir as e:  # la pregunta queda pendiente: la próxima respuesta del usuario la contesta
            return str(e)
        except (ValueError, OSError) as e:
            return f"No pude escribirle a Claude Code: {e}"

    @herramienta(riesgo="preguntar")
    def abrir_claude_code(self, carpeta: Annotated[str, "Carpeta o nombre del proyecto; vacío = la carpeta de AXIOM para Claude Code"] = "",
                          pedido: Annotated[str, "Lo primero que se le pide a Claude (opcional)"] = "") -> str:
        """Abre una sesión NUEVA de Claude Code (el programa de terminal) en su propia ventana, en esa carpeta, y si hay
        pedido se lo escribe. Úsala cuando el usuario pida abrir Claude Code, una sesión o pestaña nueva de Claude.
        Después, lo que el usuario mande a Claude va a esa sesión."""
        try:
            return self.abrir(carpeta, pedido, "telegram" if self._origen() == "telegram" else "axiom")
        except (ValueError, OSError) as e:
            return f"No pude abrir Claude Code: {e}"

    @herramienta(riesgo="preguntar")
    def teclas_en_claude_code(self, teclas: Annotated[str, "Teclas separadas por espacio: enter, esc, 1, 2, arriba, abajo, tab"],
                              sesion: Annotated[str, "Número, carpeta o nombre de la sesión; vacío = la última activa"] = "") -> str:
        """Aprieta teclas en Claude Code: responder un permiso (enter = sí, esc = no), elegir una opción o interrumpir (esc)."""
        try:
            return self.teclas(teclas.split(), sesion)
        except (ValueError, OSError) as e:
            return f"No pude: {e}"

    @herramienta(riesgo="seguro")
    def ver_claude_code(self, sesion: Annotated[str, "Número, carpeta o nombre de la sesión; vacío = la última activa"] = "") -> str:
        """El texto que se ve ahora en la terminal de Claude Code (lo último de la pantalla)."""
        try:
            return self.pantalla(sesion)
        except (ValueError, OSError) as e:
            return f"No pude leer la pantalla: {e}"


if __name__ == "__main__":
    orden = sys.argv[1] if len(sys.argv) > 1 else "estado"
    if orden == "instalar":
        print(instalar_ganchos())
    elif orden == "desinstalar":
        print(desinstalar_ganchos())
    else:
        print("Ganchos:", "instalados" if ganchos_instalados() else "NO instalados (python -m axiom.claude_code instalar)")
        cc = ClaudeCode(inactivo=lambda: 0)
        cc.revisar()
        print(cc.lista())
