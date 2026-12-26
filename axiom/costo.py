"""¿Un clic o una tecla puede costar algo? Se mira el nombre del botón y la app de adelante, sin modelo.

Portado de opensky (app/controls/cost.js, MIT, © Saad Kamal y colaboradores de Opensky), con más palabras en
español. El modelo puede pedir un clic en «Eliminar» sin decir que borra: esto lo detecta igual y el revisor
(axiom/revisor.py) pide tu confirmación aunque estés en modo automático. Solo agrega preguntas, nunca las quita."""
import re

# El primero que calza gana: el orden va del más caro al más barato.
_PALABRAS = {
    "pagar": [
        r"pay(?:ment)?", "buy", "purchase", r"check ?out", "subscribe", "donate", "transfer", "withdraw", "bid",
        r"book(?: (?:now|it|this|room|flight|ticket|table).*)?", "reserve", r"order(?: now)?$",
        r"(?:place|complete|submit|confirm) (?:your |my |the )?(?:order|booking|payment|purchase)",
        "pagar", "comprar", "pague", "compre", "suscribirse", "suscribirme", "donar", "transferir", "reservar",
        r"finalizar (?:la )?compra", r"ir a pagar", r"realizar (?:el )?pedido", r"confirmar (?:el )?(?:pago|pedido|compra)",
    ],
    "borrar": [
        "delete", "remove", "erase", "trash", "discard", "uninstall", "wipe", "destroy", r"don[’']?t save",
        r"clear (?:all|history|data)", r"empty (?:trash|bin|recycle bin)", r"(?:close|deactivate) account",
        r"reset (?:all|everything|settings|device|this pc)", r"format (?:disk|drive|card)",
        "eliminar", "borrar", "suprimir", "descartar", "desinstalar", r"no guardar",
        r"vaciar (?:la )?papelera", r"borrar (?:todo|historial|datos)", r"(?:cerrar|desactivar) (?:la )?cuenta",
        r"restablecer (?:todo|este equipo|la configuraci[oó]n)", r"formatear",
    ],
    "enviar": [
        "send", "post", "publish", "share", "submit", "tweet", "invite",
        "enviar", "publicar", "compartir", "invitar", "responder a todos", "reenviar",
    ],
    "mover": ["move", "rename", "new folder with selection", "replace", "mover", "renombrar", "cambiar nombre", "reemplazar"],
    "aceptar": [
        "allow", r"authori[sz]e", "approve", "grant", "install", r"sign(?: (?:now|here|document))?$", "deploy", "merge",
        "i agree", "permitir", "autorizar", "aprobar", "conceder", "instalar", "acepto", r"acepto los t[eé]rminos",
        r"firmar", "desplegar",
    ],
}
_PATRONES = [(efecto, re.compile(r"(?<![^\W_])(?:" + "|".join(palabras) + r")(?![^\W_])", re.I))
             for efecto, palabras in _PALABRAS.items()]
# Parecen caros pero solo abren una página u ordenan una lista.
_INOFENSIVOS = re.compile(r"^(?:orders|order (?:by|history)|posts$|bookings$|payments?$|shared|move (?:up|down)|"
                          r"mis pedidos|pedidos$|compras$|historial de (?:compras|pedidos)|ordenar por|compartido)", re.I)

_TERMINALES = re.compile(r"terminal|warp|alacritty|wezterm|^(?:cmd|powershell|pwsh|conhost|wsl|bash|putty|mintty|"
                         r"openconsole|windowsterminal)(?:\.exe)?$|^code(?:\.exe)?$|cursor|windsurf|pycharm|idea64", re.I)
_MENSAJERIA = re.compile(r"whatsapp|telegram|signal|slack|discord|teams|messenger|skype|zoom|outlook|thunderbird", re.I)

QUE_HACE = {"pagar": "paga o compra", "borrar": "borra", "enviar": "envía o publica", "mover": "mueve o reemplaza",
            "aceptar": "acepta, instala o da permisos", "ejecutar": "ejecuta un comando"}


def efecto_del_nombre(nombre: str) -> str | None:
    """«Eliminar cuenta» -> borrar; «Mis pedidos» -> None. El nombre es el del botón (UIA) o lo que pidió el modelo."""
    nombre = (nombre or "").strip()
    if not nombre or _INOFENSIVOS.search(nombre):
        return None
    for efecto, patron in _PATRONES:
        if patron.search(nombre):
            return efecto
    return None


def efecto_de_tecla(combinacion: str, programa: str = "") -> str | None:
    """Enter en una terminal ejecuta, en un chat envía; Ctrl+Enter envía casi en todas partes; Ctrl+V en una terminal
    pega y ejecuta. programa: el .exe de la ventana de adelante (vacío si no se sabe)."""
    tecla = re.sub(r"\s+", "", (combinacion or "").lower())
    if tecla in ("enter", "intro", "space", "espacio"):
        if _TERMINALES.search(programa):
            return "ejecutar"
        return "enviar" if _MENSAJERIA.search(programa) else None
    if tecla.endswith("+enter") and tecla != "shift+enter":
        return "enviar"
    if tecla in ("ctrl+v", "control+v") and _TERMINALES.search(programa):
        return "ejecutar"
    if tecla.endswith("delete") or tecla.endswith("supr"):
        return "borrar" if re.search(r"^explorer(?:\.exe)?$", programa, re.I) or "shift" in tecla else None
    return None
