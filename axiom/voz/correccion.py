"""Corrección de la transcripción de Whisper con Gemma (el llama-server local). Solo corrige texto: no escucha el audio.
Si el servidor local está apagado, la llamada falla y el Transcriptor se queda con lo que dijo Whisper."""
import socket
from urllib.parse import urlparse

from openai import OpenAI

URL_LOCAL = "http://127.0.0.1:8090/v1"
INSTRUCCION_CORRECCION = (
    "Eres el corrector de transcripciones de voz de un asistente de PC llamado Axi o AXIOM, en español de Chile. "
    "Recibes lo que reconoció un sistema de voz. Corrige solo errores evidentes de reconocimiento: palabras mal oídas, "
    "tildes y nombres técnicos como VRAM, GPU, ComfyUI, YouTube, Obsidian, Steam, Chrome, PowerShell, Gemini, Claude. "
    "No agregues ideas, no quites palabras y no respondas la orden. Si el texto no tiene sentido, devuélvelo igual. "
    "Responde solo con el texto corregido, sin comillas.")


def encendido(url: str = URL_LOCAL) -> bool:
    """¿llama-server escucha? En Windows, conectar a un puerto cerrado de 127.0.0.1 tarda 2 s en fallar (reintenta el
    SYN): con el modelo local apagado, cada frase dicha esperaba 2,75 s para nada (medido 2026-10-29)."""
    partes = urlparse(url)
    try:
        socket.create_connection((partes.hostname, partes.port), timeout=0.05).close()
        return True
    except OSError:
        return False


def corregir(texto: str, modelo: str, cliente=None) -> str:
    """Devuelve el texto corregido. Si el modelo responde vacío o inventa un texto mucho más largo, queda el original."""
    if not texto.strip():
        return texto
    if cliente is None and not encendido(URL_LOCAL):
        raise ConnectionError("el modelo local está apagado")
    cliente = cliente or OpenAI(base_url=URL_LOCAL, api_key="sin-clave", timeout=8, max_retries=0)
    respuesta = cliente.chat.completions.create(
        model=modelo,
        messages=[{"role": "system", "content": INSTRUCCION_CORRECCION}, {"role": "user", "content": texto}],
        temperature=0, max_tokens=max(32, len(texto) * 2),
        extra_body={"chat_template_kwargs": {"enable_thinking": False}})  # con razonamiento se come los tokens (visto)
    corregido = (respuesta.choices[0].message.content or "").strip().strip('"«»').strip()
    if not corregido or len(corregido) > 2 * len(texto) + 20:
        return texto
    return corregido
