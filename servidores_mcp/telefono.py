"""Servidor MCP de tu celular Android por NectarLink: abrir el panel de Windows (la app NectarLink, conectada al celu),
y ver lo del teléfono: notificaciones (con chats de WhatsApp, Telegram…), SMS, llamadas, contactos, fotos, la pantalla,
batería y ajustes rápidos; responder o descartar notificaciones, mandar SMS, llamar y hacerlo sonar. Por stdio, para
AXIOM (config/mcp.json) y cualquier cliente MCP:

    .venv\\Scripts\\python.exe servidores_mcp\\telefono.py

Toda la lógica vive en axiom/telefono.py. Nivel de riesgo por herramienta: config/axiom.yaml › mcp_riesgo › telefono."""
import subprocess
import sys
import threading
from pathlib import Path
from typing import Annotated, Literal

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from mcp.server.mcpserver import MCPServer  # noqa: E402

from axiom import carpetas, config, telefono  # noqa: E402

servidor = MCPServer("telefono", instructions=(
    "El celular Android del usuario por NectarLink. «Abre el panel del celu/celular/teléfono» o «abre NectarLink» = "
    "abrir_panel. Para ver lo que hay en el celu usa notificaciones, mensajes, llamadas, contactos, fotos, pantalla o "
    "estado; nunca inventes notificaciones ni mensajes. Para responder o descartar una notificación usa su número de la "
    "última lista de notificaciones. Si una herramienta dice que falta emparejar, compilar o instalar algo, dilo tal cual."))
_cfg = config.cargar(RAIZ)
carpetas.configurar(config.obtener(_cfg, "carpetas.raiz"))
_celu = telefono.Enlace(config.obtener(_cfg, "telefono.cli", telefono.CLI), config.obtener(_cfg, "telefono.nombre", "AXIOM"),
                        carpetas.carpeta("telefono"), config.obtener(_cfg, "telefono.dispositivo", "") or "")


def _seguro(funcion, *args) -> str:
    """Errores como texto claro para el modelo, no como excepción."""
    try:
        return funcion(*args)
    except telefono.NoDisponible as e:
        return str(e)
    except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as e:
        return f"No pude con el celu: {e}"


@servidor.tool()
def abrir_panel(pagina: Annotated[Literal["inicio", "timeline", "ajustes", "guia"], "inicio = notificaciones, música y "
                                  "accesos; timeline = todo lo que pasó entre el PC y el celu"] = "inicio") -> str:
    """Abre en el PC el panel del celular (la app NectarLink de Windows), ya conectado al celu: notificaciones, mensajes,
    llamadas, la pantalla del celu y sus apps en ventanas. Para «abre el panel del celu», «abre el celular», «abre NectarLink»."""
    return _seguro(telefono.abrir_panel, pagina)


@servidor.tool()
def notificaciones(app: Annotated[str, "Solo de esta app (WhatsApp, Gmail, Instagram…); vacío = todas"] = "",
                   cantidad: Annotated[int, "Cuántas (1-30), de la más nueva a la más vieja"] = 15) -> str:
    """Las notificaciones que el celu muestra ahora, numeradas: app, título, texto, los últimos mensajes de cada chat y
    sus botones. Llegan al instante mientras AXIOM está conectado."""
    return _seguro(_celu.ver_notificaciones, app, max(1, min(cantidad, 30)))


@servidor.tool()
def notificacion(numero: Annotated[int, "El número de la notificación en la última lista"],
                 accion: Annotated[str, "descartar, responder, o el nombre de uno de sus botones (ej. «Marcar como leído»)"],
                 texto: Annotated[str, "Con responder: lo que se contesta"] = "") -> str:
    """Descarta una notificación del celu, la responde (WhatsApp, Telegram, SMS…) o toca uno de sus botones."""
    return _seguro(_celu.notificacion, numero, accion, texto)


@servidor.tool()
def mensajes(conversacion: Annotated[str, "Nombre, número o id [entre corchetes] de una conversación; vacío = las últimas"] = "",
             cantidad: Annotated[int, "Cuántas conversaciones o mensajes (1-30)"] = 10) -> str:
    """Los SMS del celu: las últimas conversaciones (con no leídos) o los mensajes de una (← recibido, → enviado).
    Los chats de WhatsApp y otras apps vienen en notificaciones."""
    return _seguro(_celu.mensajes, conversacion, max(1, min(cantidad, 30)))


@servidor.tool()
def enviar_sms(para: Annotated[str, "Número de teléfono (+569…)"], texto: Annotated[str, "El mensaje"]) -> str:
    """Manda un SMS desde el celu. Confirma con el usuario el número y el texto antes."""
    return _seguro(lambda: _celu.comando("sms", _celu.celu(), "send", para, texto) or "Enviado.")


@servidor.tool()
def llamadas(cantidad: Annotated[int, "Cuántas (1-50)"] = 15) -> str:
    """Las llamadas recientes del celu (entrantes ↙, salientes ↗, perdidas ✕, rechazadas ⊘) con nombre y duración."""
    return _seguro(lambda: _celu.comando("call", _celu.celu(), "--limit", max(1, min(cantidad, 50))) or "No hay llamadas.")


@servidor.tool()
def llamar(numero: Annotated[str, "Número a llamar (+569…)"]) -> str:
    """Hace una llamada desde el celu (se habla en el celu o en el panel). Confirma el número con el usuario antes."""
    return _seguro(lambda: _celu.comando("call", _celu.celu(), numero))


@servidor.tool()
def contactos(buscar: Annotated[str, "Nombre o número; vacío = los primeros"] = "",
              cantidad: Annotated[int, "Cuántos (1-50)"] = 20) -> str:
    """Busca en los contactos del celu (★ = favorito) con sus números."""
    def buscar_contactos() -> str:
        return _celu.comando("contacts", _celu.celu(), *([buscar] if buscar else []), "--limit",
                             max(1, min(cantidad, 50))) or f"No encontré contactos{' con ' + buscar if buscar else ''}."
    return _seguro(buscar_contactos)


@servidor.tool()
def fotos(cantidad: Annotated[int, "Cuántas de las últimas (1-10)"] = 3,
          bajar: Annotated[bool, "true = las baja al PC (Documentos/AXIOM/Celular) y devuelve sus rutas"] = True) -> str:
    """Las últimas fotos y videos del celu; con bajar, quedan en el PC para mostrarlas o mandarlas."""
    return _seguro(_celu.fotos, max(1, min(cantidad, 10)), bajar)


@servidor.tool()
def pantalla() -> str:
    """Saca una captura de lo que muestra ahora la pantalla del celu y devuelve la ruta del PNG (para mirarla o mostrarla).
    El celu puede pedir permiso para compartir la pantalla: hay que aceptarlo en el teléfono."""
    return _seguro(_celu.pantalla, carpetas.carpeta("telefono"))


@servidor.tool()
def estado() -> str:
    """Cómo está el celu: si está conectado con AXIOM, batería, No molestar, timbre, volumen, brillo, Wi-Fi, Bluetooth,
    cuántas notificaciones tiene y los últimos avisos (llamadas, batería, fotos nuevas)."""
    return _seguro(_celu.estado)


@servidor.tool()
def sonar(apagar: Annotated[bool, "true = que deje de sonar"] = False) -> str:
    """Hace sonar el celu fuerte para encontrarlo (aunque esté en silencio)."""
    return _seguro(lambda: _celu.comando("ring", _celu.celu(), *(["--off"] if apagar else [])) or "Listo.")


@servidor.tool()
def mandar_al_celu(archivo: Annotated[str, "Ruta de un archivo del PC para mandar al celu"] = "",
                   enlace: Annotated[str, "Un link https:// o geo: para abrir en el celu"] = "",
                   texto: Annotated[str, "Texto para dejar en el portapapeles del celu"] = "") -> str:
    """Manda al celu un archivo, abre un link en él o le deja un texto copiado (uno de los tres)."""
    def mandar() -> str:
        celu = _celu.celu()
        if archivo:
            return _celu.comando("send", celu, archivo) or "Archivo enviado."
        if enlace:
            return _celu.comando("open", celu, enlace) or "Abierto en el celu."
        if texto:
            return _celu.comando("clip", celu, texto) or "Copiado en el celu."
        return "¿Qué le mando al celu? Un archivo, un link o un texto."
    return _seguro(mandar)


@servidor.tool()
def emparejar() -> str:
    """Empareja AXIOM con el celu (una sola vez): abre una ventana con un QR para escanear desde la app NectarLink."""
    return _seguro(_celu.emparejar)


if __name__ == "__main__":
    threading.Thread(target=lambda: _seguro(_celu.iniciar), daemon=True).start()  # las notificaciones llegan desde ya
    servidor.run("stdio")
