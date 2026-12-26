"""Cerebro Claude vía Claude Agent SDK: Claude Code completo (PowerShell,
archivos, búsqueda web, subagentes) más las herramientas de AXIOM como
servidor MCP en proceso. Usa el login que ya tiene Claude Code (suscripción);
si ANTHROPIC_API_KEY está definida, factura por API.

Decisiones (de adewaskar/jarvis):
- setting_sources=[]: la config global de Claude Code (plugins, hooks, reglas
  allow) no se carga, así no puede saltarse al Centinela.
- Las herramientas nativas que piden permiso pasan por can_use_tool -> Centinela.
- Claude Code aprueba solo las lecturas dentro de su carpeta de trabajo, sin llamar a can_use_tool: el gancho
  PreToolUse corre siempre y frena lo que el Centinela bloquea (.env, .ssh, tokens).
- Las de AXIOM van en allowed_tools porque ya pasan por el Centinela dentro
  de Registro.ejecutar (una sola puerta, no dos confirmaciones)."""
import json
from pathlib import Path

# Para las búsquedas amplias (un Grep sobre toda la carpeta), que el gancho no puede juzgar por sus argumentos.
SIN_LEER = [f"Read(**/{p})" for p in (".env", ".env.*", ".ssh/**", "*.pem", "google_token.json", "*client_secret*.json",
                                       ".credentials.json", ".git-credentials", "auth.json")]


class CerebroClaude:
    def __init__(self, prompt: str, registro, centinela, modelo: str = "sonnet", directorio: str | None = None,
                 max_turnos: int = 30, mcp_externos: dict | None = None, plugins="*", bus=None):
        self.nombre = "claude"
        self._prompt = prompt
        self._registro = registro
        self._centinela = centinela
        self._modelo = modelo
        self.ultimo_modelo = modelo  # para el gráfico de uso por modelo
        self._directorio = directorio or str(Path.home())
        self._max_turnos = max_turnos
        self._mcp_externos = mcp_externos or {}
        self._plugins = plugins
        self._bus = bus
        self._cliente = None

    async def _conectar(self) -> None:
        import warnings

        from claude_agent_sdk import ClaudeAgentOptions, ClaudeSDKClient, HookMatcher, create_sdk_mcp_server

        # Intencional: mcp__axiom se autoaprueba porque Registro.ejecutar ya consulta al Centinela.
        warnings.filterwarnings("ignore", message="can_use_tool will not be invoked for: mcp__axiom")

        axiom = create_sdk_mcp_server("axiom", tools=self._registro.como_sdk_mcp(self._plugins))
        opciones = ClaudeAgentOptions(
            system_prompt={"type": "preset", "preset": "claude_code", "append": self._prompt},
            mcp_servers={"axiom": axiom, **self._mcp_externos},
            allowed_tools=["mcp__axiom"],
            can_use_tool=self._permiso,
            hooks={"PreToolUse": [HookMatcher(hooks=[self._antes])]},
            settings=json.dumps({"permissions": {"deny": SIN_LEER}}),
            permission_mode="default",
            setting_sources=[],
            cwd=self._directorio,
            model=self._modelo,
            max_turns=self._max_turnos,
        )
        self._cliente = ClaudeSDKClient(opciones)
        await self._cliente.connect()

    async def responder(self, texto: str, en_vivo=None) -> str:
        """en_vivo no se usa: Claude responde entero al final (su texto entre herramientas narra pasos, no la respuesta)."""
        from claude_agent_sdk import AssistantMessage, ResultMessage, ToolUseBlock

        if self._cliente is None:
            await self._conectar()
        await self._cliente.query(texto)
        final = ""
        async for mensaje in self._cliente.receive_response():
            if isinstance(mensaje, AssistantMessage) and self._bus:
                for bloque in mensaje.content:
                    if isinstance(bloque, ToolUseBlock) and not bloque.name.startswith("mcp__axiom__"):
                        self._bus.emitir("uso", nombre=bloque.name, args=bloque.input)
            elif isinstance(mensaje, ResultMessage):
                if mensaje.is_error:
                    raise RuntimeError(f"Claude terminó con error: {mensaje.subtype} {mensaje.result or ''}")
                final = mensaje.result or ""
                if self._bus and mensaje.total_cost_usd:
                    self._bus.emitir("costo", cerebro="claude", usd=mensaje.total_cost_usd)
        return final or "(sin respuesta)"

    async def _antes(self, datos: dict, _id, _contexto) -> dict:
        nombre, entrada = datos.get("tool_name", ""), datos.get("tool_input") or {}
        if nombre.startswith("mcp__axiom__"):
            return {}  # Registro.ejecutar ya consulta al Centinela
        nivel = self._centinela.nivel_claude(nombre, entrada)
        if nivel == "bloquear" or (nivel == "preguntar" and nombre == "Grep"):
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                           "permissionDecision": "deny" if nivel == "bloquear" else "ask",
                                           "permissionDecisionReason": "El Centinela de AXIOM protege ese archivo de claves"}}
        return {}

    async def _permiso(self, herramienta: str, entrada: dict, _contexto):
        from claude_agent_sdk.types import PermissionResultAllow, PermissionResultDeny

        nivel = self._centinela.nivel_claude(herramienta, entrada)
        detalle = f"{herramienta}: {entrada.get('command') or entrada.get('file_path') or entrada}"
        # Con el origen del pedido: antes un pedido de Telegram con el cerebro Claude se confirmaba como si fuera local.
        permitido, motivo = await self._centinela.autorizar(nivel, detalle, herramienta, self._registro.origen,
                                                            args=entrada, pedido=self._registro.pedido)
        if self._bus:
            self._bus.emitir("herramienta", nombre=herramienta, args=entrada, nivel=nivel,
                             resultado="permitido" if permitido else f"denegado: {motivo}")
        if permitido:
            return PermissionResultAllow(updated_input=entrada)
        return PermissionResultDeny(message=f"AXIOM no lo permitió: {motivo}")

    async def cerrar(self) -> None:
        if self._cliente is not None:
            await self._cliente.disconnect()
            self._cliente = None
