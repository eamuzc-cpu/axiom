"""Un cerebro es cualquier objeto con:
    nombre: str
    async responder(texto: str) -> str     # conserva su propia conversación
    async cerrar() -> None
Dos implementaciones cubren los tres modos:
  openai_compat.CerebroOpenAI  -> llama.cpp local y Gemini (AXIOM corre el bucle de herramientas)
  claude_agent.CerebroClaude   -> Claude Code vía Agent SDK (Claude corre el bucle, con sus
                                  herramientas nativas + las de AXIOM como servidor MCP)"""
