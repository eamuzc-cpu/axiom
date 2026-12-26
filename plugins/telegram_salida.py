"""Mandarte algo al Telegram desde el PC («mándame esta captura / este PDF / las fotos que tengo seleccionadas a
Telegram»). Usa el mismo bot de axiom/puerta_telegram.py (TELEGRAM_BOT_TOKEN) y solo escribe a tu chat
(TELEGRAM_ALLOWED_CHAT_ID). Varias fotos van juntas en un álbum.
Lo que se manda queda copiado en Documentos/AXIOM/Telegram/Enviados (respaldo temporal: se borra solo a los 7 días)."""
import asyncio
import os
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Annotated

from axiom import carpetas, explorador
from axiom.herramientas import herramienta
from axiom.puerta_telegram import mandar, problema_envio
from axiom.secretos import ocultar, ruta_sensible

_IMAGENES = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
SELECCIONADOS = ("seleccionados", "seleccionadas", "seleccion")


def _ultima_captura() -> Path | None:
    try:
        return max((p for p in carpetas.carpeta("capturas").iterdir() if p.suffix.lower() in _IMAGENES),
                   key=lambda p: p.stat().st_mtime)
    except (OSError, ValueError):
        return None


def partes(ruta: str) -> list[str]:
    """«a.jpg; b.jpg» (o una por línea) -> ["a.jpg", "b.jpg"]."""
    return [p.strip().strip("\"'") for p in re.split(r"[;\n]", ruta or "") if p.strip().strip("\"'")]


def respaldar_enviado(texto: str, archivo: Path | None) -> Path:
    """La copia de lo que se mandó (el archivo, o el texto en un .txt) con la fecha adelante, y limpia lo vencido."""
    enviados, sello = carpetas.carpeta("telegram_enviados"), f"{datetime.now():%Y%m%d-%H%M%S}"
    if archivo is not None:
        copia = carpetas.ruta_libre(enviados / f"{sello} {archivo.name}")
        shutil.copy2(archivo, copia)
        copia.touch()  # el plazo de 7 días corre desde que se mandó, no desde que se creó el archivo
    else:
        copia = carpetas.ruta_libre(enviados / f"{sello} mensaje.txt")
        copia.write_text(texto, encoding="utf-8")
    carpetas.limpiar()
    return copia


@herramienta(riesgo=lambda a, _c: "bloquear" if any(map(ruta_sensible, partes(a.get("ruta", "")))) else "vigilar")
async def enviar_a_telegram(mensaje: Annotated[str, "Texto o enlace a mandar (o el pie de los archivos)"] = "",
                            ruta: Annotated[str, "Archivo(s) a mandar, con su ruta completa; varios separados por «;». "
                                                 "«seleccionados» = los marcados en el Explorador; «ultima_captura» = la "
                                                 "captura más reciente"] = "") -> str:
    """Le manda al usuario un mensaje, un enlace o archivos (PDF, imágenes, capturas; varios a la vez) a su propio
    Telegram, para tenerlos al instante en el teléfono. Las rutas deben salir de listar_carpeta o archivos_seleccionados:
    nunca inventes nombres de archivo."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip()
    if not token or not chat:
        return ("Falta configurar Telegram: crea un bot con @BotFather y pon su token y tu chat_id en Configuración > "
                "Claves > Telegram.")
    archivos: list[Path] = []
    if ruta.strip() == "ultima_captura":
        captura = _ultima_captura()
        if captura is None:
            return "No encontré ninguna captura."
        archivos = [captura]
    elif explorador.plano(ruta.strip()) in SELECCIONADOS:
        archivos = [p for p in await asyncio.to_thread(explorador.seleccionados) if p.is_file()]
        if not archivos:
            return ("No hay archivos seleccionados en el Explorador. Mira la pantalla con ver_pantalla o pregúntale al "
                    "usuario cuáles son.")
    elif ruta.strip():
        archivos = [Path(p).expanduser() for p in partes(ruta)]
    if archivos:
        problema = problema_envio(archivos)  # también revisa claves en lo seleccionado, que el Centinela no alcanza a ver
        if problema:
            return problema
    elif not mensaje.strip():
        return "¿Qué mando? Dame un texto, un enlace o un archivo."
    from telegram import Bot

    texto = ocultar(mensaje.strip())  # una clave copiada por error no viaja al teléfono
    async with Bot(token) as bot:
        if archivos:
            await mandar(bot, chat, archivos, texto)
        else:
            await bot.send_message(chat, texto[:4000])
    try:
        for archivo in archivos or [None]:
            respaldar_enviado(texto, archivo)
    except OSError:  # sin espacio o sin permiso: lo enviado igual llegó
        pass
    if not archivos:
        return "Listo, te lo mandé a Telegram."
    nombres = ", ".join(a.name for a in archivos[:5]) + (f" y {len(archivos) - 5} más" if len(archivos) > 5 else "")
    return f"Listo, te mandé {len(archivos)} archivo{'s' if len(archivos) > 1 else ''} a Telegram: {nombres}."
