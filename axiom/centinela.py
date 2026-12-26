"""Modo Centinela v2: cuatro niveles de riesgo y una sola puerta de permisos
para todos los cerebros (herramientas propias y las nativas de Claude Code).

  seguro    -> ejecuta
  vigilar   -> ejecuta y queda marcado en el log
  preguntar -> primero el revisor (axiom/revisor.py: puede bloquearla o exigir tu confirmación); después, según el
               modo de permisos: consulta = pide confirmación por voz o teclado; automatico = se acepta sola;
               restringido = se deniega. Un pedido que no se hizo frente al PC (Telegram, una rutina) se aprueba con
               los botones de Telegram (confirmar_remoto); sin Telegram, se deniega.
  bloquear  -> nunca se ejecuta, en ningún modo

Los comandos de PowerShell se evalúan tramo por tramo (separados por ; | & && ||
y saltos de línea) y gana el nivel más alto. v1 solo miraba el inicio del
comando, por eso "Get-X; Remove-Item ..." pasaba sin confirmar."""
import re
from pathlib import Path

import yaml

from axiom import toma
from axiom.secretos import patron_sensible, ruta_sensible

NIVELES = ("seguro", "vigilar", "preguntar", "bloquear")
# Qué pasa con lo que pide confirmación (borrar, escribir, comandos, clics, enviar). Lo "bloquear" nunca corre.
MODOS = {
    "consulta": "Consulta · te pregunta antes (recomendado)",
    "automatico": "Automático · hace todo sin preguntar",
    "restringido": "Restringido · nunca hace acciones que cambian cosas",
}
_SEPARADORES = re.compile(r";|&&?|\|\|?|\r?\n")
_LISTA = re.compile(r"\b(?:Get-ChildItem|Get-Item|gci|dir|ls)\b", re.I)
_LEE = re.compile(r"\b(?:Get-Content|Select-String|Import-\w+)\b", re.I)

# Herramientas nativas de Claude Code que solo leen o buscan.
_CLAUDE_SEGURAS = {"Read", "Glob", "Grep", "LS", "WebSearch", "WebFetch", "TodoWrite", "Task", "Agent", "ToolSearch"}
_CLAUDE_COMANDO = {"Bash", "PowerShell"}


def mayor(a: str, b: str) -> str:
    return a if NIVELES.index(a) >= NIVELES.index(b) else b


def nivel_mcp(riesgos: dict, servidor: str, herramienta: str) -> str:
    """mcp_riesgo: un nivel para todo el servidor, o {herramienta: nivel, "*": el resto}. Uno mal escrito: preguntar."""
    nivel = riesgos.get(servidor, "preguntar")
    if isinstance(nivel, dict):
        nivel = nivel.get(herramienta, nivel.get("*", "preguntar"))
    return nivel if nivel in NIVELES else "preguntar"


class Centinela:
    def __init__(self, reglas: dict, confirmar=None, bus=None):
        """confirmar: async (detalle, resumen) -> bool. Sin él, 'preguntar' se deniega."""
        self._reglas = {
            nivel: [re.compile(p, re.IGNORECASE) for p in reglas.get(nivel, []) or []]
            for nivel in ("bloquear", "preguntar", "vigilar", "seguro")
        }
        self._confirmar = confirmar
        self._bus = bus
        self.riesgos_mcp: dict[str, str] = {}  # servidor MCP externo -> nivel (config mcp_riesgo)
        self.modo = "consulta"  # config "permisos": automatico | consulta | restringido (ver MODOS)
        self.revisor = None  # async (herramienta, args, pedido, profundo) -> Revision | None (axiom/revisor.py)
        self.confirmar_remoto = None  # async (detalle, resumen) -> bool: botones Aprobar / Rechazar en tu Telegram

    @classmethod
    def desde_yaml(cls, ruta: Path, confirmar=None, bus=None) -> "Centinela":
        with open(ruta, encoding="utf-8") as f:
            return cls(yaml.safe_load(f) or {}, confirmar, bus)

    def clasificar_comando(self, comando: str) -> str:
        tramos = [t.strip() for t in _SEPARADORES.split(comando or "") if t.strip()]
        if not tramos:
            return "preguntar"
        nivel = "seguro"
        for tramo in tramos:
            nivel = mayor(nivel, self._clasificar_tramo(tramo))
            if _LEE.search(tramo):
                nivel = mayor(nivel, self._nivel_lectura(tramo))
        if _LISTA.search(comando) and _LEE.search(comando):
            nivel = mayor(nivel, "preguntar")  # «Get-ChildItem -Recurse | Select-String KEY» lee todo, también las claves
        return nivel

    @staticmethod
    def _nivel_lectura(tramo: str) -> str:
        """Qué archivos lee un Get-Content / Select-String: los de claves, nunca; con comodines o comillas pegadas
        («.en?», «.e''nv»), pregunta."""
        nivel = "seguro"
        for m in re.finditer(r"""(?:"[^"]*"|'[^']*'|[^\s,"'()])+""", tramo):
            palabra = m.group(0)
            ruta = re.sub(r"[\"']", "", palabra)
            if ruta_sensible(ruta):
                return "bloquear"
            if re.search(r"[*?\[]", ruta) or re.search(r"""\w["']|["'][\w.]""", palabra[1:-1]):
                nivel = "preguntar"
        return nivel

    def _clasificar_tramo(self, tramo: str) -> str:
        for nivel in ("bloquear", "preguntar", "vigilar", "seguro"):
            if any(p.search(tramo) for p in self._reglas[nivel]):
                return nivel
        return "preguntar"  # seguro por defecto, no permisivo

    def nivel_claude(self, herramienta: str, entrada: dict) -> str:
        """Nivel para una herramienta nativa de Claude Code (vía can_use_tool)."""
        if herramienta in _CLAUDE_COMANDO:
            return self.clasificar_comando(entrada.get("command", ""))
        rutas = [str(entrada[k]) for k in ("file_path", "path", "notebook_path", "glob") if entrada.get(k)]
        if any(map(ruta_sensible, rutas)) or (herramienta == "Glob" and ruta_sensible(str(entrada.get("pattern", "")))):
            return "bloquear"  # Read/Edit/Write/Grep de .env, .ssh, *.pem…: las claves no van a la nube
        if herramienta == "Grep" and entrada.get("glob") and patron_sensible(entrada["glob"]):
            return "preguntar"
        if herramienta in _CLAUDE_SEGURAS:
            return "seguro"
        if herramienta.startswith("mcp__"):
            _mcp, servidor, nombre = (herramienta.split("__", 2) + [""])[:3]
            return nivel_mcp(self.riesgos_mcp, servidor, nombre)
        return "preguntar"  # Write, Edit y cualquier cosa nueva

    async def autorizar(self, nivel: str, detalle: str, resumen: str, origen: str = "local", args: dict | None = None,
                        pedido: str = "") -> tuple[bool, str]:
        """Devuelve (permitido, motivo). Único lugar donde se decide ejecutar o no."""
        if nivel == "bloquear":
            return False, "bloqueado por el Centinela"  # en todos los modos, también en automático
        if nivel != "preguntar":
            return True, nivel
        if self.modo == "restringido":
            return False, "modo restringido: no hago acciones que cambian cosas (cámbialo en Configuración > General)"
        revision = None
        if self.revisor is not None:  # el modelo revisor solo cuando nadie más mira la acción antes de que corra
            revision = await self.revisor(resumen, args or {}, pedido,
                                          profundo=self.modo == "automatico" or origen != "local")
            if revision is not None and revision.veredicto == "bloquear":
                return False, f"el revisor la bloqueó: {revision.motivo}"
        dudosa = revision is not None and revision.veredicto == "confirmar"
        if revision is not None and revision.motivo:
            detalle = f"{detalle}\n🛡️ Revisor: {revision.motivo}"
        # Un encargo lo pediste tú y avanza solo, como una tarea programada (axiom/ejecutivo.py).
        if self.modo == "automatico" and not dudosa and origen in ("local", "programado", "encargo"):
            return True, "preguntar (aceptado: modo automático)"
        if origen == "local":
            confirmado = self._confirmar is not None and await self._confirmar(detalle, resumen)
            toma.olvidar()  # para responder pudo mover el ratón: no es tomar el control (axiom/toma.py)
            if not confirmado:
                return False, "el usuario no confirmó"
            return True, nivel
        # Telegram, una rutina, una tarea programada dudosa: no hay nadie frente al PC -> botones en tu Telegram
        if self.confirmar_remoto is None:
            return False, "requiere confirmación local y el pedido vino de una fuente remota"
        if not await self.confirmar_remoto(detalle, resumen):
            return False, "no lo aprobaste en Telegram"
        return True, "preguntar (aprobado en Telegram)"
