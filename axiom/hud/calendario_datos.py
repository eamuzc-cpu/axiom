"""Datos del calendario de la HUD, sin Qt: la grilla del mes (de lunes a domingo) y los eventos de Google Calendar
convertidos a algo simple y repartidos por día. Se prueba sin pantalla ni red."""
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

MESES = ("Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre")
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
DIAS_CORTOS = ("L", "M", "M", "J", "V", "S", "D")
# Colores de evento de Google Calendar (colorId 1 a 11). Sin colorId, el evento usa el color del calendario: acento.
COLOR_EVENTO = {"1": "#7986CB", "2": "#33B679", "3": "#8E24AA", "4": "#E67C73", "5": "#F6BF26", "6": "#F4511E",
                "7": "#039BE5", "8": "#616161", "9": "#3F51B5", "10": "#0B8043", "11": "#D50000"}
COLOR_DEFECTO = "#67E8F9"


@dataclass(frozen=True)
class Evento:
    titulo: str
    inicio: datetime  # hora local; los de día completo, a las 00:00
    fin: datetime  # exclusivo, como en la API
    todo_el_dia: bool
    lugar: str = ""
    color: str = COLOR_DEFECTO

    def dias(self) -> list[date]:
        """Los días en que se ve: uno de varios días aparece en cada uno; uno que pasa la medianoche, en los dos."""
        ultimo = max(self.inicio, self.fin - timedelta(microseconds=1)).date()
        return [self.inicio.date() + timedelta(days=k) for k in range((ultimo - self.inicio.date()).days + 1)]

    def hora(self) -> str:
        return "Todo el día" if self.todo_el_dia else f"{self.inicio:%H:%M}"


def semanas_del_mes(anio: int, mes: int) -> list[list[date]]:
    """6 semanas de lunes a domingo que contienen el mes: siempre 42 días, así la grilla no cambia de alto."""
    primero = date(anio, mes, 1)
    lunes = primero - timedelta(days=primero.weekday())
    return [[lunes + timedelta(days=7 * s + d) for d in range(7)] for s in range(6)]


def mover_mes(anio: int, mes: int, paso: int) -> tuple[int, int]:
    total = anio * 12 + (mes - 1) + paso
    return total // 12, total % 12 + 1


def rango_a_traer(anio: int, mes: int) -> tuple[date, date]:
    """De la primera a la última casilla, más una semana: la lista de próximos días puede pasar del mes."""
    semanas = semanas_del_mes(anio, mes)
    return semanas[0][0], semanas[-1][-1] + timedelta(days=8)


def leer_evento(item: dict) -> Evento:
    inicio, fin = item.get("start", {}), item.get("end", {})
    if "date" in inicio:
        desde = datetime.fromisoformat(inicio["date"])
        hasta = max(datetime.fromisoformat(fin.get("date", inicio["date"])), desde + timedelta(days=1))
        todo_el_dia = True
    else:  # a la hora de este PC
        desde = datetime.fromisoformat(inicio["dateTime"]).astimezone().replace(tzinfo=None)
        hasta = datetime.fromisoformat(fin.get("dateTime", inicio["dateTime"])).astimezone().replace(tzinfo=None)
        todo_el_dia = False
    color = COLOR_EVENTO.get(str(item.get("colorId", "")), COLOR_DEFECTO)
    return Evento(item.get("summary") or "(sin título)", desde, hasta, todo_el_dia, item.get("location", ""), color)


def por_dia(eventos: list[Evento]) -> dict[date, list[Evento]]:
    """{día: eventos de ese día}, primero los de día completo y después por hora."""
    dias: dict[date, list[Evento]] = {}
    for evento in eventos:
        for dia in evento.dias():
            dias.setdefault(dia, []).append(evento)
    for lista in dias.values():
        lista.sort(key=lambda e: (not e.todo_el_dia, e.inicio))
    return dias


def proximos(eventos_por_dia: dict[date, list[Evento]], desde: date, cuantos: int = 7) -> list[tuple[date, list[Evento]]]:
    """El día elegido (siempre, aunque esté vacío) y los siguientes que tengan algo."""
    salida = []
    for k in range(cuantos):
        dia = desde + timedelta(days=k)
        if k == 0 or eventos_por_dia.get(dia):
            salida.append((dia, eventos_por_dia.get(dia, [])))
    return salida


def titulo_dia(dia: date, hoy: date) -> str:
    """«Hoy, martes 27 de octubre», «Mañana, …» o «jueves 30 de octubre»."""
    nombre = f"{DIAS[dia.weekday()]} {dia.day} de {MESES[dia.month - 1].lower()}"
    if dia == hoy:
        return f"Hoy, {nombre}"
    if dia == hoy + timedelta(days=1):
        return f"Mañana, {nombre}"
    return nombre[0].upper() + nombre[1:]


def fecha_pedida(texto: str) -> date | None:
    """«2026-12» -> 1 de diciembre de 2026; «2026-12-05» -> ese día; vacío o raro -> None (= hoy)."""
    m = re.fullmatch(r"\s*(\d{4})-(\d{1,2})(?:-(\d{1,2}))?\s*", texto or "")
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))
    except ValueError:
        return None


def traer_eventos(desde: date, hasta: date) -> list[Evento]:
    """Eventos de Google Calendar entre dos días (hasta, exclusivo). Arma su propio cliente: corre en un hilo aparte y
    el cliente de la API no se comparte entre hilos (lo usa el núcleo al mismo tiempo)."""
    from axiom import google_cuenta

    servicio = google_cuenta.nuevo_servicio("calendar", "v3")
    items, pagina = [], None
    while True:
        respuesta = servicio.events().list(
            calendarId="primary", timeMin=datetime.combine(desde, time.min).astimezone().isoformat(),
            timeMax=datetime.combine(hasta, time.min).astimezone().isoformat(), singleEvents=True,
            orderBy="startTime", maxResults=250, pageToken=pagina).execute()
        items += respuesta.get("items", [])
        pagina = respuesta.get("nextPageToken")
        if not pagina:
            return [leer_evento(i) for i in items]
