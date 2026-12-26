import asyncio
import sys
from pathlib import Path

from axiom.centinela import Centinela
from axiom.herramientas import Registro
from axiom.mcp_puente import PuenteMCP

RAIZ = Path(__file__).resolve().parents[1]
ECO = {"command": sys.executable, "args": [str(RAIZ / "tests" / "mcp_eco.py")]}


def test_puente_registra_y_ejecuta_herramientas_mcp():
    async def prueba():
        registro = Registro(Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml"))
        puente = PuenteMCP(registro, riesgos={"eco": "seguro"})
        try:
            conectados = await puente.conectar({"eco": ECO, "roto": {"command": "no-existe-xyz"}}, espera=30)
            assert conectados == {"eco": 2}  # el roto se informa y se salta
            assert registro.herramientas["eco_eco"].plugin == "mcp:eco"
            assert await registro.ejecutar("eco_eco", {"texto": "hola"}) == "eco: hola"
            assert "Error ejecutando eco_falla" in await registro.ejecutar("eco_falla", {})
            assert registro.como_sdk_mcp() == []  # Claude recibe los MCP directo, no duplicados
            assert "eco_eco" in {s["function"]["name"] for s in registro.schemas_openai()}
        finally:
            await puente.cerrar()

    asyncio.run(prueba())


def test_mcp_sin_riesgo_configurado_pregunta():
    async def prueba():
        registro = Registro(Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml"))  # sin confirmador
        puente = PuenteMCP(registro)
        try:
            await puente.conectar({"eco": ECO}, espera=30)
            assert "Acción no ejecutada" in await registro.ejecutar("eco_eco", {"texto": "x"})
        finally:
            await puente.cerrar()

    asyncio.run(prueba())
