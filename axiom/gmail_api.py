"""Gmail sin Qt: listar, leer y enviar. Lo usan el plugin gmail (núcleo) y la ventana de correo (HUD), cada uno con
su propio cliente de la API (google_cuenta.servicio o nuevo_servicio): el cliente no se comparte entre hilos."""
import base64
import html
import re
from dataclasses import dataclass, field
from datetime import datetime
from email.message import EmailMessage
from email.utils import parseaddr

MAX_CUERPO = 6000  # caracteres del correo que ve el modelo
_DIRECCION = re.compile(r"[^@\s<>,;]+@[^@\s<>,;]+\.[^@\s<>,;]+")


@dataclass(frozen=True)
class Correo:
    id: str
    hilo: str
    de: str
    asunto: str
    fecha: datetime | None
    extracto: str
    no_leido: bool


@dataclass(frozen=True)
class CorreoCompleto(Correo):
    para: str = ""
    cc: str = ""
    cuerpo: str = ""
    adjuntos: list[str] = field(default_factory=list)
    id_mensaje: str = ""  # cabecera Message-ID: para responder en el mismo hilo


@dataclass
class Borrador:
    para: str = ""
    asunto: str = ""
    cuerpo: str = ""
    cc: str = ""
    responde_a: str = ""  # Message-ID del correo que se responde
    hilo: str = ""  # threadId de Gmail: la respuesta queda en la misma conversación


# ---------- leer ----------

def cabecera(mensaje: dict, nombre: str) -> str:
    return next((h["value"] for h in mensaje.get("payload", {}).get("headers", []) if h["name"].lower() == nombre.lower()), "")


def _decodificar(data: str) -> str:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4)).decode("utf-8", errors="replace")


def _fecha(mensaje: dict) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(mensaje["internalDate"]) / 1000)
    except (KeyError, ValueError):
        return None


def cuerpo_texto(payload: dict) -> str:
    """El texto del correo: las partes text/plain; si solo trae HTML, el HTML sin etiquetas."""
    planos, htmls = [], []

    def recorrer(parte: dict) -> None:
        data = (parte.get("body") or {}).get("data")
        if data and parte.get("mimeType") == "text/plain":
            planos.append(_decodificar(data))
        elif data and parte.get("mimeType") == "text/html":
            htmls.append(_decodificar(data))
        for hija in parte.get("parts") or []:
            recorrer(hija)

    recorrer(payload)
    if planos:
        return "\n".join(planos).strip()
    texto = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", "\n".join(htmls))
    texto = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", texto)
    texto = html.unescape(re.sub(r"<[^>]+>", " ", texto))
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t\xa0]+", " ", texto)).strip()


def adjuntos(payload: dict) -> list[str]:
    nombres = []

    def recorrer(parte: dict) -> None:
        if parte.get("filename"):
            nombres.append(parte["filename"])
        for hija in parte.get("parts") or []:
            recorrer(hija)

    recorrer(payload)
    return nombres


def correo_de(mensaje: dict) -> Correo:
    return Correo(mensaje["id"], mensaje.get("threadId", ""), cabecera(mensaje, "From"),
                  cabecera(mensaje, "Subject") or "(sin asunto)", _fecha(mensaje),
                  html.unescape(mensaje.get("snippet", "")), "UNREAD" in mensaje.get("labelIds", []))


def listar(gmail, consulta: str = "in:inbox", cantidad: int = 20) -> list[Correo]:
    ids = gmail.users().messages().list(userId="me", q=consulta, maxResults=max(1, min(50, cantidad))).execute()
    return [correo_de(gmail.users().messages().get(userId="me", id=m["id"], format="metadata",
                                                   metadataHeaders=["From", "Subject", "Date"]).execute())
            for m in ids.get("messages", [])]


def leer(gmail, id_correo: str) -> CorreoCompleto:
    mensaje = gmail.users().messages().get(userId="me", id=id_correo.strip("[] "), format="full").execute()
    base = correo_de(mensaje)
    payload = mensaje.get("payload", {})
    return CorreoCompleto(**vars(base), para=cabecera(mensaje, "To"), cc=cabecera(mensaje, "Cc"),
                          cuerpo=cuerpo_texto(payload) or base.extracto, adjuntos=adjuntos(payload),
                          id_mensaje=cabecera(mensaje, "Message-ID"))


def no_leidos(gmail) -> int:
    return gmail.users().labels().get(userId="me", id="INBOX").execute().get("messagesUnread", 0)


# ---------- responder y enviar ----------

def direccion(remitente: str) -> str:
    """«Ana Pérez <ana@x.cl>» -> «ana@x.cl»."""
    return parseaddr(remitente)[1] or remitente


def nombre_corto(remitente: str) -> str:
    nombre, correo = parseaddr(remitente)
    return nombre or correo or remitente


def respuesta_a(original: CorreoCompleto, cuerpo: str = "") -> Borrador:
    """Borrador que responde a un correo: al remitente, «Re: asunto», en el mismo hilo, con el original citado abajo."""
    asunto = original.asunto if re.match(r"(?i)^re:", original.asunto) else f"Re: {original.asunto}"
    fecha = f"El {original.fecha:%d/%m/%Y %H:%M}, " if original.fecha else ""
    citado = "\n".join(f"> {linea}" for linea in original.cuerpo.splitlines()[:30])
    return Borrador(direccion(original.de), asunto, f"{cuerpo}\n\n{fecha}{original.de} escribió:\n{citado}".lstrip("\n"),
                    responde_a=original.id_mensaje, hilo=original.hilo)


def destinatarios_validos(texto: str) -> bool:
    partes = [p.strip() for p in re.split(r"[,;]", texto or "") if p.strip()]
    return bool(partes) and all(_DIRECCION.search(p) for p in partes)


def mime_crudo(borrador: Borrador) -> str:
    """El correo listo para la API (base64 url). Sin «From»: Gmail pone la cuenta conectada."""
    mensaje = EmailMessage()
    mensaje["To"] = borrador.para
    if borrador.cc:
        mensaje["Cc"] = borrador.cc
    mensaje["Subject"] = borrador.asunto
    if borrador.responde_a:
        mensaje["In-Reply-To"] = mensaje["References"] = borrador.responde_a
    mensaje.set_content(borrador.cuerpo)
    return base64.urlsafe_b64encode(mensaje.as_bytes()).decode()


def enviar(gmail, borrador: Borrador) -> str:
    """Envía el borrador y devuelve el id del correo enviado. Revisa los destinatarios antes."""
    if not destinatarios_validos(borrador.para) or (borrador.cc and not destinatarios_validos(borrador.cc)):
        raise ValueError(f"Revisa los destinatarios: «{borrador.para}» no parece una dirección de correo.")
    cuerpo = {"raw": mime_crudo(borrador), **({"threadId": borrador.hilo} if borrador.hilo else {})}
    return gmail.users().messages().send(userId="me", body=cuerpo).execute()["id"]
