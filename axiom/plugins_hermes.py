"""Plugins de Hermes Agent en AXIOM: plugins_hermes/<nombre>/ con plugin.yaml y __init__.py que define register(ctx),
igual que un plugin general de Hermes (~/.hermes/plugins/). ctx ofrece lo que esos plugins usan:

  register_tool(name, toolset, schema, handler, check_fn, requires_env, is_async, description)
      la herramienta entra al registro de AXIOM y pasa por el Centinela (riesgo: `axiom_riesgo` del plugin.yaml,
      por defecto «preguntar»); handler(args, **kwargs) -> texto o JSON, como en Hermes
  register_hook(nombre, callback)
      pre_tool_call(tool_name, args) -> {"action": "block", "message"} frena la herramienta; {"action": "approve"}
      pide tu permiso; post_tool_call(tool_name, args, result) mira el resultado. Los demás ganchos se aceptan y no
      se llaman (AXIOM no tiene esos momentos).
  register_command(name, handler, description)
      un comando /name del plugin: lo corre la herramienta comando_hermes.

Lo que depende del interior de Hermes (gateway, kanban, proveedores de memoria o de modelos) no existe aquí: si un
plugin lo pide, no carga y se avisa. Los plugins corren en el proceso de AXIOM: instala solo los que confíes."""
import importlib.util
import inspect
import json
import os
import sys
import types
from pathlib import Path
from typing import Annotated

import yaml

from axiom.herramientas import herramienta

GANCHOS = ("pre_tool_call", "post_tool_call")


def _texto(resultado) -> str:
    return resultado if isinstance(resultado, str) else json.dumps(resultado, ensure_ascii=False, default=str)


class ContextoHermes:
    """El `ctx` que recibe register(ctx) de un plugin de Hermes, montado sobre el registro de AXIOM."""

    def __init__(self, nombre: str, manifiesto: dict, registro, comandos: dict):
        self.plugin_id = nombre
        self.manifest = type("Manifiesto", (), {"name": nombre, **{k: v for k, v in manifiesto.items() if isinstance(k, str)}})
        self._manifiesto, self._registro, self._comandos = manifiesto, registro, comandos
        self.herramientas: list[str] = []

    def register_tool(self, name: str, toolset: str, schema: dict, handler, check_fn=None, requires_env=None,
                      is_async: bool = False, description: str = "", emoji: str = "", override: bool = False):
        if requires_env and any(not os.environ.get(v) for v in requires_env):
            return None  # como en Hermes: sin sus claves, la herramienta no aparece
        try:
            if check_fn is not None and not check_fn():
                return None
        except Exception:
            return None
        if name in self._registro.herramientas:
            raise ValueError(f"la herramienta {name} ya existe en AXIOM (Hermes tampoco deja pisar una sin permiso)")
        parametros = schema.get("parameters", schema) if isinstance(schema, dict) else {}
        parametros = parametros if parametros.get("type") == "object" else {"type": "object", "properties": {}}
        descripcion = description or (schema or {}).get("description") or name
        asincrona = is_async or inspect.iscoroutinefunction(handler)

        if asincrona:
            async def llamar(**args):
                return _texto(await handler(args, task_id="axiom"))
        else:
            def llamar(**args):
                return _texto(handler(args, task_id="axiom"))
        riesgo = str(self._manifiesto.get("axiom_riesgo", "preguntar"))
        self._registro.agregar_externa(name, descripcion, parametros, llamar, riesgo, f"hermes:{self.plugin_id}")
        self.herramientas.append(name)
        return name

    def register_hook(self, hook_name: str, callback, **_opciones):
        self._registro.ganchos.setdefault(hook_name, []).append(callback)
        return hook_name

    def register_command(self, name: str, handler, description: str = "", args_hint: str = "", **_opciones):
        self._comandos[name.lower().strip().lstrip("/")] = (handler, description, self.plugin_id)
        return name

    def register_cli_command(self, *args, **kwargs):
        return None  # AXIOM no tiene la CLI `hermes`

    def __getattr__(self, nombre):
        raise NotImplementedError(f"AXIOM no ofrece ctx.{nombre} de Hermes (depende del interior de Hermes)")


class PluginsHermes:
    def __init__(self, carpeta: Path, registro, bus=None):
        self.carpeta, self._registro, self._bus = carpeta, registro, bus
        self.comandos: dict[str, tuple] = {}
        self.cargados: dict[str, list[str]] = {}

    def cargar(self) -> list[str]:
        """Importa cada plugins_hermes/<nombre>/ y llama a su register(ctx). Uno que falla se avisa y se salta."""
        if not self.carpeta.is_dir():
            return []
        compat = str(Path(__file__).parent / "compat_hermes")  # hermes_constants.get_hermes_home(), que muchos importan
        if compat not in sys.path:
            sys.path.append(compat)
        if "hermes_plugins" not in sys.modules:  # el paquete padre: sin él, `from . import x` del plugin no resuelve
            paquete = types.ModuleType("hermes_plugins")
            paquete.__path__ = []
            sys.modules["hermes_plugins"] = paquete
        for carpeta in sorted(p for p in self.carpeta.iterdir() if (p / "__init__.py").exists()):
            manifiesto_ruta = carpeta / "plugin.yaml"
            try:
                manifiesto = yaml.safe_load(manifiesto_ruta.read_text(encoding="utf-8")) if manifiesto_ruta.exists() else {}
                if manifiesto.get("kind") not in (None, "general", "standalone"):
                    raise NotImplementedError(f"es de tipo «{manifiesto['kind']}» (solo los generales corren en AXIOM)")
                nombre = str(manifiesto.get("name") or carpeta.name)
                modulo_nombre = "hermes_plugins." + carpeta.name.replace("-", "_")
                spec = importlib.util.spec_from_file_location(modulo_nombre, carpeta / "__init__.py",
                                                              submodule_search_locations=[str(carpeta)])
                modulo = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = modulo  # que sus imports relativos (from . import x) encuentren el paquete
                spec.loader.exec_module(modulo)
                ctx = ContextoHermes(nombre, manifiesto or {}, self._registro, self.comandos)
                modulo.register(ctx)
                self.cargados[nombre] = ctx.herramientas
            except Exception as e:
                if self._bus:
                    self._bus.emitir("error", texto=f"plugin de Hermes «{carpeta.name}» no cargó: {e}")
        return list(self.cargados)

    @herramienta(riesgo="vigilar")
    async def comando_hermes(self, comando: Annotated[str, "El comando de un plugin de Hermes, sin barra (ej. disk-cleanup)"],
                             argumentos: Annotated[str, "Lo que va después del comando (ej. status)"] = "") -> str:
        """Corre un comando /comando de un plugin de Hermes instalado en AXIOM (plugins_hermes)."""
        entrada = self.comandos.get(comando.lower().strip().lstrip("/"))
        if entrada is None:
            disponibles = ", ".join(f"{c} ({d})" for c, (_h, d, _p) in self.comandos.items()) or "ninguno"
            return f"No hay un comando «{comando}». Disponibles: {disponibles}."
        resultado = entrada[0](argumentos)
        if inspect.isawaitable(resultado):
            resultado = await resultado
        return _texto(resultado) if resultado is not None else "Listo."
