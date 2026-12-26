"""Registro único de herramientas. Una herramienta es una función Python
marcada con @herramienta dentro de cualquier archivo de plugins/. El registro
genera su esquema JSON desde la firma, la expone a todos los cerebros (formato
OpenAI para llama.cpp/Gemini, servidor MCP en proceso para Claude) y la
ejecuta siempre a través del Centinela.

Instalar una herramienta nueva = soltar un .py en plugins/. Nada más."""
import asyncio
import importlib.util
import inspect
import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Callable, get_args, get_origin, get_type_hints

from axiom.centinela import NIVELES
from axiom import enlaces
from axiom.secretos import ocultar

_TIPOS = {str: "string", int: "integer", float: "number", bool: "boolean"}
MAX_RESULTADO = 6000  # caracteres que vuelven al modelo por llamada
RECORTADO = "\n[... recortado]"
# «dile a Claude que…» o «abre X» escrito o dicho por ti va directo (via="rapido", sin cerebro): pedirlo ya es confirmarlo. Si lo
# decide un modelo, pregunta: una página o un correo podrían pedirle que apruebe un permiso de Claude Code.
ORDEN_DIRECTA = {"escribir_en_claude_code", "abrir_claude_code", "abrir"}
NO_EJECUTADA = "Acción no ejecutada"  # prefijo del resultado cuando el Centinela o el usuario dicen que no


def herramienta(riesgo="preguntar"):
    """riesgo: un nivel del Centinela, o una función (args, centinela) -> nivel
    para riesgo que depende de los argumentos (ej. un comando de PowerShell).
    Por defecto 'preguntar': si el autor del plugin se olvida, se confirma."""

    def marcar(funcion):
        if isinstance(riesgo, str) and riesgo not in NIVELES:
            raise ValueError(f"riesgo inválido '{riesgo}' en {funcion.__name__}; usa uno de {NIVELES}")
        funcion._axiom_riesgo = riesgo
        return funcion

    return marcar


@dataclass
class Herramienta:
    nombre: str
    descripcion: str
    parametros: dict
    funcion: Callable
    riesgo: object
    plugin: str


def esquema(funcion: Callable) -> dict:
    """JSON Schema de los parámetros. Annotated[tipo, "descripción"] documenta cada uno."""
    pistas = get_type_hints(funcion, include_extras=True)
    propiedades, requeridos = {}, []
    for nombre, parametro in inspect.signature(funcion).parameters.items():
        tipo, descripcion = pistas.get(nombre, str), ""
        if get_origin(tipo) is Annotated:
            tipo, descripcion = get_args(tipo)[0], get_args(tipo)[1]
        if get_origin(tipo) is list:
            propiedad = {"type": "array", "items": {"type": _TIPOS.get((get_args(tipo) or (str,))[0], "string")}}
        else:
            propiedad = {"type": _TIPOS.get(tipo, "string")}
        if descripcion:
            propiedad["description"] = descripcion
        propiedades[nombre] = propiedad
        if parametro.default is inspect.Parameter.empty:
            requeridos.append(nombre)
    return {"type": "object", "properties": propiedades, "required": requeridos}


def _enmascarar(args: dict) -> dict:
    """Los argumentos con las claves tapadas (axiom/secretos.py), para el registro, el panel y Telegram."""
    texto = json.dumps(args, ensure_ascii=False, default=str)
    oculto = ocultar(texto)
    if oculto == texto:
        return args
    try:
        return json.loads(oculto)
    except ValueError:
        return {"argumentos": oculto}


def validar(h: "Herramienta", args: dict) -> list[str]:
    """Problemas de los argumentos contra el esquema de la herramienta (los pasos de una automatización se validan
    antes de guardarla). Un texto con {variable} vale por cualquier tipo: se llena cuando pasa el evento."""
    props, problemas = h.parametros.get("properties", {}), []
    for clave in h.parametros.get("required", []):
        if clave not in args:
            problemas.append(f"{h.nombre}: falta «{clave}»")
    tipos = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list}
    for clave, valor in args.items():
        if clave not in props:
            problemas.append(f"{h.nombre}: no tiene el parámetro «{clave}» (tiene: {', '.join(props) or 'ninguno'})")
        elif not (isinstance(valor, str) and "{" in valor) and not isinstance(valor, tipos.get(props[clave].get("type"),
                                                                                               object)):
            problemas.append(f"{h.nombre}: «{clave}» debe ser {props[clave].get('type')}")
    return problemas


def coaccionar(funcion: Callable, args: dict) -> dict:
    """Los modelos chicos escriben "3" donde va 3, "true" donde va true o un texto donde va una lista: se
    convierte según la firma. Lo que no se puede convertir queda igual y la herramienta responde con su error."""
    try:
        pistas = get_type_hints(funcion, include_extras=True)
    except Exception:  # noqa: BLE001 - una anotación rara no debe impedir ejecutar
        return args
    for nombre, valor in args.items():
        tipo = pistas.get(nombre)
        if get_origin(tipo) is Annotated:
            tipo = get_args(tipo)[0]
        if tipo is str and isinstance(valor, (int, float)) and not isinstance(valor, bool):
            args[nombre] = str(valor)  # leer_correo(numero=3) cuando espera "3"
            continue
        if not isinstance(valor, str):
            continue
        try:
            if tipo in (int, float):
                args[nombre] = tipo(valor.strip())
            elif tipo is bool and valor.strip().lower() in ("true", "false"):
                args[nombre] = valor.strip().lower() == "true"
            elif get_origin(tipo) is list:
                args[nombre] = json.loads(valor) if valor.lstrip().startswith("[") else [valor]
        except ValueError:
            pass
    return args


class Registro:
    def __init__(self, centinela, bus=None):
        self.centinela = centinela
        self.bus = bus
        self.herramientas: dict[str, Herramienta] = {}
        # Origen del pedido en curso (local, programado, telegram). Los pedidos se procesan
        # de a uno, así que basta un atributo; un ContextVar quedaría viejo en las tareas
        # que el SDK de Claude crea al conectarse.
        self.origen = "local"
        # Lo que se ejecutó en el intento de cerebro en curso: si ese cerebro falla, el de respaldo sabe qué ya pasó.
        self.ejecutadas: list[str] = []
        self.pedido = ""  # el texto del pedido en curso: el revisor compara cada acción con lo que se pidió
        self.enlaces_vistos: set[str] = set()  # lo que devolvieron las herramientas en este pedido (axiom/enlaces.py)
        # Ganchos de los plugins de Hermes (axiom/plugins_hermes.py): pre_tool_call frena o pide permiso,
        # post_tool_call mira el resultado. Mismos argumentos que en Hermes: tool_name, args, result.
        self.ganchos: dict[str, list] = {}

    def agregar(self, funcion: Callable, plugin: str = "nucleo") -> None:
        descripcion = inspect.getdoc(funcion) or funcion.__name__
        self.agregar_externa(funcion.__name__, descripcion, esquema(funcion), funcion, funcion._axiom_riesgo, plugin)

    def agregar_externa(self, nombre: str, descripcion: str, parametros: dict, funcion: Callable, riesgo, plugin: str) -> None:
        """Para herramientas que no salen de una firma Python (ej. las de un servidor MCP)."""
        if nombre in self.herramientas:
            raise ValueError(f"herramienta '{nombre}' duplicada ({plugin} y {self.herramientas[nombre].plugin})")
        self.herramientas[nombre] = Herramienta(nombre, descripcion, parametros, funcion, riesgo, plugin)

    def cargar_carpeta(self, carpeta: Path, habilitados="*") -> list[str]:
        """Importa cada plugins/<nombre>.py o plugins/<nombre>/__init__.py.
        Un plugin que falla al importar se informa y se salta: no tumba al resto."""
        cargados = []
        for ruta in sorted(carpeta.iterdir()):
            archivo = ruta / "__init__.py" if ruta.is_dir() else ruta
            nombre = ruta.stem if ruta.is_file() else ruta.name
            if nombre.startswith("_") or archivo.suffix != ".py" or not archivo.exists():
                continue
            if habilitados != "*" and nombre not in habilitados:
                continue
            try:
                spec = importlib.util.spec_from_file_location(f"axiom_plugins.{nombre}", archivo)
                modulo = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(modulo)
                for objeto in vars(modulo).values():
                    if callable(objeto) and hasattr(objeto, "_axiom_riesgo") and objeto.__module__ == modulo.__name__:
                        self.agregar(objeto, nombre)
                cargados.append(nombre)
            except Exception as e:
                self._emitir("error", texto=f"plugin '{nombre}' no cargó: {e}")
        return cargados

    def seleccion(self, plugins="*") -> list[Herramienta]:
        """plugins: "*" o lista de nombres; "nucleo" (tareas programadas) siempre entra."""
        return [h for h in self.herramientas.values() if plugins == "*" or h.plugin in plugins or h.plugin == "nucleo"]

    def schemas_openai(self, plugins="*") -> list[dict]:
        return [
            {"type": "function", "function": {"name": h.nombre, "description": h.descripcion, "parameters": h.parametros}}
            for h in self.seleccion(plugins)
        ]

    def como_sdk_mcp(self, plugins="*") -> list:
        """Las mismas herramientas como servidor MCP en proceso para el Claude Agent SDK."""
        from claude_agent_sdk import tool

        def envolver(h: Herramienta):
            async def manejador(args: dict) -> dict:
                return {"content": [{"type": "text", "text": await self.ejecutar(h.nombre, args)}]}

            return tool(h.nombre, h.descripcion, h.parametros)(manejador)

        # Los MCP externos no van: Claude los recibe directo en mcp_servers.
        return [envolver(h) for h in self.seleccion(plugins) if not h.plugin.startswith("mcp:")]

    async def ejecutar(self, nombre: str, argumentos, origen: str | None = None, via: str = "") -> str:
        """Siempre devuelve texto para el modelo; los errores también (el modelo puede corregirse).
        via="boton": lo apretó el usuario en el chat (pasa por el mismo Centinela, pero el HUD no lo
        muestra como ficha de la próxima respuesta)."""
        origen = origen or self.origen
        h = self.herramientas.get(nombre)
        if h is None:
            return f"Herramienta desconocida: {nombre}"
        try:
            args = json.loads(argumentos or "{}") if isinstance(argumentos, str) else dict(argumentos or {})
        except json.JSONDecodeError as e:
            return f"Argumentos JSON inválidos para {nombre}: {e}"
        args = coaccionar(h.funcion, args)
        try:
            inspect.signature(h.funcion).bind(**args)
        except TypeError as e:  # antes cualquier TypeError de adentro de la herramienta se informaba así, y confundía
            return f"Argumentos incorrectos para {nombre}: {e}"

        nivel = h.riesgo(args, self.centinela) if callable(h.riesgo) else h.riesgo
        if via == "rapido" and origen in ("local", "telegram") and nombre in ORDEN_DIRECTA:
            nivel = "vigilar"
        detalle = f"{nombre}({json.dumps(args, ensure_ascii=False)})"
        for gancho in self.ganchos.get("pre_tool_call", []):
            decision = await self._gancho(gancho, tool_name=nombre, args=args, task_id="axiom")
            if isinstance(decision, dict) and decision.get("action") == "block":
                return f"{NO_EJECUTADA}: {decision.get('message') or 'un plugin lo frenó'}."
            if isinstance(decision, dict) and decision.get("action") == "approve" and nivel != "bloquear":
                nivel = "preguntar"  # el plugin pide que lo apruebes tú
        # Cada acción con su id, origen, duración y estado final (propuesta de observabilidad del informe de mejoras);
        # los argumentos van enmascarados: una contraseña tecleada no queda en el registro ni en el panel.
        traza = {"id": secrets.token_hex(4), "origen": origen, "args": _enmascarar(args), "nivel": nivel, "via": via}
        permitido, motivo = await self.centinela.autorizar(nivel, detalle, nombre, origen, args=args, pedido=self.pedido)
        if not permitido:
            self._emitir("herramienta", nombre=nombre, resultado=f"denegado: {motivo}", estado="denegado", ms=0, **traza)
            return f"{NO_EJECUTADA}: {motivo}."

        inicio = time.monotonic()  # desde que se autorizó: lo que tardaste en confirmar no cuenta
        estado = "ok"
        try:
            if inspect.iscoroutinefunction(h.funcion):
                resultado = await h.funcion(**args)
            else:
                resultado = await asyncio.to_thread(h.funcion, **args)
        except Exception as e:
            resultado, estado = f"Error ejecutando {nombre}: {e}", "error"
        texto = ocultar(str(resultado))  # claves y tokens no llegan al modelo ni al registro
        if len(texto) > MAX_RESULTADO:  # sin aviso el modelo cree que leyó todo (visto en la revisión: leer_word, leer_archivo)
            texto = texto[:MAX_RESULTADO - len(RECORTADO)] + RECORTADO
        self.enlaces_vistos |= enlaces.claves_en(texto)
        self.ejecutadas.append(f"{nombre}({json.dumps(traza['args'], ensure_ascii=False)[:100]}) -> {texto[:100]}")
        self._emitir("herramienta", nombre=nombre, resultado=texto[:300], estado=estado,
                     ms=round((time.monotonic() - inicio) * 1000), **traza)
        for gancho in self.ganchos.get("post_tool_call", []):
            await self._gancho(gancho, tool_name=nombre, args=args, result=texto, task_id="axiom")
        return texto

    async def _gancho(self, gancho, **datos):
        """Un gancho de plugin que falla no tumba la herramienta (en Hermes tampoco)."""
        try:
            resultado = gancho(**datos)
            return await resultado if inspect.isawaitable(resultado) else resultado
        except Exception as e:
            self._emitir("error", texto=f"gancho de plugin falló: {e}")
            return None

    def _emitir(self, tipo: str, **datos) -> None:
        if self.bus:
            self.bus.emitir(tipo, **datos)
