"""Servidor MCP de la app de trading del usuario (centro de control en http://127.0.0.1:8765, corre en WSL): las novedades
de sus fuentes (congresistas, insiders, fondos 13F, Alpha Vantage, radar técnico), candidatas vigentes, setups, lista de
vigilancia, agentes, fondo y gráficos. SOLO LECTURA. Por stdio, para AXIOM (config/mcp.json) y cualquier cliente MCP:

    .venv\\Scripts\\python.exe servidores_mcp\\trading.py

Toda la lógica vive en axiom/trading.py (y los dibujos en axiom/graficos.py)."""
import sys
from pathlib import Path
from typing import Annotated

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from mcp.server.mcpserver import MCPServer  # noqa: E402

from axiom import carpetas, config  # noqa: E402
from axiom.trading import URL, AppTrading, NoDisponible  # noqa: E402

servidor = MCPServer("trading", instructions=(
    "Lee la app de trading del usuario, solo lectura: no aprueba ideas ni opera. Para «qué hay de nuevo», «novedades del "
    "mercado» o el informe diario usa resumen_del_dia. Di siempre de qué fuente viene cada idea y cuánto acierta esa "
    "fuente según la app; las noticias son contexto, no entradas. Los gráficos llegan como rutas de PNG: muéstralos en "
    "pantalla o mándalos por Telegram, nunca inventes precios ni rutas."))
_cfg = config.cargar(RAIZ)
carpetas.configurar(config.obtener(_cfg, "carpetas.raiz"))
_app = AppTrading(config.obtener(_cfg, "trading.url", URL), carpeta=carpetas.carpeta("trading"))


def _seguro(funcion, *args) -> str:
    """Errores como texto claro para el modelo, no como excepción."""
    try:
        resultado = funcion(*args)
    except NoDisponible as e:
        return str(e)
    except (ValueError, KeyError, OSError) as e:
        return f"No pude leer la app de trading: {e}"
    return str(resultado)


@servidor.tool()
def resumen_del_dia(horas: Annotated[int, "Cuántas horas hacia atrás cuentan como «nuevo» (24 = desde ayer)"] = 24,
                    con_graficos: Annotated[bool, "true = arma también el panel de la lista y los gráficos de lo "
                                                  "destacado (rutas al final)"] = True) -> str:
    """Las novedades de la app de trading: lo nuevo de cada fuente ordenado por cuánto acierta, fuentes caídas, candidatas
    vigentes, setups con valor esperado a favor, cómo se movió la lista de vigilancia, agentes y fondo, y el calendario."""
    return _seguro(_app.resumen_del_dia, max(1, min(horas, 168)), con_graficos)


@servidor.tool()
def oportunidades(todas_las_fuentes: Annotated[bool, "false = solo fuentes que ganan en el historial de la app"] = False,
                  limite: Annotated[int, "Cuántas (1-12)"] = 6) -> str:
    """Ideas candidatas que siguen vigentes (su plan no tocó stop ni objetivo) con su fuente, su historial y el plan, más
    los setups técnicos en zona de entrada con probabilidad y valor esperado."""
    return _seguro(_app.oportunidades, todas_las_fuentes, limite)


@servidor.tool()
def vigilancia(simbolo: Annotated[str, "Un símbolo de la lista (PLTR, ETH/USDT); vacío = toda la lista"] = "") -> str:
    """La lista de vigilancia: precio, cambio del día, tendencia, setup, noticias, la simulación del usuario y el rango
    probable de la próxima sesión. Con un símbolo, el detalle (volumen, patrón, zonas, titulares)."""
    return _seguro(_app.vigilancia, simbolo)


@servidor.tool()
def activo(simbolo: Annotated[str, "Símbolo: MSFT, BTC/USDT, EURUSD…"],
           tipo: Annotated[str, "stock, crypto o fx; vacío = que la app lo deduzca"] = "") -> str:
    """Todo lo que la app sabe de un activo (esté o no en la lista): análisis técnico y setups, consenso de analistas,
    próximos resultados y las ideas de cada fuente sobre él."""
    return _seguro(_app.activo, simbolo, tipo)


@servidor.tool()
def cartera() -> str:
    """Los tradings del usuario en la app: fondo común (aportes, ganancia, caída, pesos por estrategia, proyección),
    pruebas en vivo de los agentes, copytraders y qué agentes ya son fiables."""
    return _seguro(_app.cartera)


@servidor.tool()
def grafico(simbolo: Annotated[str, "Símbolo a graficar; vacío = panel de toda la lista de vigilancia"] = "",
            tipo: Annotated[str, "stock, crypto o fx; vacío = se deduce del símbolo"] = "",
            idea_id: Annotated[str, "Id de una idea de la app: dibuja su plan y lo que pasó después"] = "") -> str:
    """Dibuja un gráfico de velas con el plan (entrada, stop, objetivo, zona y medias) o el panel de la lista, y
    devuelve la ruta del PNG para mostrarlo o mandarlo."""
    return _seguro(_app.grafico, simbolo, tipo, idea_id)


if __name__ == "__main__":
    servidor.run("stdio")
