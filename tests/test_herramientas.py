import asyncio
import datetime
from pathlib import Path
from typing import Annotated

from axiom.centinela import Centinela
from axiom.confirmador import es_afirmativo
from axiom.herramientas import Registro, esquema, herramienta
from axiom.app import pedido_de_cambio

RAIZ = Path(__file__).resolve().parents[1]


def _registro(confirmar=None):
    return Registro(Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml", confirmar))


def test_esquema_desde_la_firma():
    @herramienta(riesgo="seguro")
    def f(ruta: Annotated[str, "dónde"], n: int, etiquetas: list[str], forzar: bool = False):
        """Hace algo."""

    s = esquema(f)
    assert s["required"] == ["ruta", "n", "etiquetas"]
    assert s["properties"]["ruta"] == {"type": "string", "description": "dónde"}
    assert s["properties"]["n"]["type"] == "integer"
    assert s["properties"]["etiquetas"] == {"type": "array", "items": {"type": "string"}}
    assert s["properties"]["forzar"]["type"] == "boolean"


def test_carga_plugins_reales_y_omite_plantilla():
    r = _registro()
    cargados = r.cargar_carpeta(RAIZ / "plugins")
    assert {"sistema", "archivos"} <= set(cargados)
    assert "saludar" not in r.herramientas  # _plantilla.py no se carga
    assert r.herramientas["powershell"].plugin == "sistema"
    nombres = {s["function"]["name"] for s in r.schemas_openai(["archivos"])}
    assert nombres == {"listar_carpeta", "archivos_seleccionados", "buscar_archivos", "leer_archivo", "escribir_archivo"}


def test_ejecutar_aplica_centinela():
    r = _registro()  # sin confirmador: todo lo que pregunta se deniega
    r.cargar_carpeta(RAIZ / "plugins")
    correr = asyncio.run
    assert "Acción no ejecutada" in correr(r.ejecutar("powershell", '{"comando": "Remove-Item C:\\\\x"}'))
    assert "Acción no ejecutada" in correr(r.ejecutar("escribir_archivo", {"ruta": "x", "contenido": "y"}))
    assert correr(r.ejecutar("powershell", {"comando": "Get-Date -Format yyyy"})) == str(datetime.date.today().year)
    assert "JSON inválidos" in correr(r.ejecutar("fecha_hora", "{malo"))
    assert "desconocida" in correr(r.ejecutar("no_existe", "{}"))


def test_confirmacion_positiva_ejecuta():
    async def si(detalle, resumen):
        return True

    r = _registro(si)
    r.cargar_carpeta(RAIZ / "plugins")
    salida = asyncio.run(r.ejecutar("powershell", {"comando": "Write-Host hola; Write-Output chao"}))
    assert "chao" in salida


def test_argumentos_con_el_tipo_equivocado_se_convierten():
    # Los modelos chicos escriben "3" donde va 3, "true" donde va true, 3 donde va "3" y un texto donde va una lista.
    visto = {}

    @herramienta(riesgo="seguro")
    def f(n: int, x: float, si: bool, texto: Annotated[str, "d"], lista: list[str]):
        visto.update(n=n, x=x, si=si, texto=texto, lista=lista)
        return "ok"

    r = _registro()
    r.agregar(f)
    asyncio.run(r.ejecutar("f", {"n": "3", "x": "2.5", "si": "false", "texto": 7, "lista": "uno"}))
    assert visto == {"n": 3, "x": 2.5, "si": False, "texto": "7", "lista": ["uno"]}
    asyncio.run(r.ejecutar("f", {"n": 1, "x": 1, "si": True, "texto": "t", "lista": '["a", "b"]'}))
    assert visto["lista"] == ["a", "b"]
    assert "incorrectos" in asyncio.run(r.ejecutar("f", {"n": 1}))  # faltan argumentos


def test_resultado_largo_se_recorta_con_aviso():
    @herramienta(riesgo="seguro")
    def larga():
        return "x" * 20000

    r = _registro()
    r.agregar(larga)
    salida = asyncio.run(r.ejecutar("larga", {}))
    assert len(salida) == 6000 and salida.endswith("[... recortado]")  # sin aviso el modelo cree que leyó todo


def test_leer_excel_suelta_el_archivo(tmp_path):
    from openpyxl import Workbook

    ruta = tmp_path / "libro.xlsx"
    Workbook().save(ruta)
    r = _registro()
    r.cargar_carpeta(RAIZ / "plugins")
    assert "Hojas:" in asyncio.run(r.ejecutar("leer_excel", {"ruta": str(ruta)}))
    ruta.rename(tmp_path / "otro.xlsx")  # en Windows falla si quedó abierto (Excel no podría guardar encima)


def test_un_typeerror_de_adentro_no_se_confunde_con_argumentos_mal_puestos():
    @herramienta(riesgo="seguro")
    def g():
        return 1 + "a"  # error de la herramienta, no de los argumentos

    r = _registro()
    r.agregar(g)
    assert asyncio.run(r.ejecutar("g", {})).startswith("Error ejecutando g")


def test_afirmativo():
    assert es_afirmativo("Sí, dale.")
    assert es_afirmativo("dale")
    assert not es_afirmativo("no")
    assert not es_afirmativo("sí, no, mejor no")
    assert not es_afirmativo("¿qué cosa?")


def test_pedido_de_cambio_de_cerebro():
    assert pedido_de_cambio("Axi, modo local.") == "local"
    assert pedido_de_cambio("usa Claude") == "claude"
    assert pedido_de_cambio("cámbiate a Gemini") == "gemini"
    assert pedido_de_cambio("usa gemini para buscarme vuelos baratos a Lima en marzo") is None
