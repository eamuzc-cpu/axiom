"""Telegram (opcional): control remoto y archivos del celular al PC. Regla estricta: sin TELEGRAM_ALLOWED_CHAT_ID no se
ejecuta NADA; el bot solo responde con tu chat_id para que lo copies en Configuración > Claves > Telegram.

- Texto: entra a la misma cola que la voz, con origen "telegram". Lo que pide confirmación se deniega (no hay nadie
  frente al PC) y la respuesta no se dice en voz alta.
- Archivos (documento, foto, video, audio, álbum): quedan en Documentos/AXIOM/Telegram/Recibidos (axiom/carpetas.py)
  y el bot dice dónde.
  El texto que mandes con el archivo es un pedido sobre él («resúmelo», «¿qué dice?») o dónde guardarlo («guárdalo en
  documentos»). Nada se abre solo; los ejecutables nunca, y todo queda marcado como bajado de internet (Windows avisa).
- Nota de voz: se transcribe y es un pedido, como si le hablaras al PC.
- Claude Code (axiom/claude_code.py): /claude <texto> se lo escribe en su terminal y aprieta Enter; /claude solo, /ver,
  /progreso, /tecla, /usar. Responder (reply) a un aviso de Claude = escribirle a esa sesión. Los avisos de permiso
  traen botones Sí / No / Pantalla.
- Modo centinela (axiom/vigia.py): /centinela on|off, /estado, /vigilar. AXIOM te escribe solo con avisar() / editar().
- Aprobaciones (patrón de ChatGPT Dots): lo que pide confirmación y no se pidió frente al PC (un pedido de aquí, una
  rutina) te llega con botones Aprobar / Rechazar; cada botón sirve una vez (aprobar()).
- Rutinas (axiom/rutinas.py): /rutinas. Dueto (axiom/dueto.py): /dueto; los invitados los atiende _portero antes que
  nada, y solo pueden lo del dueto.
- Los mensajes se atienden en paralelo (concurrent_updates): mientras un pedido espera tu botón Aprobar, el botón
  tiene que poder llegar (de a uno, se quedaban esperándose).

Límite de Telegram: un bot solo puede bajar archivos de hasta 20 MB."""
import asyncio
import os
import re
import secrets
import threading
from datetime import datetime
from pathlib import Path

from axiom import carpetas
from axiom.apps import PELIGROSOS
from axiom.carpetas import ruta_libre  # noqa: F401  (las pruebas y _archivo la usan desde aquí)
from axiom.claude_code import SinElegir
from axiom.rapido import CARPETAS, plano

LIMITE_BOT = 20 * 2**20  # la API de bots no deja bajar más
ENVIO_MAX = 50 * 2**20  # ni mandar más
FOTO_MAX = 10 * 2**20  # una foto más pesada va como archivo
FOTOS = {".png", ".jpg", ".jpeg", ".jfif", ".webp"}  # lo que Telegram muestra como foto; el resto de imágenes, como archivo
# Por defecto el bot espera 5 s: una foto de 2 MB no alcanzaba a subir («Timed out», visto 2026-10-29).
ESPERAS = {"connect_timeout": 20, "read_timeout": 60, "write_timeout": 180, "pool_timeout": 20}
ESPERA_ALBUM = 2.0  # s: las fotos de un álbum llegan como mensajes separados; se responde una vez por todas
VER_CARPETA = 25  # lo que muestra /carpeta
ESPERA_APROBACION = 300  # s para apretar Aprobar; después, no se hace
_RESERVADOS = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_GUARDAR_EN = re.compile(r"^\W*(?:gu[aá]rda(?:lo|la|los|las)?|pon(?:lo|la|los|las)|d[eé]ja(?:lo|la|los|las)|"
                         r"m[aá]nda(?:lo|la|los|las))?\s*(?:en|a)\s+(?:la\s+carpeta\s+(?:de\s+)?|mis\s+|el\s+|la\s+)?"
                         r"(?P<c>\w+)\W*$", re.I)
_ABRIR = re.compile(r"^\W*(?:[aá]bre(?:lo|la|los|las)?|mu[eé]stra(?:me)?(?:lo|la)?|[aá]brelo\s+en\s+el\s+pc)\W*$", re.I)


_CAPTURA = re.compile(r"^\W*(?:(?:oye|axi|axiom)\W+)?(?:(?:me\s+)?(?:manda|envia|pasa|saca|toma|tomame|dame|muestra)"
                      r"(?:me|s?le)?\s+)?(?:una\s+|un\s+|la\s+)?(?:captura|pantallazo|screenshot|foto)"
                      r"(?:\s+de\s+(?:la\s+|mi\s+|tu\s+)?pantalla)?(?:\s+(?:del?|al)\s+pc)?(?:\s+por\s+favor)?\W*$")


def pide_captura(texto: str) -> bool:
    """«Mándame una captura de pantalla», «un pantallazo», «captura»: sí. «la foto que te mandé»: no. Una «foto» suelta
    sin «de la pantalla» tampoco (puede ser de la cámara)."""
    from axiom.rapido import plano

    t = plano(texto)
    return bool(_CAPTURA.match(t)) and ("foto" not in t or "pantalla" in t)


def nombre_seguro(nombre: str, por_defecto: str = "archivo") -> str:
    """Un nombre que no escapa de la carpeta (../), sin caracteres que Windows no acepta ni nombres reservados (CON…)."""
    nombre = Path(str(nombre or "").replace("\\", "/")).name
    nombre = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nombre).strip(" .")
    base, punto, extension = nombre.rpartition(".")
    if (base if punto else nombre).lower() in _RESERVADOS:
        nombre = "_" + nombre
    if len(nombre) > 150:
        nombre = (base[:140] + "." + extension[:9]) if punto else nombre[:150]
    return nombre or por_defecto


def leer_leyenda(leyenda: str, carpeta: Path) -> tuple[Path, str]:
    """(dónde guardarlo, el pedido que queda). «guárdalo en documentos» -> (Documentos, «»); «resúmelo» -> (carpeta, «resúmelo»)."""
    m = _GUARDAR_EN.match(leyenda or "")
    if m and plano(m.group("c")) in CARPETAS:
        return Path(CARPETAS[plano(m.group("c"))]).expanduser(), ""
    return carpeta, (leyenda or "").strip()


def marcar_de_internet(ruta: Path) -> None:
    """Zone.Identifier (como un navegador): al abrirlo, Windows sabe que vino de afuera y avisa si es peligroso."""
    try:
        with open(f"{ruta}:Zone.Identifier", "w", encoding="ascii") as f:
            f.write("[ZoneTransfer]\nZoneId=3\nHostUrl=https://t.me/\n")
    except OSError:  # un disco sin NTFS (pendrive FAT): sin marca, el archivo igual queda
        pass


def tamano(bytes_: int) -> str:
    if bytes_ < 2**20:
        return f"{bytes_ / 1024:.0f} KB"
    return f"{bytes_ / 2**20:.1f} MB".replace(".", ",")


def problema_envio(archivos: list[Path]) -> str | None:
    """Por qué no se puede mandar esto (no existe, es una carpeta, es de claves, pesa demasiado), o None."""
    from axiom.secretos import ruta_sensible

    if not archivos:
        return "No hay archivos que mandar."
    faltan = [str(a) for a in archivos if not a.is_file()]
    if faltan:
        return ("No existe (o es una carpeta): " + "; ".join(faltan) + ". No mandé nada: revisa los nombres con "
                "listar_carpeta o archivos_seleccionados.")
    claves = [a.name for a in archivos if ruta_sensible(str(a))]
    if claves:
        return f"No mando archivos de claves ({', '.join(claves)}): no salen del PC."
    pesados = [a.name for a in archivos if a.stat().st_size > ENVIO_MAX]
    if pesados:
        return f"{', '.join(pesados)} pesa(n) más de 50 MB: Telegram no acepta eso por bot."
    return None


async def mandar(bot, chat: str, archivos: list[Path], pie: str = "") -> None:
    """Fotos en álbumes de hasta 10 (Telegram las muestra juntas); lo demás como archivo, de a uno. El pie va en el primero."""
    from telegram import InputMediaPhoto

    fotos = [a for a in archivos if a.suffix.lower() in FOTOS and a.stat().st_size <= FOTO_MAX]
    pie = pie[:1000] or None
    for i in range(0, len(fotos), 10):
        grupo = fotos[i:i + 10]
        if len(grupo) == 1:
            await bot.send_photo(chat, grupo[0].read_bytes(), caption=pie, **ESPERAS)
        else:
            await bot.send_media_group(chat, [InputMediaPhoto(f.read_bytes(), caption=pie if n == 0 else None)
                                              for n, f in enumerate(grupo)], **ESPERAS)
        pie = None
    for archivo in (a for a in archivos if a not in fotos):
        await bot.send_document(chat, archivo.read_bytes(), filename=archivo.name, caption=pie, **ESPERAS)
        pie = None


def que_llego(mensaje) -> tuple[object, str, str] | None:
    """(lo que se baja, nombre para guardarlo, tipo) del mensaje; None si no trae archivo."""
    ahora = f"{datetime.now():%Y%m%d-%H%M%S}"
    if mensaje.document:
        return mensaje.document, mensaje.document.file_name or f"archivo-{ahora}", "documento"
    if mensaje.photo:
        return mensaje.photo[-1], f"foto-{ahora}-{mensaje.message_id}.jpg", "foto"  # la de más resolución
    if mensaje.video:
        return mensaje.video, mensaje.video.file_name or f"video-{ahora}.mp4", "video"
    if mensaje.audio:
        a = mensaje.audio
        nombre = a.file_name or " - ".join(p for p in (a.performer, a.title) if p) or f"audio-{ahora}"
        return a, nombre if "." in nombre else nombre + ".mp3", "audio"
    if mensaje.video_note:
        return mensaje.video_note, f"video-redondo-{ahora}.mp4", "video"
    return None


COMANDOS = [("imagen", "Crear una imagen: /imagen [modelo]: tu prompt (qwen, flux, zimage o el número)"),
            ("editar", "Editar tu última foto: /editar [modelo]: qué cambiarle"),
            ("video", "Crear un video: /video [ltx|minimax]: tu prompt (con foto: desde esa imagen)"),
            ("flujos", "Los flujos de ComfyUI, numerados"),
            ("carpeta", "Ver una carpeta del PC, lo más nuevo primero: /carpeta [descargas|documentos|ruta|número]"),
            ("enviar", "Mandarte archivos de la última /carpeta: /enviar 1-4, /enviar 2,5 o /enviar seleccionados"),
            ("trabajos", "Lo que AXIOM está haciendo y lo pendiente, con botones (cancelar, pausar, integrar…)"),
            ("cancelar", "Cortar lo que AXIOM está haciendo ahora («basta» también sirve)"),
            ("encargos", "Tareas de varios pasos: estado, pausar, seguir, cancelar"),
            ("lab", "Laboratorio de código: /lab <pedido> (copia aislada + pruebas + diff), /lab solo = la lista"),
            ("rutinas", "Rutinas «cuando pase X, haz Y»: /rutinas, /rutinas probar 2, /rutinas activar 2, /rutinas borrar 2"),
            ("dueto", "Compartir Claude Code con un colega (apruebas cada pedido): /dueto, /dueto fin"),
            ("claude", "Sesiones de Claude Code, o /claude <texto> para pedirle algo"),
            ("nueva", "Abrir Claude Code: /nueva [carpeta][: pedido]"),
            ("progreso", "Qué está haciendo Claude Code (últimas acciones)"),
            ("ver", "La pantalla de Claude Code"),
            ("tecla", "Apretar teclas en Claude Code: enter, esc, 1, 2, abajo…"),
            ("usar", "Elegir la sesión de Claude Code: /usar 2"),
            ("centinela", "Modo centinela: /centinela on | off"),
            ("estado", "Panel: Claude Code, descargas, copias, Steam, ComfyUI y PC"),
            ("vigilar", "Avisar cuando termine: /vigilar <carpeta o programa>"),
            ("ayuda", "Qué puedo hacer")]


def teclado(botones):
    """[[(texto, dato)]] -> botones de Telegram bajo el mensaje."""
    if not botones:
        return None
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup([[InlineKeyboardButton(t, callback_data=d[:64]) for t, d in fila] for fila in botones])


class PuertaTelegram:
    def __init__(self, encolar, bucle, bus=None, carpeta: str | Path | None = None, recibir=None, transcribir=None,
                 claude=None, vigia=None, rutinas=None, dueto=None, ejecutivo=None, laboratorio=None, consola=None):
        """encolar: async (texto, origen) -> respuesta, en el bucle de AXIOM.
        recibir: async (rutas, pedido) -> respuesta o None: avisa en el HUD y, si hay pedido, lo hace con los archivos.
        transcribir: async (ruta de audio) -> texto: para las notas de voz.
        claude: axiom.claude_code.ClaudeCode; vigia: axiom.vigia.Vigia (modo centinela);
        rutinas: axiom.rutinas.Rutinas; dueto: axiom.dueto.Dueto; ejecutivo: axiom.ejecutivo.Ejecutivo (encargos);
        laboratorio: axiom.laboratorio.Laboratorio; consola: la app (trabajos() y cancelar_remoto(), para /trabajos)."""
        self._rutinas, self._dueto = rutinas, dueto
        self._ejecutivo, self._laboratorio, self._consola = ejecutivo, laboratorio, consola
        self._aprobaciones: dict[str, tuple] = {}  # token -> (futuro, bucle, texto) de un botón Aprobar pendiente
        self._charla: dict[int, int] = {}  # mensaje del dueto que te llegó -> chat del invitado (responderlo = contestarle)
        self._encolar = encolar
        self._bucle = bucle
        self._bus = bus
        self._recibir = recibir
        self._transcribir = transcribir
        self._claude = claude
        self._vigia = vigia
        self.carpeta = Path(carpeta).expanduser() if carpeta else carpetas.carpeta("telegram_recibidos")
        self._permitido = os.environ.get("TELEGRAM_ALLOWED_CHAT_ID", "").strip()
        self._albumes: dict[str, dict] = {}
        self._carpeta: Path | None = None  # la última que miraste con /carpeta, y lo que mostró (los números de /enviar)
        self._listado: list[Path] = []
        self._app = None
        self._bucle_tg: asyncio.AbstractEventLoop | None = None
        self.ultimo_id = 0  # el mensaje más nuevo del chat (tuyo o de AXIOM): el panel del centinela va siempre abajo

    def iniciar(self) -> bool:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        if not token:
            return False
        threading.Thread(target=self._correr, args=(token,), daemon=True, name="telegram").start()
        return True

    @property
    def activo(self) -> bool:
        """Puede escribirte: el bot arrancó y sabe cuál es tu chat."""
        return bool(self._app and self._bucle_tg and self._permitido)

    def aplicacion(self, token: str):
        """El bot con sus manejadores: texto, comandos, botones, notas de voz y archivos."""
        from telegram import Update
        from telegram.ext import (Application, CallbackQueryHandler, CommandHandler, MessageHandler, TypeHandler,
                                  filters)

        app = Application.builder().token(token).concurrent_updates(True).post_init(self._al_arrancar).build()
        app.add_handler(TypeHandler(Update, self._portero), group=-1)  # invitados del dueto y /unirme, antes que todo
        app.add_handler(CommandHandler(["start", "ayuda"], self._inicio))
        app.add_handler(CommandHandler("rutinas", self._cmd_rutinas))
        app.add_handler(CommandHandler("dueto", self._cmd_dueto))
        app.add_handler(CommandHandler("trabajos", self._cmd_trabajos))
        app.add_handler(CommandHandler("cancelar", self._cmd_cancelar))
        app.add_handler(CommandHandler("encargos", self._cmd_encargos))
        app.add_handler(CommandHandler("lab", self._cmd_lab))
        app.add_handler(CommandHandler(["imagen", "editar", "video", "flujos"], self._cmd_comfy))
        app.add_handler(CommandHandler("carpeta", self._cmd_carpeta))
        app.add_handler(CommandHandler("enviar", self._cmd_enviar))
        app.add_handler(CommandHandler("claude", self._cmd_claude))
        app.add_handler(CommandHandler("nueva", self._cmd_nueva))
        app.add_handler(CommandHandler("progreso", self._cmd_progreso))
        app.add_handler(CommandHandler("ver", self._cmd_ver))
        app.add_handler(CommandHandler("tecla", self._cmd_tecla))
        app.add_handler(CommandHandler("usar", self._cmd_usar))
        app.add_handler(CommandHandler("centinela", self._cmd_centinela))
        app.add_handler(CommandHandler("estado", self._cmd_estado))
        app.add_handler(CommandHandler("vigilar", self._cmd_vigilar))
        app.add_handler(CallbackQueryHandler(self._boton))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self._mensaje))
        app.add_handler(MessageHandler(filters.VOICE, self._voz))
        app.add_handler(MessageHandler(filters.Document.ALL | filters.PHOTO | filters.VIDEO | filters.AUDIO
                                       | filters.VIDEO_NOTE, self._archivo))
        app.add_error_handler(self._fallo)
        return app

    async def _fallo(self, update, contexto) -> None:
        """Un manejador que se cayó (p. ej. la respuesta no alcanzó a salir): queda en el registro y, si se puede, te
        avisa en el chat. Antes se perdía en silencio (30/10: un pedido por Telegram se respondió solo en el PC)."""
        error = contexto.error
        if self._bus:
            self._bus.emitir("error", texto=f"Telegram: {type(error).__name__}: {error}")
        mensaje = getattr(update, "effective_message", None)
        if mensaje is not None:
            try:
                await mensaje.reply_text(f"⚠️ Algo falló al responderte ({type(error).__name__}). Intenta de nuevo.")
            except Exception:
                pass  # sin red hacia Telegram: queda en el registro del PC

    def _correr(self, token: str) -> None:
        asyncio.set_event_loop(asyncio.new_event_loop())
        self._app = self.aplicacion(token)
        self._app.run_polling(close_loop=False, stop_signals=None)  # hilo secundario: sin señales

    async def _al_arrancar(self, app) -> None:
        self._bucle_tg = asyncio.get_running_loop()
        if self._dueto is not None:
            self._dueto.bot_usuario = lambda: app.bot.username or ""
            self._dueto.avisar_invitado = lambda chat, texto: self.avisar(texto, chat=chat)
        try:
            await app.bot.set_my_commands(COMANDOS)  # el menú «/» de Telegram
        except Exception:
            pass

    # ---------- AXIOM te escribe (desde cualquier hilo) ----------

    def _en_telegram(self, corrutina, espera: float = 20):
        """Corre una llamada del bot en su hilo y espera el resultado. None si no salió (sin internet, sin bot)."""
        if not self.activo:
            corrutina.close()
            return None
        futuro = asyncio.run_coroutine_threadsafe(corrutina, self._bucle_tg)
        if threading.current_thread().name == "telegram":
            return None  # desde el hilo del bot no se puede esperar: saldría igual, sin id
        try:
            return futuro.result(espera)
        except Exception as e:
            if "not modified" not in str(e).lower() and self._bus:  # editar con el mismo texto: no es un error
                self._bus.emitir("error", texto=f"Telegram: {e}")
            return None

    def _visto(self, mensaje) -> int | None:
        if mensaje is None:
            return None
        self.ultimo_id = max(self.ultimo_id, mensaje.message_id)
        return mensaje.message_id

    def avisar(self, texto: str, botones=None, silencioso: bool = False, chat=None) -> int | None:
        """Te manda un mensaje (o al chat de un invitado del dueto). Devuelve su id (para editarlo o saber a qué
        respondes), o None."""
        if not self.activo:
            return None
        mensaje = self._en_telegram(self._app.bot.send_message(
            chat or self._permitido, texto[:4096] or "…", reply_markup=teclado(botones), disable_notification=silencioso))
        return self._visto(mensaje) if chat is None else getattr(mensaje, "message_id", None)

    async def _enviar(self, texto: str, botones=None, chat=None) -> int | None:
        """avisar() desde cualquier bucle: el de AXIOM (se espera en otro hilo) o el del bot (directo)."""
        if threading.current_thread().name != "telegram":
            return await asyncio.to_thread(self.avisar, texto, botones, False, chat)
        mensaje = await self._app.bot.send_message(chat or self._permitido, texto[:4096] or "…",
                                                   reply_markup=teclado(botones))
        return self._visto(mensaje) if chat is None else mensaje.message_id

    async def aprobar(self, texto: str, espera: float = ESPERA_APROBACION) -> bool:
        """Botones ✅ Aprobar / ❌ Rechazar en tu Telegram. Cada pedido lleva su propio token: el botón sirve una sola vez
        y solo en tu chat. False si lo rechazas, si se vence o si Telegram no anda."""
        if not self.activo:
            return False
        token = secrets.token_urlsafe(8)
        bucle = asyncio.get_running_loop()
        futuro = bucle.create_future()
        self._aprobaciones[token] = (futuro, bucle, texto)
        try:
            mensaje = await self._enviar(texto, [[("✅ Aprobar", f"ap:si:{token}"), ("❌ Rechazar", f"ap:no:{token}")]])
            if mensaje is None:
                return False
            try:
                return await asyncio.wait_for(futuro, espera)
            except asyncio.TimeoutError:
                vencido = texto + "\n\n⌛ Venció sin respuesta: no lo hice."
                if threading.current_thread().name == "telegram":
                    await self._app.bot.edit_message_text(vencido, chat_id=self._permitido, message_id=mensaje)
                else:
                    await asyncio.to_thread(self.editar, mensaje, vencido)
                return False
        finally:
            self._aprobaciones.pop(token, None)

    def _decidir(self, token: str, si: bool) -> str | None:
        """Un botón Aprobar / Rechazar: le contesta al que espera (en su bucle). El texto del pedido, o None si venció."""
        datos = self._aprobaciones.get(token)
        if datos is None:
            return None
        futuro, bucle, texto = datos
        bucle.call_soon_threadsafe(lambda: futuro.done() or futuro.set_result(si))
        return texto

    def editar(self, mensaje_id: int, texto: str, botones=None) -> bool:
        if not self.activo:
            return False
        return self._en_telegram(self._app.bot.edit_message_text(
            texto[:4096], chat_id=self._permitido, message_id=mensaje_id, reply_markup=teclado(botones))) is not None

    def borrar(self, mensaje_id: int) -> None:
        if self.activo:
            self._en_telegram(self._app.bot.delete_message(self._permitido, mensaje_id))

    def video(self, datos: bytes, pie: str = "", botones=None) -> int | None:
        """Un video (hasta 50 MB por bot), que se puede ver sin bajarlo entero."""
        if not self.activo:
            return None
        return self._visto(self._en_telegram(self._app.bot.send_video(
            self._permitido, datos, caption=pie[:1024] or None, reply_markup=teclado(botones), supports_streaming=True,
            read_timeout=120, write_timeout=300), espera=360))

    def audio(self, datos: bytes, pie: str = "", nombre: str = "audio.mp3", botones=None) -> int | None:
        """Un audio (lo que hizo ACE en ComfyUI): se escucha ahí mismo en Telegram."""
        if not self.activo:
            return None
        return self._visto(self._en_telegram(self._app.bot.send_audio(
            self._permitido, datos, caption=pie[:1024] or None, filename=nombre, reply_markup=teclado(botones),
            read_timeout=120, write_timeout=300), espera=360))

    def foto(self, datos: bytes, pie: str = "", botones=None) -> int | None:
        if not self.activo:
            return None
        return self._visto(self._en_telegram(self._app.bot.send_photo(
            self._permitido, datos, caption=pie[:1024] or None, reply_markup=teclado(botones), **ESPERAS), espera=200))

    async def _autorizado(self, update) -> bool:
        chat = str(update.effective_chat.id)
        mensaje = getattr(update, "effective_message", None) or update.message  # en un botón, el mensaje del botón
        self.ultimo_id = max(self.ultimo_id, getattr(mensaje, "message_id", 0) or 0)
        if self._permitido and chat == self._permitido:
            return True
        await mensaje.reply_text(f"No autorizado. Tu chat_id es {chat}: ponlo en Configuración > Claves > "
                                 "Telegram > «Tu chat_id» y reinicia AXIOM.")
        if self._bus:
            self._bus.emitir("error", texto=f"Telegram: mensaje rechazado del chat {chat}")
        return False

    async def _en_axiom(self, corrutina):
        """Corre algo en el bucle de AXIOM (otro hilo) y espera el resultado desde el de Telegram."""
        return await asyncio.wrap_future(asyncio.run_coroutine_threadsafe(corrutina, self._bucle))

    async def _responder(self, mensaje, texto: str, botones=None) -> None:
        trozos = [texto[i:i + 4000] for i in range(0, max(len(texto), 1), 4000)]  # Telegram corta en 4096 caracteres
        for n, trozo in enumerate(trozos):
            extra = {"reply_markup": teclado(botones)} if botones and n == len(trozos) - 1 else {}
            self._visto(await mensaje.reply_text(trozo or "(sin respuesta)", **extra))

    async def _inicio(self, update, _contexto) -> None:
        if await self._autorizado(update):
            await self._responder(update.effective_message,
                "Hola, soy AXIOM. Puedes escribirme o mandarme una nota de voz con un pedido, y mandarme archivos o "
                f"fotos: quedan en el PC ({self.carpeta}). Si escribes algo junto al archivo («resúmelo», «guárdalo "
                "en documentos»), lo hago. Para fotos sin compresión, mándalas como «archivo».\n\n"
                "Claude Code: /claude <pedido> se lo escribo en su terminal y aprieto Enter; te aviso cuando termine "
                "o si pide permiso (con botones Sí / No). Responde a un aviso para seguir con esa sesión. "
                "/nueva abre una sesión nueva (/nueva ventas: haz una lista de…). También: «dile a Claude que…» "
                "o «abre Claude Code en ventas».\n\n"
                "Me voy del PC: /centinela on y te voy contando Claude Code, descargas, copias del Explorador, Steam, "
                "ComfyUI y el PC en un panel que se actualiza solo. /vigilar <carpeta o programa> avisa cuando termine.\n\n"
                + "\n".join(f"/{c} · {d}" for c, d in COMANDOS))

    async def _hilo(self, funcion, *args):
        """Algo que bloquea (escribir en la consola, leer archivos) sin frenar al bot. Los ValueError/OSError se
        devuelven como texto: son mensajes para ti («no hay sesiones», «esa sesión no tiene consola»)."""
        try:
            return await asyncio.to_thread(funcion, *args)
        except SinElegir as e:  # una pregunta («¿en cuál sesión?»), no un error: tu próximo mensaje la contesta
            return str(e)
        except (ValueError, OSError) as e:
            return f"⚠️ {e}"

    async def _mensaje(self, update, _contexto) -> None:
        if not await self._autorizado(update):
            return
        from axiom.rapido import es_cancelacion
        from axiom.relevo import RELEVO

        mensaje = update.message
        if RELEVO.responder_texto(mensaje.text or ""):  # «listo» mientras navegar espera que resuelvas algo
            await self._responder(mensaje, "👍 Sigo con el navegador.")
            return
        if self._consola is not None and es_cancelacion(mensaje.text or ""):  # «basta»: no espera su turno en la cola
            cortado = await self._en_axiom(self._consola.cancelar_remoto())
            await self._responder(mensaje, "⛔ Corté lo que estaba haciendo." if cortado else "No estaba haciendo nada.")
            return
        respondido = mensaje.reply_to_message
        if respondido and respondido.message_id in self._charla:  # le contestas a un invitado del dueto
            chat = self._charla[respondido.message_id]
            if self._dueto is None or chat not in self._dueto.invitados:
                await self._responder(mensaje, "Esa persona ya no está en el dueto.")
                return
            await self._enviar(f"💬 Anfitrión: {mensaje.text or ''}", chat=chat)
            await self._responder(mensaje, "✉️ Enviado.")
            return
        sesion = self._claude.sesion_de_mensaje(respondido.message_id) if respondido and self._claude else None
        if sesion:  # respondiste a un aviso de Claude Code: va directo a esa sesión
            await self._responder(mensaje, await self._hilo(self._claude.escribir, mensaje.text or "", sesion, "telegram"))
            return
        if pide_captura(mensaje.text or ""):
            await self._mandar_captura(mensaje)
            return
        await self._responder(mensaje, await self._en_axiom(self._encolar(mensaje.text or "", "telegram")))

    async def _con_captura(self, mensaje, texto: str, citar: bool = True) -> None:
        """Una respuesta con la captura del PC encima (botón «Actualizar», pedido 2026-10-31): la foto con el texto de
        pie si cabe; si no, la foto y el texto aparte. Sin captura (pantalla bloqueada), solo el texto."""
        from axiom.avisos import PIE_MAX, captura_jpeg

        foto = await asyncio.to_thread(captura_jpeg)
        if foto is None:
            await self._responder(mensaje, f"{texto}\n\n(No pude capturar la pantalla: ¿está bloqueada o en reposo?)")
            return
        cabe = len(texto) <= PIE_MAX
        self._visto(await mensaje.reply_photo(foto, caption=texto if cabe else f"🖥️ Tu pantalla · {datetime.now():%H:%M}",
                                              do_quote=citar, **ESPERAS))
        if not cabe:
            await self._responder(mensaje, texto)

    async def _mandar_captura(self, mensaje) -> None:
        """«Mándame una captura»: la pantalla al tiro, sin cerebro. El 30/10 fue al cerebro, Gemini dio 400 y el modelo
        local (sin las herramientas de Telegram) contestó que no podía."""
        from axiom.avisos import captura_jpeg

        foto = await asyncio.to_thread(captura_jpeg)
        if foto is None:
            await self._responder(mensaje, "No pude capturar la pantalla (¿está bloqueada o el PC en reposo?).")
            return
        self._visto(await mensaje.reply_photo(foto, caption=f"🖥️ Tu pantalla · {datetime.now():%H:%M}", **ESPERAS))

    # ---------- comandos de Claude Code y del modo centinela ----------

    async def _sin(self, update, que: str) -> bool:
        objeto = {"claude": self._claude, "vigia": self._vigia, "rutinas": self._rutinas, "dueto": self._dueto,
                  "ejecutivo": self._ejecutivo, "laboratorio": self._laboratorio, "consola": self._consola}[que]
        if objeto is None:
            await update.message.reply_text("Eso no está disponible en esta instancia de AXIOM.")
            return True
        return False

    async def _cmd_claude(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "claude"):
            return
        texto = " ".join(contexto.args or []).strip()
        if not texto:
            await self._responder(update.message, await self._hilo(self._claude.estado_claude_code)
                                  + "\n\n/claude <texto> para pedirle algo · /usar N para elegir la sesión")
            return
        await self._responder(update.message, await self._hilo(self._claude.escribir, texto, "", "telegram"))

    async def _cmd_comfy(self, update, contexto) -> None:
        """/imagen qwen: …, /editar flux: …, /video ltx: …, /flujos: van al núcleo como la orden escrita («imagen con
        qwen: …», axiom/gpu_comfy.orden_comfy), que no pasa por el cerebro: tu prompt llega tal cual."""
        if not await self._autorizado(update):
            return
        comando = (update.message.text or "").split()[0].lstrip("/").split("@")[0].lower()
        resto = " ".join(contexto.args or []).strip()
        if comando == "flujos":
            texto = "flujos"
        elif not resto:
            await update.message.reply_text(f"Escribe tu prompt: /{comando} [modelo]: lo que quieres. Los modelos y "
                                            "flujos están en /flujos.")
            return
        else:
            verbo = {"imagen": "imagen", "editar": "edita", "video": "video"}[comando]
            texto = f"{verbo} {resto}" if ":" in resto else f"{verbo}: {resto}"
        await self._responder(update.message, await self._en_axiom(self._encolar(texto, "telegram")))

    # ---------- carpetas del PC: /carpeta y /enviar (sin cerebro: al tiro y sin adivinar nombres) ----------

    def ver_carpeta(self, que: str = "") -> str:
        """/carpeta descargas | ruta | 3 (entra a la carpeta 3 del último listado) | .. (sube). Vacío = Descargas."""
        from axiom import explorador

        que = que.strip()
        if que.isdigit() and self._listado:
            carpeta = self._elegidos(que)[0]
            if carpeta.is_file():
                raise ValueError(f"El {que} es un archivo ({carpeta.name}): /enviar {que} te lo manda.")
        elif que == "..":
            carpeta = (self._carpeta or explorador.resolver("descargas")).parent
        else:
            carpeta = explorador.resolver(que or "descargas")
        if not carpeta.is_dir():
            raise ValueError(f"No existe la carpeta {carpeta}.")
        items = explorador.listar(carpeta, "recientes")
        self._carpeta, self._listado = carpeta, items[:VER_CARPETA]
        lineas = [f"{n}. {explorador.linea(p)}" for n, p in enumerate(self._listado, 1)]
        mas = f"\n… y {len(items) - VER_CARPETA} más" if len(items) > VER_CARPETA else ""
        return (f"📂 {carpeta} · {len(items)} elementos, lo más nuevo primero:\n" + ("\n".join(lineas) or "(vacía)")
                + mas + "\n\n/enviar 1-3 te los manda · /carpeta N entra a una carpeta · /carpeta .. sube")

    def _elegidos(self, que: str) -> list[Path]:
        """«1-4», «2,5 7» o «seleccionados» -> rutas. Solo números del último /carpeta: nada de adivinar por nombre."""
        from axiom import explorador

        if plano(que.strip()) in ("seleccionados", "seleccionadas", "seleccion"):
            return explorador.seleccionados()
        if not que.strip():
            raise ValueError("¿Cuáles? /enviar 1-4 (números de /carpeta) o /enviar seleccionados (lo marcado en el "
                             "Explorador)")
        if not self._listado:
            raise ValueError("Primero mira una carpeta: /carpeta descargas")
        numeros: list[int] = []
        for parte in re.split(r"[,\s]+", que.strip()):
            rango = re.fullmatch(r"(\d+)-(\d+)", parte)
            if rango:
                numeros += range(int(rango[1]), int(rango[2]) + 1)
            elif parte.isdigit():
                numeros.append(int(parte))
            elif parte:
                raise ValueError("Usa los números de /carpeta: /enviar 1-4, /enviar 2,5 o /enviar seleccionados")
        fuera = [n for n in numeros if not 1 <= n <= len(self._listado)]
        if not numeros or fuera:
            raise ValueError(f"El último /carpeta mostró del 1 al {len(self._listado)}.")
        return [self._listado[n - 1] for n in dict.fromkeys(numeros)]

    async def _cmd_carpeta(self, update, contexto) -> None:
        if await self._autorizado(update):
            await self._responder(update.message, await self._hilo(self.ver_carpeta, " ".join(contexto.args or [])))

    async def _cmd_enviar(self, update, contexto) -> None:
        if not await self._autorizado(update):
            return
        try:
            archivos = await asyncio.to_thread(self._elegidos, " ".join(contexto.args or []))
        except (ValueError, OSError) as e:
            await self._responder(update.message, f"⚠️ {e}")
            return
        problema = problema_envio(archivos)
        if problema:
            await self._responder(update.message, f"⚠️ {problema}")
            return
        await update.message.reply_text(f"Subiendo {len(archivos)} archivo(s)…")
        try:
            await mandar(self._app.bot, self._permitido, archivos)
        except Exception as e:  # sin internet o Telegram lento: se dice, no se cae el bot
            await self._responder(update.message, f"⚠️ No pude mandarlos: {e}")

    # ---------- rutinas y dueto ----------

    async def _cmd_rutinas(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "rutinas"):
            return
        orden = re.fullmatch(r"(borrar|borra|quitar|quita|eliminar|probar|prueba|simular|activar|activa|pausar|pausa)"
                             r"\s+(\d+)", plano(" ".join(contexto.args or [])))
        rutinas = self._rutinas

        def hacer() -> str:
            if orden is None:
                return (rutinas.lista() + "\n\nPara crear una, pídemela: «cuando llegue un PDF a descargas, resúmelo y "
                        "mándamelo». Con pasos fijos: «arma una automatización: cada vez que…».\n"
                        "/rutinas probar N (simula) · /rutinas activar N · /rutinas pausar N · /rutinas borrar N")
            verbo, numero = orden[1], int(orden[2])
            if verbo.startswith(("borr", "quit", "elim")):
                return f"Borré la rutina «{rutinas.borrar(numero)['nombre']}»."
            if verbo.startswith(("prob", "prueb", "simul")):
                return rutinas.probar(numero)
            return rutinas.activar(numero, verbo.startswith("activ"))  # activar desde aquí es tu aprobación explícita
        await self._responder(update.message, await self._hilo(hacer))

    async def _cmd_trabajos(self, update, _contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "consola"):
            return
        resultado = await self._hilo(self._consola.trabajos)
        texto, botones = (resultado, None) if isinstance(resultado, str) else resultado  # str = un error, ya en texto
        await self._responder(update.message, texto, botones or None)

    async def _cmd_cancelar(self, update, _contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "consola"):
            return
        cortado = await self._en_axiom(self._consola.cancelar_remoto())
        await self._responder(update.message, "⛔ Corté lo que estaba haciendo." if cortado else "No estaba haciendo nada.")

    async def _cmd_encargos(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "ejecutivo"):
            return
        partes = contexto.args or []
        if len(partes) >= 1 and plano(partes[0]) in ("pausar", "seguir", "saltar", "cancelar"):
            texto = await self._en_axiom(self._ejecutivo.controlar(" ".join(partes[1:]), partes[0]))
            await self._responder(update.message, texto)
            return
        vivos = [e for e in self._ejecutivo.encargos if e["estado"] in ("en_curso", "pausado")]
        botones = [fila for e in vivos for fila in (self._ejecutivo.botones(e) or [])]
        await self._responder(update.message, self._ejecutivo.lista() + "\n\nPara uno nuevo, pídelo: «encárgate de…».",
                              botones or None)

    async def _cmd_lab(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "laboratorio"):
            return
        pedido = " ".join(contexto.args or []).strip()
        if not pedido:
            await self._responder(update.message, await self._hilo(self._laboratorio.lista))
            return
        await update.message.reply_text("🧪 Preparando la copia aislada y abriendo Claude Code… (unos segundos)")
        await self._responder(update.message, await self._hilo(self._laboratorio.abrir, pedido, ""))

    async def _cmd_dueto(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "dueto"):
            return
        que = " ".join(contexto.args or []).strip()
        if plano(que) in ("fin", "off", "cerrar", "terminar", "termina", "salir"):
            texto = await self._hilo(self._dueto.terminar)
        elif self._dueto.activo:
            texto = self._dueto.estado()
        else:
            texto = await self._hilo(self._dueto.iniciar, que)
        await self._responder(update.message, texto)

    async def _portero(self, update, _contexto) -> None:
        """Antes que cualquier otro manejador (grupo -1): /unirme y los invitados de un dueto. Tu chat y los
        desconocidos siguen de largo (los desconocidos reciben «No autorizado», como siempre)."""
        from telegram.ext import ApplicationHandlerStop

        chat = getattr(update.effective_chat, "id", None)
        if chat is None or self._dueto is None or str(chat) == self._permitido:
            return
        mensaje = update.effective_message
        respuesta = await self.atender_invitado(chat, getattr(update.effective_user, "first_name", "") or "",
                                                (getattr(mensaje, "text", None) or "").strip())
        if respuesta is None:
            return
        if respuesta and mensaje is not None:
            await mensaje.reply_text(respuesta[:4096])
        raise ApplicationHandlerStop  # un invitado nunca llega a los comandos ni al cerebro de AXIOM

    async def atender_invitado(self, chat: int, nombre: str, texto: str) -> str | None:
        """Lo que puede hacer alguien que no eres tú: /unirme a un dueto y, ya dentro, solo lo del dueto. La respuesta
        para el invitado («» = nada que responder), o None si no es asunto del dueto."""
        from axiom.dueto import AYUDA

        dueto = self._dueto
        comando = texto.split()[0].split("@")[0].lower() if texto.startswith("/") else ""
        if comando == "/unirme":
            try:
                respuesta = dueto.unir(chat, nombre, texto.partition(" ")[2])
            except ValueError as e:
                return f"⚠️ {e}"
            await self._enviar(f"👥 {dueto.invitados[chat]} se unió al dueto («{dueto.nombre_sesion}»).",
                               [[("🚪 Sacarlo", f"du:fuera:{chat}")]])
            return respuesta
        if chat not in dueto.invitados:
            return None
        quien = dueto.invitados[chat]
        if comando == "/salir":
            dueto.salir(chat)
            await self._enviar(f"👋 {quien} salió del dueto.")
            return "Saliste del dueto."
        if comando in ("/ver", "/progreso"):
            try:
                if comando == "/ver":
                    return await asyncio.to_thread(self._claude.pantalla, dueto.sesion)
                return await asyncio.to_thread(lambda: self._claude.progreso(self._claude.elegir(dueto.sesion)))
            except (ValueError, OSError) as e:
                return f"⚠️ {e}"
        pedido = dueto.pedido_a_claude(texto)
        if pedido is not None:
            if not pedido:
                return "Escribe el pedido así: @claude corre los tests"
            if chat in dueto.ocupados:
                return "Ya tienes un pedido esperando la aprobación del anfitrión."
            dueto.ocupados.add(chat)
            asyncio.get_running_loop().create_task(self._pedido_de_invitado(chat, quien, pedido))
            return "⏳ Se lo mandé al anfitrión para que lo apruebe."
        if not texto or comando:
            return AYUDA
        mensaje = await self._enviar(f"💬 {quien} (dueto): {texto}\n↩️ Responde a este mensaje para contestarle.")
        if mensaje:
            self._charla[mensaje] = chat
        return ""

    async def _pedido_de_invitado(self, chat: int, quien: str, pedido: str) -> None:
        """Modo de aprobación estricta: nada del invitado le llega a Claude sin tu ✅."""
        dueto = self._dueto
        try:
            if not await self.aprobar(f"👥 Dueto · {quien} quiere pedirle a Claude Code («{dueto.nombre_sesion}»):"
                                      f"\n\n«{pedido}»"):
                await self._enviar("❌ El anfitrión no lo aprobó.", chat=chat)
                return
            texto = await self._hilo(self._claude.escribir, pedido, dueto.sesion, "dueto")
            await self._enviar(texto if texto.startswith("⚠️") else f"✅ Aprobado. {texto}", chat=chat)
        finally:
            dueto.ocupados.discard(chat)

    async def _cmd_nueva(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "claude"):
            return
        await update.message.reply_text("Abriendo Claude Code en el PC… (unos segundos)")
        await self._responder(update.message, await self._hilo(self._claude.nueva, " ".join(contexto.args or []), "telegram"))

    async def _cmd_progreso(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "claude"):
            return
        cual = " ".join(contexto.args or [])
        await self._responder(update.message, await self._hilo(lambda: self._claude.progreso(self._claude.elegir(cual))))

    async def _cmd_ver(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "claude"):
            return
        await self._responder(update.message, await self._hilo(self._claude.pantalla, " ".join(contexto.args or [])))

    async def _cmd_tecla(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "claude"):
            return
        await self._responder(update.message, await self._hilo(self._claude.teclas, list(contexto.args or [])))

    async def _cmd_usar(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "claude"):
            return

        def usar(cual: str) -> str:
            s = self._claude.elegir(cual)
            self._claude.actual = s.id
            return f"Listo: lo que mandes con /claude va a {s.nombre}."
        await self._responder(update.message, await self._hilo(usar, " ".join(contexto.args or [])))

    async def _cmd_centinela(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "vigia"):
            return
        apagar = plano(" ".join(contexto.args or [])) in ("off", "apagar", "no", "desactivar", "0")
        await self._responder(update.message, await self._hilo(self._vigia.activar, not apagar))

    async def _cmd_estado(self, update, _contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "vigia"):
            return
        await self._responder(update.message, await self._hilo(self._vigia.panel))

    async def _cmd_vigilar(self, update, contexto) -> None:
        if not await self._autorizado(update) or await self._sin(update, "vigia"):
            return
        await self._responder(update.message, await self._hilo(self._vigia.vigilar, " ".join(contexto.args or [])))

    async def _boton(self, update, _contexto) -> None:
        """Botones bajo los avisos: cc:<si|no|ver|prog>:<sesión> (Claude Code), vg:<actualizar|apagar> (centinela),
        ap:<si|no>:<token> (aprobar una acción), rv:<si|no> (tomar el control del navegador), du:fuera:<chat> (dueto)."""
        consulta = update.callback_query
        if not await self._autorizado(update):
            return
        await consulta.answer()
        grupo, _, resto = (consulta.data or "").partition(":")
        accion, _, sesion = resto.partition(":")
        if grupo == "ap":
            texto = self._decidir(sesion, accion == "si")
            final = "⌛ Ya venció: no se hizo." if texto is None else \
                "✅ Aprobado." if accion == "si" else "❌ Rechazado: no lo hice."
            await consulta.edit_message_text(f"{texto or consulta.message.text or ''}\n\n{final}")
            return
        if grupo == "rv":
            from axiom.relevo import RELEVO

            hubo = RELEVO.responder(accion == "si")
            await consulta.edit_message_reply_markup(None)
            await self._responder(consulta.message, "Ya no estaba esperando." if not hubo else
                                  "👍 Sigo con el navegador." if accion == "si" else "Ok, lo dejo ahí.")
            return
        if grupo == "tr" and self._consola is not None:  # /trabajos: cortar el pedido en curso
            cortado = await self._en_axiom(self._consola.cancelar_remoto())
            await consulta.edit_message_reply_markup(None)
            await self._responder(consulta.message, "⛔ Corté lo que estaba haciendo." if cortado else "Ya había terminado.")
            return
        if grupo == "en" and self._ejecutivo is not None:  # encargos: en:<pausar|seguir|saltar|cancelar>:<id>
            texto = await self._en_axiom(self._ejecutivo.controlar(sesion, accion))
            await consulta.edit_message_reply_markup(None)
            await self._responder(consulta.message, texto)
            return
        if grupo == "lb" and self._laboratorio is not None:  # laboratorio: lb:<integrar|diff|descartar>:<id>
            hacer = {"integrar": self._laboratorio.integrar, "diff": self._laboratorio.diff,
                     "descartar": self._laboratorio.descartar}.get(accion)
            if hacer is None:
                return
            if accion != "diff":
                await consulta.edit_message_reply_markup(None)  # integrar o descartar: una sola vez
            await self._responder(consulta.message, await self._hilo(hacer, sesion))
            return
        if grupo == "du" and self._dueto is not None and sesion.lstrip("-").isdigit():
            quien = self._dueto.salir(int(sesion))
            await consulta.edit_message_reply_markup(None)
            if quien:
                await self._enviar("👋 El anfitrión te sacó del dueto.", chat=int(sesion))
            await self._responder(consulta.message, f"Saqué a {quien} del dueto." if quien else "Ya no estaba.")
            return
        con_foto = False  # el botón «Actualizar» del panel: con la captura del PC (pedido 31/10)
        if grupo == "cc" and self._claude:
            if accion in ("si", "no"):
                texto = await self._hilo(self._claude.teclas, ["enter" if accion == "si" else "esc"], sesion)
                await consulta.edit_message_reply_markup(None)  # ya respondido: sin botones para no apretarlo dos veces
                if not texto.startswith("⚠️"):
                    texto = "✅ Permitido: Claude sigue." if accion == "si" else \
                        "❌ Rechazado. Claude espera que le digas qué hacer: responde al aviso de arriba o usa /claude."
            elif accion == "ver":
                texto = await self._hilo(self._claude.pantalla, sesion)
            else:
                texto = await self._hilo(lambda: self._claude.progreso(self._claude.elegir(sesion)))
        elif grupo == "vg" and self._vigia:
            if accion == "apagar":
                texto = await self._hilo(self._vigia.activar, False)
            elif self._vigia.activo:
                # La pantalla y, debajo, el panel de nuevo (sale abajo porque ya no es el último mensaje), forzado: con
                # el mismo texto Telegram no edita nada y el botón parecía muerto (30/10).
                await self._con_captura(consulta.message, f"🖥️ Tu pantalla · {datetime.now():%H:%M:%S}", citar=False)
                await self._hilo(self._vigia.refrescar, False, None, True)
                return
            else:  # un panel viejo (el modo se apagó o AXIOM se reinició): igual te muestra cómo va el PC
                con_foto, texto = True, await self._hilo(self._vigia.panel) + "\n\nEl modo centinela está apagado: /centinela on"
        else:
            return
        if con_foto:
            await self._con_captura(consulta.message, texto.strip() or "Listo.")
            return
        await self._responder(consulta.message, texto.strip() or "Listo.")

    async def _voz(self, update, _contexto) -> None:
        """Nota de voz = un pedido hablado: se transcribe en el PC y se responde aquí."""
        if not await self._autorizado(update):
            return
        mensaje = update.message
        if self._transcribir is None:
            await mensaje.reply_text("Las notas de voz no están disponibles: escríbeme el pedido.")
            return
        self.carpeta.mkdir(parents=True, exist_ok=True)
        ruta = self.carpeta / f".nota-de-voz-{mensaje.message_id}.ogg"
        try:
            await (await mensaje.voice.get_file()).download_to_drive(custom_path=ruta)
            texto = await self._en_axiom(self._transcribir(ruta))
        except Exception as e:
            await mensaje.reply_text(f"No pude escuchar la nota de voz: {e}")
            return
        finally:
            ruta.unlink(missing_ok=True)  # la nota de voz era un pedido, no un archivo para guardar
        if not texto:
            await mensaje.reply_text("No entendí la nota de voz. ¿Me la repites o la escribes?")
            return
        respuesta = await self._en_axiom(self._encolar(texto, "telegram"))
        await self._responder(mensaje, f"🎙️ «{texto}»\n\n{respuesta}")

    async def _archivo(self, update, _contexto) -> None:
        if not await self._autorizado(update):
            return
        mensaje = update.message
        llegado = que_llego(mensaje)
        if llegado is None:
            return
        archivo, nombre, tipo = llegado
        if (archivo.file_size or 0) > LIMITE_BOT:
            await mensaje.reply_text(f"«{nombre}» pesa {tamano(archivo.file_size)}: Telegram no deja que un bot baje "
                                     "más de 20 MB. Compártelo como enlace (Drive, OneDrive) y te lo abro desde el PC.")
            return
        album = mensaje.media_group_id
        leyenda = mensaje.caption or (self._albumes[album]["leyenda"] if album in self._albumes else "")
        carpeta, pedido = leer_leyenda(leyenda, self.carpeta)
        carpeta.mkdir(parents=True, exist_ok=True)
        ruta = ruta_libre(carpeta / nombre_seguro(nombre, f"{tipo}-{datetime.now():%Y%m%d-%H%M%S}"))
        try:
            await (await archivo.get_file()).download_to_drive(custom_path=ruta)
        except Exception as e:  # sin internet, o el archivo ya no está en Telegram
            await mensaje.reply_text(f"No pude bajar «{nombre}»: {e}")
            return
        marcar_de_internet(ruta)
        if album:  # el álbum se responde una vez, cuando llegaron todas
            grupo = self._albumes.setdefault(album, {"rutas": [], "leyenda": leyenda, "carpeta": carpeta, "pedido": pedido})
            grupo["rutas"].append(ruta)
            if mensaje.caption:
                grupo.update(leyenda=leyenda, carpeta=carpeta, pedido=pedido)
            if len(grupo["rutas"]) == 1:
                asyncio.get_running_loop().create_task(self._cerrar_album(album, mensaje))
            return
        await self._entregar(mensaje, [ruta], pedido)

    async def _cerrar_album(self, album: str, mensaje) -> None:
        await asyncio.sleep(ESPERA_ALBUM)
        grupo = self._albumes.pop(album)
        await self._entregar(mensaje, grupo["rutas"], grupo["pedido"])

    async def _entregar(self, mensaje, rutas: list[Path], pedido: str) -> None:
        """Avisa dónde quedó, y si venía un pedido («resúmelo», «ábrelo»), lo hace y responde aquí."""
        total = sum(r.stat().st_size for r in rutas)
        donde = str(rutas[0].parent).replace(str(Path.home()), "~")
        aviso = (f"✅ Guardado en el PC: {donde}\\{rutas[0].name} ({tamano(total)})" if len(rutas) == 1
                 else f"✅ {len(rutas)} archivos guardados en el PC: {donde} ({tamano(total)})")
        if any(r.suffix.lower() in PELIGROSOS for r in rutas):
            aviso += "\n⚠️ Es un programa o script: lo guardé, pero no lo abro. Revísalo antes de ejecutarlo."
        respuesta = None
        if _ABRIR.match(pedido or ""):
            pedido, abrir = "", [r for r in rutas if r.suffix.lower() not in PELIGROSOS]
            for ruta in abrir[:5]:
                os.startfile(ruta)
            aviso += f"\nAbierto en el PC ({len(abrir[:5])})." if abrir else ""
        if self._recibir is not None:
            respuesta = await self._en_axiom(self._recibir(rutas, pedido))
        await self._responder(mensaje, aviso + (f"\n\n{respuesta}" if respuesta else ""))
