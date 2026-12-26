"""Que las claves no salgan: lo que devuelve una herramienta se enmascara antes de llegar al modelo (nube) y al registro,
y los archivos de claves no se leen ni se escriben por herramientas (aunque una página web le pida eso al modelo)."""
import fnmatch
import re
import urllib.parse
from pathlib import Path

OCULTO = "[secreto oculto]"
_CLAVES = (
    re.compile(r"AIza[0-9A-Za-z_\-]{35}"),  # Google / Gemini
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}"),  # Anthropic
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),  # OpenAI
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{40,}"),  # GitHub
    re.compile(r"GOCSPX-[A-Za-z0-9_\-]{20,}"),  # secreto OAuth de Google
    re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}"),  # Slack
    re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{35}\b"),  # bot de Telegram
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)"),
    re.compile(r"\bya29\.[0-9A-Za-z_\-]{20,}"),  # token de acceso de Google
    # De ultron-assistant (electron/memory/redact.ts, MIT): JWT y token de bot de Discord.
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"\b[MNO][A-Za-z\d_-]{23,27}\.[\w-]{6}\.[\w-]{27,}"),
)
# «mi contraseña es hola123», «el pin: 4455» dichos de palabra (el patrón de arriba pide un signo = o :).
# Sin «clave»: «la clave es practicar» es español corriente.
_DICHA = re.compile(r"(?i)\b(contraseña|password|passcode|passwd|pin)(\s+(?:es|is|era)\s+|\s*[:=]\s*)\S+")
_TARJETA = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digitos: str) -> bool:
    """El dígito verificador de las tarjetas: separa un número de tarjeta de un teléfono o un RUT largos."""
    total = 0
    for i, d in enumerate(reversed(digitos)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _sin_tarjetas(texto: str) -> str:
    return _TARJETA.sub(lambda m: OCULTO if _luhn(re.sub(r"\D", "", m.group(0))) else m.group(0), texto)
_CLAVE_VALOR = re.compile(r"(?i)\b((?:\w*_)?(?:password|passwd|contraseña|secret|token|api[_-]?key)\w*)(\s*[:=]\s*)(['\"]?)[^\s'\"]{6,}")
_RUTA_SENSIBLE = re.compile(
    r"(?:^|[\\/])(?:\.env(?:\.[\w-]+)?|\.ssh(?:[\\/].*)?|id_(?:rsa|ed25519|ecdsa)(?:\.pub)?|[^\\/]*\.(?:pem|pfx|p12|key)|"
    r"[^\\/]*client_secret[^\\/]*\.json|google_token\.json|\.?credentials(?:\.json)?|\.git-credentials|\.netrc|"
    r"auth\.json|Login Data|Cookies|key4\.db|logins\.json|cookies\.sqlite|data[\\/]navegador(?:[\\/].*)?|"
    r"config[\\/]ajustes\.yaml)$", re.I)
_NOMBRES_CLAVE = (".env", ".env.local", ".ssh", "id_rsa", "id_ed25519", "id_ecdsa", "x.pem", "x.key", "x.pfx", "client_secret.json",
                  "google_token.json", "credentials.json", ".credentials.json", ".git-credentials", ".netrc", "auth.json", "Cookies")


def ocultar(texto: str) -> str:
    for patron in _CLAVES:
        texto = patron.sub(OCULTO, texto)
    texto = _DICHA.sub(lambda m: f"{m.group(1)}{m.group(2)}{OCULTO}", texto)
    return _CLAVE_VALOR.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3)}{OCULTO}", texto)


def es_de_red(ruta: str) -> bool:
    """\\\\servidor\\carpeta: abrirla le manda tus credenciales de Windows a ese equipo."""
    return bool(re.match(r"(?:file:)?[\\/]{2,}(?![\\/])", str(ruta).strip().strip("\"'"), re.I))


def _como_windows(ruta: str) -> str:
    """Windows abre «.env.», «.env » y «.env::$DATA» como .env: se comparan igual."""
    partes = re.split(r"[\\/]+", ruta)
    return "/".join(p if p in (".", "..") or re.fullmatch(r"[A-Za-z]:", p) else p.split(":")[0].rstrip(" .") for p in partes)


def ruta_sensible(ruta: str) -> bool:
    texto = str(ruta).strip().strip("\"'")
    if texto.lower().startswith("file:"):
        texto = urllib.parse.unquote(texto[5:]).lstrip("/")
    formas = [texto]
    if texto and not es_de_red(texto):  # la ruta real: enlaces, «..» y nombres cortos (ENV~1)
        try:
            formas.append(str(Path(texto).expanduser().resolve()))
        except (OSError, ValueError, RuntimeError):
            pass
    return any(_RUTA_SENSIBLE.search(_como_windows(f).rstrip("/")) for f in formas)


def patron_sensible(patron: str) -> bool:
    """¿Un comodín («.en?», «*env», «*.json») alcanza un archivo de claves?"""
    hoja = re.split(r"[\\/]", str(patron).strip().strip("\"'"))[-1]
    alternativas = re.match(r"(.*)\{([^}]*)\}(.*)", hoja)
    hojas = [alternativas[1] + a + alternativas[3] for a in alternativas[2].split(",")] if alternativas else [hoja]
    return any(fnmatch.fnmatch(n.lower(), h.lower()) for h in hojas for n in _NOMBRES_CLAVE)


def nivel_lectura(ruta: str) -> str:
    """Riesgo de leer un archivo: los de claves nunca; los de otro equipo de la red, preguntando."""
    return "bloquear" if ruta_sensible(ruta) else "preguntar" if es_de_red(ruta) else "seguro"


def ocultar_al_guardar(texto: str) -> str:
    """Para lo que queda guardado (memoria y recuerdos): además, los números de tarjeta. No se usa con lo que devuelven
    las herramientas, donde un número de seguimiento largo puede pasar el control de Luhn por azar."""
    return _sin_tarjetas(ocultar(texto))
