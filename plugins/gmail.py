"""Gmail con la API oficial de Google: buscar, leer y contar los no leídos de tu cuenta (para el cerebro).
Redactar y enviar están en el núcleo (axiom/redaccion.py): el borrador se ve y se edita en la ventana de correo.
Se conecta una vez en Configuración > Claves > Google (ver axiom/google_cuenta.py)."""
from typing import Annotated

from axiom import google_cuenta, inyeccion
from axiom.gmail_api import MAX_CUERPO, leer, listar, no_leidos
from axiom.herramientas import herramienta


def linea_correo(correo) -> str:
    nuevo = "● " if correo.no_leido else ""
    fecha = f"{correo.fecha:%d/%m %H:%M}" if correo.fecha else ""
    return f"[{correo.id}] {nuevo}{fecha} · {correo.de} — {correo.asunto}\n    {correo.extracto[:160]}"


@herramienta(riesgo="seguro")
def buscar_gmail(consulta: Annotated[str, "Búsqueda con la sintaxis de Gmail: is:unread, from:ana, subject:factura, "
                                           "newer_than:2d, has:attachment, in:inbox…"] = "in:inbox",
                 cantidad: Annotated[int, "Cuántos correos traer (1 a 25)"] = 10) -> str:
    """Busca correos en el Gmail del usuario (su cuenta de Google) y los lista con fecha, remitente, asunto,
    un extracto y el id para leerlos con leer_gmail. Solo lectura."""
    correos = listar(google_cuenta.servicio("gmail", "v1"), consulta, max(1, min(25, cantidad)))
    if not correos:
        return f"No hay correos para «{consulta}»."
    nota = "\n(● = no leído)" if any(c.no_leido for c in correos) else ""
    return "\n".join(linea_correo(c) for c in correos) + nota


@herramienta(riesgo="seguro")
def leer_gmail(id_correo: Annotated[str, "El id entre corchetes que muestra buscar_gmail"]) -> str:
    """Lee un correo completo del Gmail del usuario: remitente, destinatarios, fecha, asunto, texto y adjuntos.
    No lo marca como leído."""
    c = leer(google_cuenta.servicio("gmail", "v1"), id_correo)
    cuerpo = c.cuerpo if len(c.cuerpo) <= MAX_CUERPO else c.cuerpo[:MAX_CUERPO] + "\n[…correo recortado: sigue en Gmail]"
    fecha = f"{c.fecha:%d/%m/%Y %H:%M}" if c.fecha else ""
    return (inyeccion.advertencia(c.cuerpo, "el correo") + f"De: {c.de}\nPara: {c.para}\nFecha: {fecha}\nAsunto: {c.asunto}\n"
            + (f"Adjuntos: {', '.join(c.adjuntos)}\n" if c.adjuntos else "") + f"\n{cuerpo}")


@herramienta(riesgo="seguro")
def no_leidos_gmail(cantidad: Annotated[int, "Cuántos de los no leídos listar (0 = solo contarlos)"] = 5) -> str:
    """Cuántos correos sin leer tiene el usuario en la bandeja de entrada de Gmail, y los más recientes."""
    total = no_leidos(google_cuenta.servicio("gmail", "v1"))
    if not total:
        return "No tienes correos sin leer en la bandeja de entrada."
    texto = f"Tienes {total} correo{'s' if total != 1 else ''} sin leer."
    return texto + ("\n" + buscar_gmail("in:inbox is:unread", cantidad) if cantidad > 0 else "")
