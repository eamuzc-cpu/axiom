"""Dueto (el «Claude Duet» de Anthropic, a la manera de AXIOM): compartes una sesión de Claude Code con un colega por
Telegram, en modo de aprobación estricta.

- Tú: /dueto (o «Axi, inicia un dueto») -> AXIOM toma la sesión de Claude Code y te da un código de 6 letras que
  vence en 15 min.
- Tu colega: abre tu bot y manda /unirme <código>. Desde ahí puede:
    @claude <pedido>   te llega con botones Aprobar / Rechazar: nada se le escribe a Claude sin tu sí
    /ver, /progreso    el texto de la terminal y el avance de ESA sesión (nunca capturas de tu pantalla)
    otro texto         chat contigo (le contestas respondiendo a ese mensaje)
  Cuando Claude termina, le llega la respuesta. Nada más: ni tu AXIOM, ni tus archivos, ni otras sesiones.
- /dueto fin lo cierra y saca a todos. Si AXIOM se reinicia, el dueto termina.

Diferencia con Claude Duet: va por Telegram y no por WebRTC directo, así que no es cifrado punto a punto (Telegram ve
los mensajes del dueto). A cambio, tu colega no instala nada y no hay que abrir puertos."""
import hmac
import re
import secrets
import time
from typing import Annotated

from axiom.herramientas import herramienta
from axiom.secretos import ocultar

VALE_S = 900
MAX_INVITADOS = 3
MAX_FALLOS = 5  # intentos de código malos por chat: después se lo ignora
AYUDA = ("@claude <pedido> le escribe a Claude Code (el anfitrión lo aprueba primero) · /ver la terminal · /progreso "
         "el avance · /salir · cualquier otro texto le llega al anfitrión.")
_A_CLAUDE = re.compile(r"^\s*(?:/claude(?:@\w+)?|@claude)\b\s*", re.I)


class Dueto:
    def __init__(self, claude, reloj=time.time):
        self._claude, self._reloj = claude, reloj
        self.sesion: str | None = None  # id de la sesión de Claude Code compartida
        self.nombre_sesion = ""
        self.codigo, self.vence = "", 0.0
        self.invitados: dict[int, str] = {}  # chat de Telegram -> nombre
        self.ocupados: set[int] = set()  # invitados con un pedido esperando tu aprobación
        self._fallos: dict[int, int] = {}
        self.bot_usuario = lambda: ""  # @usuario del bot: lo pone la puerta de Telegram al arrancar
        self.avisar_invitado = None  # (chat, texto) -> None: lo pone la puerta de Telegram

    @property
    def activo(self) -> bool:
        return self.sesion is not None

    def iniciar(self, cual: str = "") -> str:
        if self.activo:
            return f"Ya hay un dueto abierto con «{self.nombre_sesion}». " + self.estado()
        s = self._claude.elegir(cual)  # sin sesión o sin saber cuál: el error (con las opciones) le llega al anfitrión
        self.sesion, self.nombre_sesion = s.id, s.nombre
        self.codigo, self.vence = secrets.token_hex(3).upper(), self._reloj() + VALE_S
        bot = self.bot_usuario()
        enlace = f"https://t.me/{bot}" if bot else "tu bot de Telegram"
        return (f"👥 Dueto abierto con la sesión de Claude Code «{s.nombre}». Pásale esto a tu colega (vale 15 min):\n"
                f"1) Abre {enlace}\n2) Manda: /unirme {self.codigo}\n\n"
                "Cada pedido suyo a Claude te llega para aprobar. /dueto fin lo cierra.")

    def unir(self, chat: int, nombre: str, codigo: str) -> str:
        if self._fallos.get(chat, 0) >= MAX_FALLOS:
            raise ValueError("Demasiados intentos. Pídele al anfitrión que abra otro dueto.")
        if not self.activo or not self.codigo:
            raise ValueError("No hay ningún dueto abierto.")
        if self._reloj() > self.vence or not hmac.compare_digest(codigo.strip().upper(), self.codigo):
            self._fallos[chat] = self._fallos.get(chat, 0) + 1
            raise ValueError("Código inválido o vencido. Pídele uno nuevo al anfitrión.")
        if chat not in self.invitados and len(self.invitados) >= MAX_INVITADOS:
            raise ValueError("El dueto está lleno.")
        self.invitados[chat] = (nombre or "").strip()[:40] or f"Invitado {len(self.invitados) + 1}"
        return f"👋 Entraste al dueto: sesión de Claude Code «{self.nombre_sesion}».\n{AYUDA}"

    def salir(self, chat: int) -> str | None:
        self.ocupados.discard(chat)
        return self.invitados.pop(chat, None)

    def terminar(self) -> str:
        if not self.activo:
            return "No había ningún dueto abierto."
        for chat in list(self.invitados):
            if self.avisar_invitado:
                self.avisar_invitado(chat, "👋 El anfitrión cerró el dueto.")
        cuantos = len(self.invitados)
        self.sesion, self.nombre_sesion, self.codigo, self.vence = None, "", "", 0.0
        self.invitados.clear()
        self.ocupados.clear()
        self._fallos.clear()
        return f"Dueto cerrado ({cuantos} invitado{'s' if cuantos != 1 else ''})."

    def estado(self) -> str:
        if not self.activo:
            return "No hay ningún dueto abierto. /dueto lo abre con tu sesión de Claude Code."
        quienes = ", ".join(self.invitados.values()) or "nadie todavía"
        codigo = f" · código {self.codigo} (vence en {max(0, int(self.vence - self._reloj()) // 60)} min)" \
            if self._reloj() < self.vence else ""
        return f"👥 Dueto con «{self.nombre_sesion}» · invitados: {quienes}{codigo}. /dueto fin lo cierra."

    @staticmethod
    def pedido_a_claude(texto: str) -> str | None:
        """«@claude corre los tests» -> «corre los tests»; un texto sin @claude es chat (None)."""
        m = _A_CLAUDE.match(texto or "")
        return texto[m.end():].strip() if m else None

    # ---------- lo que pasa en la sesión compartida ----------

    def observar(self, evento: str, s) -> None:
        """Hilo de Claude Code: termina, pide permiso o se cae la sesión del dueto -> los invitados lo saben (texto)."""
        if not self.activo or s.id != self.sesion or not self.avisar_invitado:
            return
        if evento == "termino":
            from axiom.claude_code import LARGO_REMOTO

            texto = self._claude.texto_termino(s, LARGO_REMOTO)
        elif evento == "permiso":
            texto = f"⚠️ Claude pide permiso: {s.aviso} (lo decide el anfitrión)"
        else:
            texto = f"❌ Claude se detuvo por un error: {s.error}"
        for chat in list(self.invitados):
            self.avisar_invitado(chat, ocultar(texto))

    # ---------- herramientas (voz y chat del anfitrión) ----------

    @herramienta(riesgo="seguro")
    def iniciar_dueto(self, sesion: Annotated[str, "Número, carpeta o nombre de la sesión de Claude Code; vacío = la "
                                                    "actual"] = "") -> str:
        """Abre un dueto: comparte una sesión de Claude Code con un colega por Telegram, con aprobación del usuario para
        cada pedido del colega. Devuelve el código de invitación."""
        return self.iniciar(sesion)

    @herramienta(riesgo="seguro")
    def terminar_dueto(self) -> str:
        """Cierra el dueto de Claude Code y saca a los invitados."""
        return self.terminar()
