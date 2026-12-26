"""Correo por IMAP/SMTP (portado de email_tool de v1, solo librería estándar).
Necesita en .env: EMAIL_ADDRESS, EMAIL_PASSWORD (contraseña de aplicación,
no la real), EMAIL_IMAP_HOST y EMAIL_SMTP_HOST (ej. imap.gmail.com / smtp.gmail.com)."""
import email
import imaplib
import os
import smtplib
from email.header import decode_header
from email.mime.text import MIMEText
from typing import Annotated

from axiom import inyeccion
from axiom.herramientas import herramienta


def _cfg(*nombres: str) -> list[str]:
    faltan = [n for n in nombres if not os.environ.get(n)]
    if faltan:  # sin IMAP configurado, el modelo debe ir a la cuenta de Google conectada (plugin gmail)
        raise RuntimeError(f"El correo por IMAP no está configurado (falta {', '.join(faltan)}). "
                           "Para leer el Gmail del usuario usa buscar_gmail, leer_gmail o no_leidos_gmail.")
    return [os.environ[n] for n in nombres]


def _texto(valor) -> str:
    return "".join(p.decode(c or "utf-8", errors="ignore") if isinstance(p, bytes) else p for p, c in decode_header(valor or ""))


def _imap():
    host, usuario, clave = _cfg("EMAIL_IMAP_HOST", "EMAIL_ADDRESS", "EMAIL_PASSWORD")
    conexion = imaplib.IMAP4_SSL(host)
    conexion.login(usuario, clave)
    return conexion


@herramienta(riesgo="seguro")
def listar_correos(cantidad: int = 10, carpeta: str = "INBOX") -> str:
    """Lista los correos más recientes (remitente y asunto) con su número."""
    with _imap() as imap:
        imap.select(carpeta, readonly=True)
        ids = imap.search(None, "ALL")[1][0].split()[-cantidad:]
        lineas = []
        for i in reversed(ids):
            cabecera = email.message_from_bytes(imap.fetch(i, "(BODY.PEEK[HEADER.FIELDS (FROM SUBJECT)])")[1][0][1])
            lineas.append(f"[{i.decode()}] {_texto(cabecera['From'])} — {_texto(cabecera['Subject'])}")
    return "\n".join(lineas) or "No hay correos."


@herramienta(riesgo="seguro")
def leer_correo(numero: Annotated[str, "Número que muestra listar_correos"], carpeta: str = "INBOX") -> str:
    """Lee un correo completo (sin marcarlo como leído)."""
    with _imap() as imap:
        imap.select(carpeta, readonly=True)
        datos = imap.fetch(numero.encode(), "(BODY.PEEK[])")[1]
    if not datos or datos[0] is None:
        return f"No encontré el correo {numero}."
    msg = email.message_from_bytes(datos[0][1])
    partes = msg.walk() if msg.is_multipart() else [msg]
    cuerpo = next((p.get_payload(decode=True).decode(errors="ignore") for p in partes if p.get_content_type() == "text/plain"), "")
    return inyeccion.advertencia(cuerpo, "el correo") + f"De: {_texto(msg['From'])}\nAsunto: {_texto(msg['Subject'])}\n\n{cuerpo[:4000]}"


@herramienta(riesgo="preguntar")
def enviar_correo(para: str, asunto: str, cuerpo: str) -> str:
    """Envía un correo. Siempre pide confirmación antes."""
    host, usuario, clave = _cfg("EMAIL_SMTP_HOST", "EMAIL_ADDRESS", "EMAIL_PASSWORD")
    mensaje = MIMEText(cuerpo)
    mensaje["From"], mensaje["To"], mensaje["Subject"] = usuario, para, asunto
    with smtplib.SMTP_SSL(host, 465) as smtp:
        smtp.login(usuario, clave)
        smtp.send_message(mensaje)
    return f"Correo enviado a {para}."
