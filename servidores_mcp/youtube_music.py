"""Servidor MCP para YouTube Music de escritorio (la app instalada): reproducir por nombre, play/pausa, siguiente,
me gusta, volumen, adelantar, aleatorio, repetir, la cola y buscar. Por stdio, para AXIOM (config/mcp.json) y para
cualquier cliente MCP (Claude Code, Claude Desktop…):

    .venv\\Scripts\\python.exe servidores_mcp\\youtube_music.py

La primera vez hay que encender la API de la app (herramienta ytm_preparar, o en la app: Plugins > API Server) y apretar
«Permitir» cuando la app lo pregunte. Toda la lógica vive en axiom/ytmusic.py."""
import sys
from pathlib import Path
from typing import Annotated, Literal

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mcp.server.mcpserver import MCPServer  # noqa: E402

from axiom import ytmusic  # noqa: E402

servidor = MCPServer("youtube-music", instructions=(
    "Controla la app de escritorio YouTube Music del usuario. Para poner una canción, artista o álbum usa ytm_reproducir "
    "(no abras el navegador). Si una herramienta dice que el control no está activado, ofrece ytm_preparar: cierra y "
    "vuelve a abrir la app (corta la música unos segundos)."))
_ytm = ytmusic.YouTubeMusic()


def _seguro(funcion, *args) -> str:
    """Errores como texto claro para el modelo, no como excepción."""
    try:
        return funcion(*args)
    except ytmusic.NoDisponible as e:
        return str(e)
    except (RuntimeError, ValueError) as e:
        return f"No pude: {e}"


@servidor.tool()
def ytm_reproducir(busqueda: Annotated[str, "Canción, artista o álbum, ej. «Lemonade Don Toliver»"],
                   como: Annotated[Literal["ahora", "siguiente", "al_final"], "ahora = suena ya; siguiente = después de "
                                   "la actual; al_final = al final de la cola"] = "ahora") -> str:
    """Busca en YouTube Music y la pone en la app de escritorio (o la agrega a la cola)."""
    return _seguro(_ytm.reproducir, busqueda, como)


@servidor.tool()
def ytm_control(accion: Annotated[Literal["play", "pausa", "alternar", "siguiente", "anterior", "me_gusta", "no_me_gusta",
                                          "aleatorio", "silenciar", "pantalla_completa", "salir_pantalla_completa"],
                                  "Qué hacer en el reproductor"]) -> str:
    """Play, pausa, siguiente/anterior, me gusta/no me gusta, mezclar la cola, silenciar o pantalla completa."""
    return _seguro(_ytm.control, accion)


@servidor.tool()
def ytm_estado() -> str:
    """Qué suena en YouTube Music: canción, artista, álbum, tiempo, volumen, repetir y si te gusta."""
    return _seguro(_ytm.estado)


@servidor.tool()
def ytm_volumen(porcentaje: Annotated[int, "0 a 100; -1 = solo consultar"] = -1) -> str:
    """Consulta o ajusta el volumen de la app YouTube Music (no el de Windows)."""
    return _seguro(_ytm.volumen, porcentaje)


@servidor.tool()
def ytm_tiempo(accion: Annotated[Literal["ir_a", "adelantar", "retroceder"], "ir_a = a un segundo exacto"],
               segundos: Annotated[int, "Segundos"]) -> str:
    """Salta dentro de la canción: ir a un segundo, adelantar o retroceder."""
    return _seguro(_ytm.tiempo, accion, segundos)


@servidor.tool()
def ytm_repetir(modo: Annotated[Literal["no", "todo", "una"], "no, todo (la cola) o una (esta canción)"]) -> str:
    """Cambia el modo de repetir de YouTube Music."""
    return _seguro(_ytm.repetir, modo)


@servidor.tool()
def ytm_buscar(busqueda: Annotated[str, "Qué buscar"], cantidad: Annotated[int, "Cuántos resultados (1-10)"] = 5) -> str:
    """Busca canciones en YouTube Music sin ponerlas (para elegir o agregarlas después)."""
    try:
        temas = _ytm.buscar(busqueda, max(1, min(cantidad, 10)))
    except ytmusic.NoDisponible as e:
        return str(e)
    return "\n".join(f"{i}. {t.linea()}" for i, t in enumerate(temas, 1)) or f"No encontré «{busqueda}»."


@servidor.tool()
def ytm_cola(accion: Annotated[Literal["ver", "tocar", "quitar", "mover", "limpiar"], "ver = listar la cola"] = "ver",
             indice: Annotated[int, "Número de la canción en la cola (el que muestra ver)"] = -1,
             hasta: Annotated[int, "Con mover: la posición nueva"] = -1) -> str:
    """La cola de YouTube Music: verla, tocar una, quitarla, moverla o vaciar la cola."""
    return _seguro(_ytm.cola, accion, indice, hasta)


@servidor.tool()
def ytm_preparar() -> str:
    """Enciende el control de YouTube Music (su API, solo para este PC): cierra la app, la configura y la vuelve a abrir;
    después hay que apretar «Permitir» en la app. Corta la música unos segundos: úsala solo si el usuario lo pide."""
    return _seguro(ytmusic.preparar_app)


if __name__ == "__main__":
    if "--preparar" in sys.argv:
        print(ytmusic.preparar_app())
    else:
        servidor.run("stdio")
