"""Archivos que le pasas a AXIOM (arrastrándolos al orbe o al chat) y capturas de pantalla para comentar.

El contenido va UNA vez, pegado a tu próximo pedido; después queda en el historial del cerebro, como en cualquier
chat. Lo que no cabe se pide con leer_adjunto. Las imágenes las describe el modelo de visión (Gemini flash-lite,
~1-2 s) pensando en tu pregunta: así sirve con cualquier cerebro, también con el local."""
import asyncio
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Annotated

from axiom import carpetas, vision
from axiom.herramientas import herramienta

TOPE = {"local": 8_000}  # caracteres pegados al pedido; el local tiene contexto corto
TOPE_DEFECTO = 40_000  # ~10 mil tokens
TROZO = 20_000  # lo que devuelve leer_adjunto cada vez
IMAGENES = {".png", ".jpg", ".jpeg", ".jfif", ".webp", ".bmp", ".gif"}  # .jfif: JPEG (así baja Gemini sus imágenes)
CAPTURA_RECIENTE_S = 15 * 60
INSTRUCCION = ("Describe esta imagen en español y con detalle: qué es, qué se ve, los textos importantes (cópialos "
               "tal cual si son cortos) y cualquier error o aviso visible. El usuario va a preguntar: «{pedido}». "
               "Incluye lo necesario para responderle, pero no le respondas tú.")

POR_TELEGRAM = re.compile(r"\b(?:mand[eé]|envi[eé]|pas[eé]|lleg[oó]|recib\w*|lleg\w*)\b.{0,40}\btelegram\b|"
                          r"\btelegram\b.{0,40}\b(?:mand[eé]|envi[eé]|pas[eé]|lleg[oó])\b", re.I)
_VER = (r"qu[eé]\s+(ves|hay|opinas|piensas|te\s+parece|dice|significa)|\b(opina|mira|m[ií]ra(me|la)|revisa|analiza|"
        r"f[ií]jate|l[eé]e(me|la)?|describe|dime|expl[ií]ca(me|la)?|ay[uú]dame|comenta|eval[uú]a|corrige)\b")
_TOMAR = r"\b(toma|t[oó]ma(me|le)|saca|s[aá]ca(me|le)|haz|haz(me|le))\b[^.?!]{0,20}\b(captura|pantallazo|screenshot)"


def pedido_de_captura(texto: str) -> tuple[str, bool] | None:
    """(«nueva» | «ultima», ¿pide opinión?) o None. «toma una captura», «qué opinas de mi pantalla» = nueva;
    «qué ves en esta captura» = la última que sacaste. «Apaga la pantalla» no es nada de esto."""
    t = texto.lower()
    if len(t.split()) > 30:
        return None
    opinion = bool(re.search(_VER, t))
    if re.search(_TOMAR, t) or re.search(r"\bcaptura\s+(la|mi|de\s+(la|mi))\s+pantalla\b", t) \
            or (opinion and re.search(r"\b(mi|la|esta|tu)\s+pantalla\b", t)):
        return "nueva", opinion
    if opinion and re.search(r"\b(la|esa|esta|mi|[uú]ltima)\s+(captura|pantallazo|imagen|foto)\b", t):
        return "ultima", True
    return None


def extraer_texto(ruta: Path) -> str:
    sufijo = ruta.suffix.lower()
    if sufijo == ".pdf":
        from pypdf import PdfReader

        return "\n\n".join(p.extract_text() or "" for p in PdfReader(str(ruta)).pages).strip()
    if sufijo == ".docx":
        from docx import Document

        return "\n".join(p.text for p in Document(str(ruta)).paragraphs).strip()
    datos = ruta.read_bytes()
    if b"\x00" in datos[:4096]:
        raise ValueError("no es texto (sirven PDF, Word, archivos de texto o código, e imágenes)")
    try:
        return datos.decode("utf-8-sig").strip()
    except UnicodeDecodeError:
        return datos.decode("cp1252", errors="replace").strip()  # los .txt viejos de Windows


@dataclass
class Adjunto:
    nombre: str
    ruta: Path
    texto: str = ""

    @property
    def es_imagen(self) -> bool:
        return self.ruta.suffix.lower() in IMAGENES

    def detalle(self) -> str:
        return "imagen" if self.es_imagen else f"{len(self.texto.split()):,} palabras".replace(",", ".")


class Adjuntos:
    def __init__(self, bus, ver=vision.preguntar, capturas: Path | None = None):
        self.bus = bus
        self._ver = ver  # (imagen PIL, instrucción) -> texto
        self._propia = capturas  # None = la carpeta Capturas de AXIOM (axiom/carpetas.py)
        self.todos: dict[str, Adjunto] = {}  # por nombre, para leer_adjunto y ver_imagen
        self.pendientes: list[Adjunto] = []  # van pegados al próximo pedido
        self.recibidos: list[Path] = []  # lo último que llegó desde Telegram («resume lo que te mandé por Telegram»)

    @property
    def _capturas(self) -> Path:
        return self._propia or carpetas.carpeta("capturas")

    def de_telegram(self, texto: str) -> list[Path]:
        """Los archivos que llegaron por Telegram, si el pedido habla de ellos."""
        if self.recibidos and POR_TELEGRAM.search(texto):
            return [r for r in self.recibidos if r.exists()]
        return []

    async def adjuntar(self, rutas) -> list[Adjunto]:
        """Lee los archivos (en otro hilo: un PDF grande tarda) y los deja para tu próximo pedido."""
        nuevos = []
        for ruta in map(Path, rutas):
            try:
                if ruta.is_dir():
                    raise ValueError("es una carpeta; pásame los archivos")
                texto = "" if ruta.suffix.lower() in IMAGENES else await asyncio.to_thread(extraer_texto, ruta)
                if not texto and ruta.suffix.lower() == ".pdf":  # escaneado: el OCR de Windows lee sus imágenes
                    from axiom.ocr import leer_pdf_escaneado

                    texto = await asyncio.to_thread(leer_pdf_escaneado, ruta)
                if not texto and ruta.suffix.lower() not in IMAGENES:
                    raise ValueError("no tiene texto que pueda leer")
            except Exception as e:
                self.bus.emitir("error", texto=f"No pude leer {ruta.name}: {e}")
                continue
            adjunto = Adjunto(ruta.name, ruta, texto)
            self.todos[adjunto.nombre] = adjunto
            self.pendientes = [p for p in self.pendientes if p.nombre != adjunto.nombre] + [adjunto]
            self.bus.emitir("adjunto", nombre=adjunto.nombre, detalle=adjunto.detalle())
            nuevos.append(adjunto)
        return nuevos

    async def capturar(self) -> Adjunto:
        """Captura la pantalla principal (sin AXIOM encima: el HUD se esconde un instante), la guarda junto a las
        otras capturas y la deja para el próximo pedido."""
        from PIL import ImageGrab

        self.bus.emitir("captura", fase="antes")
        await asyncio.sleep(0.35)  # que el HUD alcance a esconderse
        try:
            imagen = await asyncio.to_thread(ImageGrab.grab, all_screens=False)
        finally:
            self.bus.emitir("captura", fase="despues")
        self._capturas.mkdir(parents=True, exist_ok=True)
        ruta = self._capturas / f"captura-{datetime.now():%Y%m%d-%H%M%S}.png"
        await asyncio.to_thread(imagen.save, ruta)
        return (await self.adjuntar([ruta]))[0]

    def ultima_captura(self) -> Path | None:
        """La captura más nueva de la carpeta Capturas de AXIOM, si es de los últimos 15 minutos."""
        try:
            ruta = max((p for p in self._capturas.iterdir() if p.suffix.lower() in IMAGENES), key=lambda p: p.stat().st_mtime)
        except (OSError, ValueError):
            return None
        return ruta if time.time() - ruta.stat().st_mtime < CAPTURA_RECIENTE_S else None

    async def preparar(self, texto: str, cerebro: str) -> str:
        """El pedido con los adjuntos pendientes pegados, una sola vez."""
        if not self.pendientes:
            return texto
        tope, partes = TOPE.get(cerebro, TOPE_DEFECTO), []
        pendientes, self.pendientes = self.pendientes, []
        for a in pendientes:
            if a.es_imagen:
                try:
                    descripcion = await asyncio.to_thread(self._mirar, a, INSTRUCCION.format(pedido=texto))
                except Exception as e:  # sin internet o sin clave de Gemini: el cerebro igual sabe que hay una imagen
                    descripcion = f"(no pude verla: {e})"
                # La ruta va para que el cerebro se la pase a generar_imagen / generar_video como imagen de entrada.
                partes.append(f"[Imagen adjunta: {a.nombre} · archivo: {a.ruta}. Lo que se ve, según el modelo de visión:]\n{descripcion}\n"
                              "[Fin de la imagen. Para mirarla de nuevo con otra pregunta usa ver_imagen]")
            else:
                resto = len(a.texto) - tope
                cola = f"\n[... faltan {resto} caracteres: pídelos con leer_adjunto(nombre='{a.nombre}', desde={tope})]" \
                    if resto > 0 else ""
                partes.append(f"[Archivo adjunto: {a.nombre}]\n{a.texto[:tope]}{cola}\n[Fin del archivo]")
        return "\n\n".join([*partes, texto])

    def _mirar(self, adjunto: Adjunto, instruccion: str) -> str:
        from PIL import Image

        with Image.open(adjunto.ruta) as imagen:
            return self._ver(imagen, instruccion)

    def _buscar(self, nombre: str, imagen: bool) -> Adjunto | None:
        candidatos = [a for a in self.todos.values() if a.es_imagen == imagen]
        if not nombre:
            return candidatos[-1] if candidatos else None
        return next((a for a in reversed(candidatos) if nombre.lower() in a.nombre.lower()), None)

    @herramienta(riesgo="seguro")
    def leer_adjunto(self, nombre: Annotated[str, "Nombre (o parte) del archivo; vacío = el último que te pasó"] = "",
                     desde: Annotated[int, "Desde qué carácter leer"] = 0) -> str:
        """Lee un archivo que el usuario te pasó (arrastrándolo al orbe o al chat), o el trozo que faltaba."""
        a = self._buscar(nombre, imagen=False)
        if a is None:
            textos = [n for n, x in self.todos.items() if not x.es_imagen]
            return f"No hay ningún archivo «{nombre}». Tengo: {', '.join(textos)}." if textos else "No hay archivos adjuntos."
        trozo = a.texto[max(0, desde):max(0, desde) + TROZO]
        fin = max(0, desde) + len(trozo)
        sigue = f"\n[sigue: leer_adjunto(nombre='{a.nombre}', desde={fin})]" if fin < len(a.texto) else "\n[fin del archivo]"
        return f"[{a.nombre}, caracteres {desde}-{fin} de {len(a.texto)}]\n{trozo}{sigue}"

    @herramienta(riesgo="vigilar")
    async def ver_imagen(self, pregunta: Annotated[str, "Qué quieres saber de la imagen"],
                         nombre: Annotated[str, "Nombre (o parte) de la imagen; vacío = la última"] = "") -> str:
        """Mira de nuevo una imagen o captura que el usuario te pasó y responde una pregunta sobre ella."""
        a = self._buscar(nombre, imagen=True)
        if a is None:
            return "No hay imágenes adjuntas. Pídele que arrastre una al orbe o que te pida una captura."
        return await asyncio.to_thread(self._mirar, a, f"Responde en español, breve y concreto. {pregunta}")
