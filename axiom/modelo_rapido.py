"""Un modelo chico y rápido para las tareas internas de AXIOM (revisar acciones, planear y verificar encargos, armar
automatizaciones): Gemma local si llama-server está encendido (gratis y privado), si no Gemini flash-lite."""
import asyncio
import json
import os
import re

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
_clientes: dict = {}


async def completar(mensajes: list[dict], modelo_gemini: str = "gemini-3.1-flash-lite",
                    modelo_local: str = "gemma-4-12b", max_tokens: int = 400, espera: float = 8) -> str:
    from openai import AsyncOpenAI

    from axiom.voz.correccion import URL_LOCAL, encendido

    if await asyncio.to_thread(encendido, URL_LOCAL):
        url, clave, modelo, extra = URL_LOCAL, "sin-clave", modelo_local, {"chat_template_kwargs": {"enable_thinking": False}}
    else:
        url, clave, modelo, extra = GEMINI_URL, os.environ.get("GEMINI_API_KEY", ""), modelo_gemini, {}
        if not clave:
            raise RuntimeError("sin GEMINI_API_KEY ni modelo local encendido")
    clave_cache = (url, id(asyncio.get_running_loop()))  # un cliente por bucle: httpx no se comparte entre bucles
    cliente = _clientes.get(clave_cache) or AsyncOpenAI(base_url=url, api_key=clave, timeout=espera, max_retries=0)
    _clientes[clave_cache] = cliente
    r = await asyncio.wait_for(cliente.chat.completions.create(model=modelo, messages=mensajes, temperature=0,
                                                               max_tokens=max_tokens, extra_body=extra), espera)
    return r.choices[0].message.content or ""


def json_de(texto: str) -> dict | None:
    """El primer objeto JSON de la respuesta (los modelos a veces lo envuelven en ```json o le agregan texto)."""
    m = re.search(r"\{.*\}", texto or "", re.S)
    try:
        datos = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    return datos if isinstance(datos, dict) else None
