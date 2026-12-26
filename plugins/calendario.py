"""Google Calendar con la API oficial: ver, buscar, crear, mover y borrar eventos del calendario principal.
Se conecta una vez en Configuración > Claves > Google (ver axiom/google_cuenta.py). Crear, mover y borrar
pasan por los permisos de AXIOM (Centinela). Lo borrado queda 30 días en la papelera de Google Calendar."""
import os
from datetime import datetime, timedelta
from typing import Annotated

from axiom import google_cuenta
from axiom.herramientas import herramienta

_DIAS = ("lun", "mar", "mié", "jue", "vie", "sáb", "dom")
_CON_HORA = ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y %H:%M")
_SOLO_DIA = ("%Y-%m-%d", "%d/%m/%Y")


def zona() -> str:
    # Hora local + nombre de zona: Google aplica solo el horario de verano de Chile al crear o mover.
    return os.environ.get("AXIOM_ZONA_HORARIA", "America/Santiago")


def leer_fecha(texto: str) -> tuple[datetime, bool]:
    """«2026-10-28 15:30» -> (fecha, False); «2026-10-28» -> (fecha, True = todo el día)."""
    texto = texto.strip()
    for formato in _CON_HORA:
        try:
            return datetime.strptime(texto, formato), False
        except ValueError:
            pass
    for formato in _SOLO_DIA:
        try:
            return datetime.strptime(texto, formato), True
        except ValueError:
            pass
    raise ValueError(f"No entiendo la fecha «{texto}». Usa AAAA-MM-DD HH:MM (ej. 2026-10-28 15:30), "
                     "o AAAA-MM-DD para un evento de todo el día.")


def horario(inicio: str, duracion_min: int = 60, dias: int = 1) -> dict:
    """start y end para la API. Con hora: dura duracion_min. Solo fecha: todo el día, durante `dias` días."""
    desde, todo_el_dia = leer_fecha(inicio)
    if todo_el_dia:  # en la API el fin de un evento de día completo es el día siguiente (exclusivo)
        return {"start": {"date": desde.date().isoformat()},
                "end": {"date": (desde + timedelta(days=max(1, dias))).date().isoformat()}}
    hasta = desde + timedelta(minutes=max(5, duracion_min))
    return {"start": {"dateTime": desde.isoformat(timespec="seconds"), "timeZone": zona()},
            "end": {"dateTime": hasta.isoformat(timespec="seconds"), "timeZone": zona()}}


def _dia(fecha: datetime) -> str:
    return f"{_DIAS[fecha.weekday()]} {fecha:%d/%m}"


def linea_evento(evento: dict) -> str:
    inicio, fin = evento.get("start", {}), evento.get("end", {})
    if "date" in inicio:
        desde = datetime.fromisoformat(inicio["date"])
        hasta = datetime.fromisoformat(fin.get("date", inicio["date"])) - timedelta(days=1)
        cuando = f"{_dia(desde)} (todo el día)" if hasta <= desde else f"{_dia(desde)} a {_dia(hasta)} (días completos)"
    else:
        desde = datetime.fromisoformat(inicio["dateTime"]).astimezone()  # a la hora de este PC
        hasta = datetime.fromisoformat(fin["dateTime"]).astimezone()
        cuando = f"{_dia(desde)} {desde:%H:%M}-{hasta:%H:%M}"
    lugar = f" · {evento['location']}" if evento.get("location") else ""
    return f"[{evento['id']}] {cuando} · {evento.get('summary') or '(sin título)'}{lugar}"


def _calendario():
    return google_cuenta.servicio("calendar", "v3").events()


@herramienta(riesgo="seguro")
def agenda(dias: Annotated[int, "Cuántos días mirar (1 = solo ese día, 7 = una semana)"] = 7,
           desde: Annotated[str, "Fecha AAAA-MM-DD desde donde mirar; vacío = desde ahora"] = "") -> str:
    """Muestra los eventos del Google Calendar del usuario, con el id que sirve para moverlos o borrarlos."""
    inicio = leer_fecha(desde)[0].astimezone() if desde else datetime.now().astimezone()
    fin = inicio.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=max(1, dias))
    eventos = _calendario().list(calendarId="primary", timeMin=inicio.isoformat(), timeMax=fin.isoformat(),
                                 singleEvents=True, orderBy="startTime", maxResults=50).execute().get("items", [])
    return "\n".join(linea_evento(e) for e in eventos) or "No hay eventos en esos días."


@herramienta(riesgo="seguro")
def buscar_eventos(texto: Annotated[str, "Palabras del título, lugar o descripción del evento"],
                   dias: Annotated[int, "Cuántos días hacia adelante buscar (también mira los últimos 30)"] = 90) -> str:
    """Busca eventos en el Google Calendar del usuario por texto."""
    ahora = datetime.now().astimezone()
    eventos = _calendario().list(calendarId="primary", q=texto, timeMin=(ahora - timedelta(days=30)).isoformat(),
                                 timeMax=(ahora + timedelta(days=max(1, dias))).isoformat(), singleEvents=True,
                                 orderBy="startTime", maxResults=25).execute().get("items", [])
    return "\n".join(linea_evento(e) for e in eventos) or f"No encontré eventos con «{texto}»."


@herramienta(riesgo="preguntar")
def crear_evento(titulo: Annotated[str, "Título del evento"],
                 inicio: Annotated[str, "AAAA-MM-DD HH:MM (hora de Chile), o AAAA-MM-DD si es de todo el día"],
                 duracion_min: Annotated[int, "Duración en minutos (si tiene hora)"] = 60,
                 descripcion: str = "", ubicacion: str = "",
                 dias: Annotated[int, "Si es de todo el día: cuántos días dura"] = 1) -> str:
    """Crea un evento en el Google Calendar del usuario."""
    cuerpo = {"summary": titulo, **horario(inicio, duracion_min, dias)}
    if descripcion:
        cuerpo["description"] = descripcion
    if ubicacion:
        cuerpo["location"] = ubicacion
    return "Creado: " + linea_evento(_calendario().insert(calendarId="primary", body=cuerpo).execute())


@herramienta(riesgo="preguntar")
def editar_evento(id_evento: Annotated[str, "El id entre corchetes que muestran agenda o buscar_eventos"],
                  titulo: Annotated[str, "Título nuevo; vacío = no cambia"] = "",
                  inicio: Annotated[str, "Nuevo inicio AAAA-MM-DD HH:MM (o AAAA-MM-DD); vacío = no cambia"] = "",
                  duracion_min: Annotated[int, "Nueva duración en minutos; 0 = la misma que tenía"] = 0,
                  descripcion: str = "", ubicacion: str = "") -> str:
    """Cambia o mueve un evento del Google Calendar del usuario (título, hora, duración, lugar o descripción)."""
    eventos = _calendario()
    evento = eventos.get(calendarId="primary", eventId=id_evento.strip("[] ")).execute()
    cambios: dict = {}
    if titulo:
        cambios["summary"] = titulo
    if descripcion:
        cambios["description"] = descripcion
    if ubicacion:
        cambios["location"] = ubicacion
    if inicio or duracion_min:
        if not duracion_min and "dateTime" in evento.get("start", {}):  # mover sin cambiar cuánto dura
            antes = datetime.fromisoformat(evento["end"]["dateTime"]) - datetime.fromisoformat(evento["start"]["dateTime"])
            duracion_min = int(antes.total_seconds() // 60)
        if not inicio:
            arranque = evento["start"].get("dateTime") or evento["start"]["date"]
            inicio = datetime.fromisoformat(arranque).astimezone().strftime("%Y-%m-%d %H:%M") if "T" in arranque else arranque
        cambios.update(horario(inicio, duracion_min or 60))
    if not cambios:
        return "No indicaste nada que cambiar."
    return "Actualizado: " + linea_evento(eventos.patch(calendarId="primary", eventId=evento["id"], body=cambios).execute())


@herramienta(riesgo="preguntar")
def borrar_evento(id_evento: Annotated[str, "El id entre corchetes que muestran agenda o buscar_eventos"]) -> str:
    """Borra un evento del Google Calendar del usuario (queda 30 días en la papelera de Google Calendar)."""
    eventos = _calendario()
    evento = eventos.get(calendarId="primary", eventId=id_evento.strip("[] ")).execute()
    eventos.delete(calendarId="primary", eventId=evento["id"]).execute()
    return "Borrado (queda 30 días en la papelera de Google Calendar): " + linea_evento(evento)
