"""Gmail (solo lectura) y Google Calendar sin red: la API se reemplaza por un doble que responde como Google."""
import base64
import importlib.util
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import google_cuenta
from axiom.gmail_api import adjuntos, cuerpo_texto

RAIZ = Path(__file__).resolve().parents[1]


def _plugin(nombre: str):
    spec = importlib.util.spec_from_file_location(f"prueba_{nombre}", RAIZ / "plugins" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


gmail = _plugin("gmail")
calendario = _plugin("calendario")


def _b64(texto: str) -> str:
    return base64.urlsafe_b64encode(texto.encode()).decode().rstrip("=")


def _mensaje(id_, asunto, de="Ana <ana@x.cl>", no_leido=False, cuerpo=None):
    return {"id": id_, "internalDate": "1793030400000", "snippet": "Hola &amp; chao", "labelIds": ["UNREAD"] if no_leido else [],
            "payload": cuerpo or {"headers": [{"name": "From", "value": de}, {"name": "Subject", "value": asunto},
                                              {"name": "To", "value": "yo@x.cl"}, {"name": "Date", "value": "lun 27 oct"}]}}


def _gmail_falso(mensajes: dict, no_leidos: int = 3):
    mensajes_api = SimpleNamespace(
        list=lambda userId, q, maxResults: SimpleNamespace(execute=lambda: {"messages": [{"id": i} for i in list(mensajes)[:maxResults]]}),
        get=lambda userId, id, format, **kw: SimpleNamespace(execute=lambda: mensajes[id]))
    etiquetas = SimpleNamespace(get=lambda userId, id: SimpleNamespace(execute=lambda: {"messagesUnread": no_leidos}))
    usuarios = SimpleNamespace(messages=lambda: mensajes_api, labels=lambda: etiquetas)
    return SimpleNamespace(users=lambda: usuarios)


# ---------- Gmail ----------

def test_el_texto_sale_de_la_parte_plana_aunque_venga_anidada():
    payload = {"mimeType": "multipart/mixed", "parts": [
        {"mimeType": "multipart/alternative", "parts": [
            {"mimeType": "text/plain", "body": {"data": _b64("Hola Ana, ¿cómo vas?")}},
            {"mimeType": "text/html", "body": {"data": _b64("<p>no esta</p>")}}]},
        {"mimeType": "application/pdf", "filename": "factura.pdf", "body": {"attachmentId": "x"}}]}
    assert cuerpo_texto(payload) == "Hola Ana, ¿cómo vas?"
    assert adjuntos(payload) == ["factura.pdf"]


def test_si_solo_hay_html_queda_el_texto_sin_etiquetas():
    payload = {"mimeType": "text/html", "body": {"data": _b64(
        "<style>p{color:red}</style><p>Pago&nbsp;listo &amp; enviado</p><br><b>Total:</b> $10.000")}}
    texto = cuerpo_texto(payload)
    assert "Pago listo & enviado" in texto and "Total: $10.000" in texto
    assert "<" not in texto and "color:red" not in texto


def test_buscar_marca_los_no_leidos(monkeypatch):
    falso = _gmail_falso({"a1": _mensaje("a1", "Factura", no_leido=True), "b2": _mensaje("b2", "Reunión")})
    monkeypatch.setattr(google_cuenta, "servicio", lambda nombre, version: falso)
    texto = gmail.buscar_gmail("in:inbox", 5)
    assert "[a1] ● " in texto and "Factura" in texto and "[b2] " in texto and "(● = no leído)" in texto
    assert "Hola & chao" in texto  # el extracto llega sin entidades HTML


def test_leer_correo_completo_y_recorta_lo_largo(monkeypatch):
    largo = {"headers": [{"name": "From", "value": "Ana"}, {"name": "Subject", "value": "Informe"}],
             "mimeType": "text/plain", "body": {"data": _b64("x" * 9000)}}
    falso = _gmail_falso({"c3": _mensaje("c3", "", cuerpo=largo)})
    monkeypatch.setattr(google_cuenta, "servicio", lambda nombre, version: falso)
    texto = gmail.leer_gmail("[c3]")  # acepta el id con los corchetes que muestra buscar_gmail
    assert texto.startswith("De: Ana") and "Asunto: Informe" in texto and "correo recortado" in texto
    assert len(texto) < gmail.MAX_CUERPO + 300


def test_no_leidos(monkeypatch):
    falso = _gmail_falso({"a1": _mensaje("a1", "Factura", no_leido=True)}, no_leidos=1)
    monkeypatch.setattr(google_cuenta, "servicio", lambda nombre, version: falso)
    assert gmail.no_leidos_gmail(0) == "Tienes 1 correo sin leer."
    assert "Factura" in gmail.no_leidos_gmail(5)
    monkeypatch.setattr(google_cuenta, "servicio", lambda nombre, version: _gmail_falso({}, no_leidos=0))
    assert gmail.no_leidos_gmail().startswith("No tienes")


# ---------- Calendario ----------

class _EventosFalsos:
    def __init__(self, items):
        self.items, self.creado, self.parche, self.borrado, self.consulta = items, None, None, None, None

    def list(self, **kw):
        self.consulta = kw
        return SimpleNamespace(execute=lambda: {"items": self.items})

    def insert(self, calendarId, body):
        self.creado = body
        return SimpleNamespace(execute=lambda: {"id": "nuevo1", **body})

    def get(self, calendarId, eventId):
        return SimpleNamespace(execute=lambda: next(e for e in self.items if e["id"] == eventId))

    def patch(self, calendarId, eventId, body):
        self.parche = body
        return SimpleNamespace(execute=lambda: {**self.get(calendarId, eventId).execute(), **body})

    def delete(self, calendarId, eventId):
        self.borrado = eventId
        return SimpleNamespace(execute=lambda: None)


REUNION = {"id": "ev1", "summary": "Reunión", "location": "Oficina",
           "start": {"dateTime": "2026-10-28T15:00:00-03:00"}, "end": {"dateTime": "2026-10-28T16:30:00-03:00"}}


def _hora_local(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone().strftime("%H:%M")


@pytest.mark.parametrize("texto, todo_el_dia", [("2026-10-28 15:30", False), ("2026-10-28T15:30", False),
                                                 ("28/10/2026 15:30", False), ("2026-10-28", True), ("28/10/2026", True)])
def test_leer_fecha(texto, todo_el_dia):
    fecha, es_dia = calendario.leer_fecha(texto)
    assert (fecha.year, fecha.month, fecha.day) == (2026, 10, 28) and es_dia == todo_el_dia


def test_una_fecha_rara_explica_el_formato():
    with pytest.raises(ValueError, match="AAAA-MM-DD HH:MM"):
        calendario.leer_fecha("mañana a las 3")


def test_horario_con_hora_lleva_la_zona_y_el_de_dia_completo_termina_al_dia_siguiente():
    con_hora = calendario.horario("2026-10-28 15:30", 90)
    assert con_hora["start"] == {"dateTime": "2026-10-28T15:30:00", "timeZone": "America/Santiago"}
    assert con_hora["end"]["dateTime"] == "2026-10-28T17:00:00"
    assert calendario.horario("2026-10-28", dias=2) == {"start": {"date": "2026-10-28"}, "end": {"date": "2026-10-30"}}


def test_linea_de_evento_con_hora_y_de_dia_completo():
    assert calendario.linea_evento(REUNION) == (f"[ev1] mié 28/10 {_hora_local(REUNION['start']['dateTime'])}-"
                                               f"{_hora_local(REUNION['end']['dateTime'])} · Reunión · Oficina")
    dia = {"id": "ev2", "summary": "Feriado", "start": {"date": "2026-10-31"}, "end": {"date": "2026-11-01"}}
    assert calendario.linea_evento(dia) == "[ev2] sáb 31/10 (todo el día) · Feriado"


def test_agenda_lista_y_pide_solo_eventos_sueltos_en_orden(monkeypatch):
    falso = _EventosFalsos([REUNION])
    monkeypatch.setattr(calendario, "_calendario", lambda: falso)
    assert "Reunión" in calendario.agenda(1, "2026-10-28")
    assert falso.consulta["singleEvents"] is True and falso.consulta["orderBy"] == "startTime"
    falso.items = []
    assert calendario.agenda() == "No hay eventos en esos días."


def test_crear_evento(monkeypatch):
    falso = _EventosFalsos([])
    monkeypatch.setattr(calendario, "_calendario", lambda: falso)
    texto = calendario.crear_evento("Dentista", "2026-10-29 10:00", 45, ubicacion="Providencia")
    assert falso.creado["summary"] == "Dentista" and falso.creado["location"] == "Providencia"
    assert falso.creado["end"]["dateTime"] == "2026-10-29T10:45:00"
    assert texto.startswith("Creado: [nuevo1]")


def test_mover_un_evento_conserva_su_duracion(monkeypatch):
    falso = _EventosFalsos([dict(REUNION)])
    monkeypatch.setattr(calendario, "_calendario", lambda: falso)
    calendario.editar_evento("[ev1]", inicio="2026-10-29 10:00")
    assert falso.parche["start"]["dateTime"] == "2026-10-29T10:00:00"
    assert falso.parche["end"]["dateTime"] == "2026-10-29T11:30:00"  # duraba 90 minutos y sigue igual
    assert calendario.editar_evento("ev1") == "No indicaste nada que cambiar."


def test_borrar_evento_avisa_que_queda_en_la_papelera(monkeypatch):
    falso = _EventosFalsos([dict(REUNION)])
    monkeypatch.setattr(calendario, "_calendario", lambda: falso)
    texto = calendario.borrar_evento("ev1")
    assert falso.borrado == "ev1" and "papelera" in texto and "Reunión" in texto


def test_riesgos_leer_es_seguro_y_cambiar_pasa_por_los_permisos():
    assert {f._axiom_riesgo for f in (gmail.buscar_gmail, gmail.leer_gmail, gmail.no_leidos_gmail,
                                      calendario.agenda, calendario.buscar_eventos)} == {"seguro"}
    assert {f._axiom_riesgo for f in (calendario.crear_evento, calendario.editar_evento, calendario.borrar_evento)} == {"preguntar"}


# ---------- conexión ----------

@pytest.fixture
def cuenta_vacia(tmp_path, monkeypatch):
    for nombre, archivo in (("SECRETO", "secreto.json"), ("TOKEN", "token.json"), ("CUENTA", "cuenta.json")):
        monkeypatch.setattr(google_cuenta, nombre, tmp_path / archivo)
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET", raising=False)
    return tmp_path


def test_estado_dice_que_falta_en_cada_paso(cuenta_vacia, monkeypatch):
    assert "Falta la credencial OAuth" in google_cuenta.estado()
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "123.apps.googleusercontent.com")
    assert "GOCSPX-" in google_cuenta.estado()  # con solo el ID, pide el secreto
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "GOCSPX-prueba")
    assert google_cuenta.estado().startswith("Credencial lista")
    assert google_cuenta.config_cliente()["installed"]["client_id"] == "123.apps.googleusercontent.com"
    google_cuenta.TOKEN.write_text("{}", encoding="utf-8")
    google_cuenta.CUENTA.write_text('{"correo": "yo@gmail.com"}', encoding="utf-8")
    assert google_cuenta.estado() == "Conectado como yo@gmail.com."
    google_cuenta.desconectar()
    assert not google_cuenta.TOKEN.exists()


def test_sin_conectar_el_error_dice_como_conectar(cuenta_vacia):
    with pytest.raises(google_cuenta.SinConectar, match="Conectar con Google"):
        google_cuenta.credenciales()
