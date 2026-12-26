"""Servidor MCP mínimo (stdio) para probar el puente."""
from mcp.server.mcpserver import MCPServer

servidor = MCPServer("eco")


@servidor.tool()
def eco(texto: str) -> str:
    """Devuelve el mismo texto."""
    return f"eco: {texto}"


@servidor.tool()
def falla() -> str:
    """Siempre falla."""
    raise ValueError("falla a propósito")


if __name__ == "__main__":
    servidor.run()
