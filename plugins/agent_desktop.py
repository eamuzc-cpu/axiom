"""Escritorio por árbol de accesibilidad (CLI agent-desktop): leer una app de Windows como lista de elementos
con una referencia cada uno, y actuar sobre uno. Es el respaldo cuando buscar_elemento (UI Automation) no encuentra
el botón y hoy AXIOM tendría que mirar una captura. Leer es libre; cualquier acción pide confirmación.
Medido el 18/11: un snapshot compacto ~200 ms y ~1.100 tokens; buscar_elemento ~25 ms en caliente."""
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta

_BIN_DEFECTO = (r"C:\agent-desktop\node_modules"
                r"\agent-desktop\bin\agent-desktop-win32-x64.exe")
_REF = re.compile(r"^@[a-z0-9]+:e\d+$")  # forma de las refs que devuelve snapshot/find
_ACCIONES = {"click", "toggle", "expand", "collapse", "set-value", "type"}
_CON_TEXTO = {"set-value", "type"}


def _binario() -> str:
    exe = os.environ.get("AXIOM_AGENT_DESKTOP") or _BIN_DEFECTO
    if not Path(exe).exists():
        raise RuntimeError("agent-desktop no está instalado: npm install -g agent-desktop")
    return exe


def _ejecutar(args: list[str]) -> dict:
    """Llama al CLI con lista de argumentos (sin PowerShell: así el @ de las refs no se rompe) y devuelve el sobre JSON."""
    r = subprocess.run([_binario(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=60)
    try:
        sobre = json.loads(r.stdout or "{}")
    except ValueError:
        raise RuntimeError(f"agent-desktop no devolvió JSON: {(r.stderr or r.stdout)[:300]}")
    if not sobre.get("ok"):
        error = sobre.get("error", {})
        raise RuntimeError(f"{error.get('code')}: {error.get('message')}")
    return sobre


@herramienta(riesgo="seguro")
def ver_app(app: Annotated[str, "Nombre de la app, por ejemplo Notepad o Calculator"],
            buscar: Annotated[str, "Nombre o texto a buscar; vacío = mapa de la ventana"] = "") -> str:
    """Lee los elementos de una app de Windows (botones, campos, menús) con una referencia para cada uno. Úsala antes de actuar cuando no hay un nombre claro en la pantalla. Solo lee."""
    if buscar.strip():
        sobre = _ejecutar(["find", "--app", app, "--name", buscar.strip()])
    else:
        sobre = _ejecutar(["snapshot", "--app", app, "-i", "--compact"])
    return json.dumps(sobre.get("data", {}), ensure_ascii=False)


@herramienta(riesgo="preguntar")
def actuar_app(ref: Annotated[str, "Referencia tal como la dio ver_app, por ejemplo @s8f3k2p9:e12"],
               accion: Annotated[str, "click, toggle, expand, collapse, set-value o type"],
               texto: Annotated[str, "Texto para set-value o type; vacío en las demás"] = "") -> str:
    """Hace clic, marca, despliega o escribe en un elemento de una app de Windows por su referencia. Siempre pide confirmación. Después usa ver_app para comprobar el resultado; no repitas la acción si el resultado no es seguro de reintentar."""
    ref = ref.strip()
    accion = accion.strip()
    if accion not in _ACCIONES:
        raise ValueError(f"acción '{accion}' no permitida; usa una de {sorted(_ACCIONES)}")
    if not _REF.match(ref):
        raise ValueError("referencia inválida; toma una de ver_app, por ejemplo @s8f3k2p9:e12")
    args = [accion, ref]
    if accion in _CON_TEXTO:
        if not texto or texto.startswith("-"):
            raise ValueError(f"{accion} necesita un texto que no empiece con guion")
        args.append(texto)
    sobre = _ejecutar(args)
    return json.dumps(sobre.get("data", {}), ensure_ascii=False)
