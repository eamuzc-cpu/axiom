"""Pronóstico para la ventana del clima, sin Qt: wttr.in (formato j1, en español) convertido a algo simple.
La misma fuente que la tarjeta de clima (datos.py). Se prueba sin red."""
import json
import urllib.parse
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
from pathlib import Path

CACHE = Path(__file__).resolve().parents[2] / "data" / "clima_cache.json"  # el último pronóstico, para abrir sin red

DIAS_CORTOS = ("Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom")
# Códigos de clima de wttr.in (los de World Weather Online).
_LLUVIA_SUAVE = {176, 263, 266, 293, 296, 353}
_LLUVIA = {281, 284, 299, 302, 305, 308, 311, 314, 356, 359}
_NIEVE = {179, 182, 185, 227, 230, 317, 320, 323, 326, 329, 332, 335, 338, 350, 362, 365, 368, 371, 374, 377}
_TORMENTA = {200, 386, 389, 392, 395}
_NIEBLA = {143, 248, 260}


@dataclass(frozen=True)
class Hora:
    cuando: datetime
    temp: int
    lluvia: int  # % de probabilidad
    icono: str


@dataclass(frozen=True)
class Dia:
    fecha: date
    minima: int
    maxima: int
    lluvia: int
    icono: str
    descripcion: str


@dataclass(frozen=True)
class Pronostico:
    ciudad: str
    temp: int
    sensacion: int
    descripcion: str
    humedad: int
    viento: int  # km/h
    uv: int
    icono: str
    amanecer: str  # HH:MM
    atardecer: str
    horas: list[Hora]
    dias: list[Dia]
    guardado: datetime | None = None  # sin red: cuándo se trajo el pronóstico guardado


def icono(codigo: int, de_noche: bool = False) -> str:
    if codigo == 113:
        return "🌙" if de_noche else "☀️"
    if codigo == 116:
        return "☁️" if de_noche else "⛅"
    if codigo in (119, 122):
        return "☁️"
    if codigo in _NIEBLA:
        return "🌫️"
    if codigo in _TORMENTA:
        return "⛈️"
    if codigo in _NIEVE:
        return "❄️"
    if codigo in _LLUVIA_SUAVE:
        return "🌦️"
    if codigo in _LLUVIA:
        return "🌧️"
    return "🌡️"


def hora_24(texto: str) -> str:
    """«06:47 AM» -> «06:47»; «06:04 PM» -> «18:04»; «12:10 AM» -> «00:10». Sin depender del idioma de Windows."""
    try:
        hm, mitad = texto.strip().split()
        h, m = (int(x) for x in hm.split(":"))
    except ValueError:
        return texto
    return f"{h % 12 + (12 if mitad.upper() == 'PM' else 0):02d}:{m:02d}"


def _desc(dato: dict) -> str:
    return ((dato.get("lang_es") or dato.get("weatherDesc") or [{"value": ""}])[0]["value"]).strip()


def _de_noche(cuando: datetime, amanecer: str, atardecer: str) -> bool:
    return not (amanecer <= f"{cuando:%H:%M}" < atardecer)


def leer_pronostico(texto_json: str, ciudad: str, ahora: datetime | None = None) -> Pronostico:
    datos = json.loads(texto_json)
    ahora = ahora or datetime.now()
    actual = datos["current_condition"][0]
    dias_api = datos["weather"]
    sol = {d["date"]: (hora_24(d["astronomy"][0]["sunrise"]), hora_24(d["astronomy"][0]["sunset"])) for d in dias_api}
    amanecer, atardecer = sol.get(f"{ahora:%Y-%m-%d}", next(iter(sol.values()), ("06:00", "20:00")))
    horas = []
    for dia in dias_api:
        fecha = date.fromisoformat(dia["date"])
        salida, puesta = sol[dia["date"]]
        for tramo in dia["hourly"]:
            cuando = datetime.combine(fecha, time(int(tramo["time"]) // 100))
            if cuando + timedelta(hours=3) > ahora:  # desde el tramo de 3 h que está corriendo
                horas.append(Hora(cuando, int(tramo["tempC"]), int(tramo["chanceofrain"]),
                                  icono(int(tramo["weatherCode"]), _de_noche(cuando, salida, puesta))))
    dias = []
    for dia in dias_api:
        mediodia = dia["hourly"][len(dia["hourly"]) // 2]  # el de las 12:00 representa el día
        dias.append(Dia(date.fromisoformat(dia["date"]), int(dia["mintempC"]), int(dia["maxtempC"]),
                        max(int(h["chanceofrain"]) for h in dia["hourly"]), icono(int(mediodia["weatherCode"])),
                        _desc(mediodia)))
    return Pronostico(ciudad, int(actual["temp_C"]), int(actual["FeelsLikeC"]), _desc(actual), int(actual["humidity"]),
                      int(actual["windspeedKmph"]), int(actual.get("uvIndex", 0)),
                      icono(int(actual["weatherCode"]), _de_noche(ahora, amanecer, atardecer)), amanecer, atardecer,
                      horas[:8], dias)


def nombre_dia(fecha: date, hoy: date) -> str:
    if fecha == hoy:
        return "Hoy"
    if fecha == hoy + timedelta(days=1):
        return "Mañana"
    return DIAS_CORTOS[fecha.weekday()]


def _guardado(cache: Path | None, ciudad: str) -> dict | None:
    try:
        datos = json.loads(cache.read_text(encoding="utf-8"))
        return datos if datos["ciudad"] == ciudad else None
    except (AttributeError, OSError, ValueError, KeyError, TypeError):
        return None


def traer_pronostico(ciudad: str, cache: Path | None = CACHE) -> Pronostico:
    """Sin red devuelve el último pronóstico guardado de esa ciudad, con `guardado` = cuándo se trajo."""
    from axiom.hud.datos import _pedir

    url = f"https://wttr.in/{urllib.parse.quote(ciudad)}?format=j1&lang=es"
    try:
        texto = _pedir(url, 15).decode()
    except OSError:  # sin internet o wttr.in caído
        guardado = _guardado(cache, ciudad)
        if guardado is None:
            raise
        return replace(leer_pronostico(guardado["json"], ciudad), guardado=datetime.fromtimestamp(guardado["t"]))
    pronostico = leer_pronostico(texto, ciudad)
    if cache:
        try:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps({"ciudad": ciudad, "t": datetime.now().timestamp(), "json": texto}), encoding="utf-8")
        except OSError:
            pass
    return pronostico
