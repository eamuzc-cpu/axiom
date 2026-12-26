"""Puente MCP: conecta los servidores de config/mcp.json y registra sus
herramientas en el Registro, para que los cerebros local y Gemini las usen
igual que un plugin (y pasando por el Centinela). Claude no lo necesita: recibe
esos mismos servidores directo en el Agent SDK.

Cada servidor vive en su propia tarea: si uno se cae, sus herramientas
empiezan a devolver error, pero AXIOM sigue en pie."""
import asyncio
import os
import re

_CLAVE = re.compile(r"KEY|TOKEN|SECRET|PASS|CREDENTIAL", re.I)


def entorno(extra: dict) -> dict:
    """El entorno sin las claves del .env: un servidor recibe solo las que su «env» de mcp.json le da."""
    return {k: v for k, v in os.environ.items() if not _CLAVE.search(k)} | extra


class PuenteMCP:
    def __init__(self, registro, bus=None, riesgos: dict | None = None):
        self._registro = registro
        self._bus = bus
        self._riesgos = riesgos or {}
        self._cerrar = asyncio.Event()
        self._tareas: list[asyncio.Task] = []

    async def conectar(self, servidores: dict, espera: float = 60) -> dict[str, int]:
        """Devuelve {servidor: nº de herramientas} de los que conectaron."""
        listos = {}
        for nombre, cfg in servidores.items():
            if cfg.get("type", "stdio") != "stdio" or "command" not in cfg:
                self._emitir("error", texto=f"MCP '{nombre}': por ahora solo servidores stdio (command/args)")
                continue
            futuro = asyncio.get_running_loop().create_future()
            self._tareas.append(asyncio.create_task(self._mantener(nombre, cfg, futuro)))
            listos[nombre] = futuro
        conectados = {}
        for nombre, futuro in listos.items():
            try:
                conectados[nombre] = await asyncio.wait_for(asyncio.shield(futuro), espera)
            except Exception as e:
                self._emitir("error", texto=f"MCP '{nombre}' no conectó: {e}")
        return conectados

    async def _mantener(self, nombre: str, cfg: dict, listo: asyncio.Future) -> None:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        params = StdioServerParameters(command=cfg["command"], args=cfg.get("args", []), env=entorno(cfg.get("env", {})))
        try:
            async with stdio_client(params) as (lectura, escritura), ClientSession(lectura, escritura) as sesion:
                await sesion.initialize()
                herramientas = (await sesion.list_tools()).tools
                for h in herramientas:
                    self._registrar(nombre, sesion, h)
                listo.set_result(len(herramientas))
                await self._cerrar.wait()
        except Exception as e:
            if not listo.done():
                listo.set_exception(e)
            else:
                self._emitir("error", texto=f"MCP '{nombre}' se desconectó: {e}")

    def _registrar(self, servidor: str, sesion, herramienta) -> None:
        nombre = re.sub(r"[^a-zA-Z0-9_-]", "_", f"{servidor}_{herramienta.name}")[:64]

        async def llamar(**args) -> str:
            r = await sesion.call_tool(herramienta.name, args)
            texto = "\n".join(c.text for c in getattr(r, "content", []) if getattr(c, "type", "") == "text") or "(sin texto)"
            if getattr(r, "is_error", None) or getattr(r, "isError", None):  # mcp 2.x / 1.x
                raise RuntimeError(texto)
            return texto

        esquema = getattr(herramienta, "input_schema", None) or getattr(herramienta, "inputSchema", None)
        parametros = esquema or {"type": "object", "properties": {}}
        from axiom.centinela import nivel_mcp

        riesgo = nivel_mcp(self._riesgos, servidor, herramienta.name)
        self._registro.agregar_externa(nombre, herramienta.description or herramienta.name, parametros, llamar, riesgo, f"mcp:{servidor}")

    async def cerrar(self) -> None:
        self._cerrar.set()
        await asyncio.gather(*self._tareas, return_exceptions=True)

    def _emitir(self, tipo: str, **datos) -> None:
        if self._bus:
            self._bus.emitir(tipo, **datos)
