"""Ventana de correo (leer, redactar, enviar), el borrador compartido, el pronóstico y las ventanas por contexto. Sin red."""
import base64
import email
import email.policy
import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from axiom import google_cuenta
from axiom.gmail_api import (Borrador, CorreoCompleto, destinatarios_validos, direccion, enviar, leer, listar,
                             mime_crudo, nombre_corto, respuesta_a)
from axiom.hud.clima_datos import hora_24, icono, leer_pronostico, nombre_dia
from axiom.hud.correo import fecha_corta
from axiom.redaccion import Redaccion
from axiom.ventanas import NOMBRES, VENTANA_DE_HERRAMIENTA, Ventanas, pedido_de_ventana, ventanas_de


def _b64(texto: str) -> str:
    return base64.urlsafe_b64encode(texto.encode()).decode().rstrip("=")


def _mensaje(id_, asunto, no_leido=False):
    return {"id": id_, "threadId": f"h-{id_}", "internalDate": "1793030400000", "snippet": "Hola &amp; chao",
            "labelIds": ["UNREAD"] if no_leido else [],
            "payload": {"mimeType": "text/plain", "body": {"data": _b64("Hola,\nnos vemos el jueves.")},
                        "headers": [{"name": "From", "value": "Ana Pérez <ana@x.cl>"}, {"name": "Subject", "value": asunto},
                                    {"name": "To", "value": "yo@x.cl"}, {"name": "Message-ID", "value": "<abc@mail>"}]}}


class _GmailFalso:
    def __init__(self, mensajes):
        self.mensajes, self.enviado = mensajes, None
        api = SimpleNamespace(
            list=lambda userId, q, maxResults: SimpleNamespace(execute=lambda: {"messages": [{"id": i} for i in mensajes]}),
            get=lambda userId, id, format, **kw: SimpleNamespace(execute=lambda: mensajes[id]),
            send=lambda userId, body: (setattr(self, "enviado", body), SimpleNamespace(execute=lambda: {"id": "env1"}))[1])
        self._usuarios = SimpleNamespace(messages=lambda: api)

    def users(self):
        return self._usuarios


class _Bus:
    def __init__(self):
        self.eventos = []

    def emitir(self, tipo, **datos):
        self.eventos.append((tipo, datos))


# ---------- gmail_api ----------

def test_listar_y_leer():
    falso = _GmailFalso({"a1": _mensaje("a1", "Reunión", no_leido=True)})
    [correo] = listar(falso, "is:unread")
    assert correo.no_leido and correo.asunto == "Reunión" and correo.extracto == "Hola & chao" and correo.hilo == "h-a1"
    completo = leer(falso, "[a1]")
    assert completo.cuerpo.startswith("Hola,") and completo.id_mensaje == "<abc@mail>" and completo.para == "yo@x.cl"


def test_responder_va_al_remitente_en_el_mismo_hilo_y_cita_el_original():
    original = leer(_GmailFalso({"a1": _mensaje("a1", "Reunión")}), "a1")
    b = respuesta_a(original, "Ahí estaré.")
    assert b.para == "ana@x.cl" and b.asunto == "Re: Reunión" and b.hilo == "h-a1" and b.responde_a == "<abc@mail>"
    assert b.cuerpo.startswith("Ahí estaré.") and "> nos vemos el jueves." in b.cuerpo
    assert respuesta_a(CorreoCompleto(**{**vars(original), "asunto": "RE: Reunión"})).asunto == "RE: Reunión"  # sin «Re: Re:»


def test_el_correo_sale_bien_armado():
    crudo = mime_crudo(Borrador("ana@x.cl", "Hola ñandú", "Línea 1\nLínea 2", cc="b@x.cl", responde_a="<abc@mail>"))
    mensaje = email.message_from_bytes(base64.urlsafe_b64decode(crudo), policy=email.policy.default)
    assert mensaje["To"] == "ana@x.cl" and mensaje["Cc"] == "b@x.cl" and mensaje["In-Reply-To"] == "<abc@mail>"
    assert mensaje["Subject"] == "Hola ñandú"  # con tildes y ñ, bien codificado
    assert mensaje.get_content().strip() == "Línea 1\nLínea 2"


def test_enviar_revisa_destinatarios_y_mantiene_el_hilo():
    falso = _GmailFalso({})
    assert enviar(falso, Borrador("ana@x.cl", "Hola", "Texto", hilo="h-1")) == "env1"
    assert falso.enviado["threadId"] == "h-1" and falso.enviado["raw"]
    with pytest.raises(ValueError, match="destinatarios"):
        enviar(falso, Borrador("Ana", "Hola", "Texto"))


@pytest.mark.parametrize("texto, valido", [("ana@x.cl", True), ("Ana <ana@x.cl>, b@y.com", True), ("Ana", False),
                                           ("", False), ("ana@x.cl, nadie", False)])
def test_destinatarios(texto, valido):
    assert destinatarios_validos(texto) == valido


def test_nombre_y_direccion():
    assert direccion("Ana Pérez <ana@x.cl>") == "ana@x.cl" and nombre_corto("Ana Pérez <ana@x.cl>") == "Ana Pérez"
    assert nombre_corto("ana@x.cl") == "ana@x.cl"


@pytest.mark.parametrize("cuando, esperado", [(datetime(2026, 10, 27, 14, 5), "14:05"), (datetime(2026, 10, 26, 9, 0), "ayer"),
                                              (datetime(2026, 3, 2, 9, 0), "2 mar"), (datetime(2025, 3, 2, 9, 0), "02/03/25")])
def test_fecha_corta(cuando, esperado):
    assert fecha_corta(cuando, date(2026, 10, 27)) == esperado


# ---------- borrador compartido ----------

def test_redactar_pone_el_borrador_en_la_ventana_y_las_ediciones_se_envian(monkeypatch):
    bus, falso = _Bus(), _GmailFalso({})
    monkeypatch.setattr(google_cuenta, "servicio", lambda nombre, version: falso)
    monkeypatch.setattr(google_cuenta, "exigir_envio", lambda: None)
    r = Redaccion(bus)
    assert "Borrador listo" in r.redactar_correo("ana@x.cl", "Hola", "Texto de AXIOM")
    assert ("ventana", {"nombre": "correo", "accion": "redactar"}) in bus.eventos
    r.editar(cuerpo="Texto que corregí yo")  # lo que escribe el usuario en la ventana
    assert r.enviar_borrador() == "Enviado a ana@x.cl: «Hola»."
    enviado = email.message_from_bytes(base64.urlsafe_b64decode(falso.enviado["raw"]), policy=email.policy.default)
    assert enviado.get_content().strip() == "Texto que corregí yo"  # se envía lo editado, no lo que escribió AXIOM
    assert r.actual() is None and bus.eventos[-1] == ("ventana", {"nombre": "correo", "accion": "enviado", "para": "ana@x.cl"})


def test_sin_borrador_no_envia_nada_y_un_destinatario_raro_avisa():
    r = Redaccion(_Bus())
    assert r.enviar_borrador().startswith("No hay ningún borrador")
    assert "falta una dirección" in r.redactar_correo("Ana", "Hola", "Texto")


def test_responder_desde_axiom_trae_el_hilo(monkeypatch):
    monkeypatch.setattr(google_cuenta, "servicio", lambda nombre, version: _GmailFalso({"a1": _mensaje("a1", "Reunión")}))
    r = Redaccion(_Bus())
    r.redactar_correo("", "", "Ahí estaré.", en_respuesta_a="a1")
    b = r.actual()
    assert b.para == "ana@x.cl" and b.asunto == "Re: Reunión" and b.hilo == "h-a1" and b.cuerpo.startswith("Ahí estaré.")


def test_enviar_pasa_por_los_permisos():
    assert Redaccion.enviar_borrador._axiom_riesgo == "preguntar" and Redaccion.redactar_correo._axiom_riesgo == "seguro"


def test_falta_el_permiso_de_enviar_hasta_reconectar(tmp_path, monkeypatch):
    token = tmp_path / "token.json"
    monkeypatch.setattr(google_cuenta, "TOKEN", token)
    monkeypatch.setattr(google_cuenta, "CUENTA", tmp_path / "cuenta.json")
    token.write_text(json.dumps({"scopes": ["https://www.googleapis.com/auth/gmail.readonly",
                                            "https://www.googleapis.com/auth/calendar.events"]}), encoding="utf-8")
    assert google_cuenta.ENVIAR in google_cuenta.faltan_permisos()
    with pytest.raises(google_cuenta.SinConectar, match="permiso nuevo"):
        google_cuenta.exigir_envio()
    assert "falta un permiso nuevo" in google_cuenta.estado()
    token.write_text(json.dumps({"scopes": google_cuenta.PERMISOS}), encoding="utf-8")
    assert google_cuenta.faltan_permisos() == []


def test_al_renovar_pide_solo_los_permisos_que_la_conexion_tiene(tmp_path, monkeypatch):
    """El error del 27/10: pedir gmail.send al renovar un token que no lo tenía hacía que Google rechazara todo."""
    from google.oauth2.credentials import Credentials

    concedidos = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/calendar.events"]
    token = tmp_path / "token.json"
    token.write_text(json.dumps({"token": "viejo", "refresh_token": "r", "client_id": "c", "client_secret": "s",
                                 "token_uri": "https://oauth2.googleapis.com/token", "scopes": concedidos,
                                 "expiry": "2020-01-01T00:00:00Z"}), encoding="utf-8")
    monkeypatch.setattr(google_cuenta, "TOKEN", token)
    pedidos = []

    def renovar(self, request):
        pedidos.append(list(self.scopes or []))
        self.token, self.expiry = "nuevo", None

    monkeypatch.setattr(Credentials, "refresh", renovar)
    google_cuenta.credenciales()
    assert pedidos == [concedidos]  # sin gmail.send


# ---------- clima ----------

def _wttr() -> str:
    def tramos(base):
        return [{"time": str(h * 300), "tempC": str(base + h), "chanceofrain": str(10 * h), "weatherCode": "113" if h < 4 else "176",
                 "lang_es": [{"value": "Despejado" if h < 4 else "Lluvia moderada a intervalos"}]} for h in range(8)]
    sol = [{"sunrise": "06:47 AM", "sunset": "06:04 PM"}]
    return json.dumps({"current_condition": [{"temp_C": "18", "FeelsLikeC": "17", "humidity": "74", "windspeedKmph": "6",
                                              "uvIndex": "3", "weatherCode": "122", "lang_es": [{"value": "Nublado"}]}],
                       "weather": [{"date": f"2026-10-{d}", "mintempC": "10", "maxtempC": "25", "astronomy": sol,
                                    "hourly": tramos(10)} for d in (27, 28, 29)]})


def test_pronostico_ahora_horas_y_dias():
    p = leer_pronostico(_wttr(), "Santiago", ahora=datetime(2026, 10, 27, 14, 10))
    assert (p.temp, p.sensacion, p.humedad, p.viento, p.uv, p.descripcion) == (18, 17, 74, 6, 3, "Nublado")
    assert (p.amanecer, p.atardecer) == ("06:47", "18:04")
    assert p.horas[0].cuando == datetime(2026, 10, 27, 12, 0)  # el tramo de 3 h que está corriendo
    assert len(p.horas) == 8 and p.horas[-1].cuando == datetime(2026, 10, 28, 9, 0)
    assert p.horas[0].icono == "🌦️" and p.horas[3].icono == "🌦️"  # lluvia: igual de día o de noche
    assert p.horas[4].icono == "🌙" and p.horas[6].icono == "🌙" and p.horas[7].icono == "☀️"  # despejado: 0h y 6h luna, 9h sol
    assert [d.fecha.day for d in p.dias] == [27, 28, 29] and p.dias[0].lluvia == 70 and (p.dias[0].minima, p.dias[0].maxima) == (10, 25)


@pytest.mark.parametrize("texto, esperado", [("06:47 AM", "06:47"), ("06:04 PM", "18:04"), ("12:10 AM", "00:10"),
                                             ("12:30 PM", "12:30"), ("raro", "raro")])
def test_hora_24(texto, esperado):
    assert hora_24(texto) == esperado


def test_iconos_y_nombre_del_dia():
    assert icono(113) == "☀️" and icono(113, de_noche=True) == "🌙" and icono(389) == "⛈️" and icono(338) == "❄️"
    assert nombre_dia(date(2026, 10, 27), date(2026, 10, 27)) == "Hoy" and nombre_dia(date(2026, 10, 29), date(2026, 10, 27)) == "Jue"


# ---------- abrirlas por voz y por contexto ----------

@pytest.mark.parametrize("texto, esperado", [
    ("muéstrame mis correos", ("correo", "mostrar", "")),
    ("Axi, abre mis correos no leídos", ("correo", "mostrar", "no_leidos")),
    ("muéstrame todos los correos", None),  # «todos» antes del objeto: lo entiende el cerebro (mostrar_correos)
    ("abre gmail", ("correo", "mostrar", "")),
    ("abre el correo de Juan", None),  # un correo puntual: lo busca el cerebro
    ("cierra el correo", ("correo", "cerrar", "")),
    ("pon el clima", ("clima", "mostrar", "")),
    ("muéstrame el pronóstico de la semana", ("clima", "mostrar", "")),
    ("pon el tiempo de cocción en 20 minutos", None),
    ("muéstrame la temperatura del pc", ("pc", "mostrar", "")),
    ("muéstrame el espacio en disco", ("discos", "mostrar", "")),
    ("muéstrame los procesos que más consumen", ("procesos", "mostrar", "")),
    ("abre el modelo local", ("modelo", "mostrar", "")),
    ("pon un pomodoro", ("pomodoro", "mostrar", "")),
])
def test_pedido_directo_de_cada_ventana(texto, esperado):
    assert pedido_de_ventana(texto, date(2026, 10, 27)) == esperado


@pytest.mark.parametrize("texto, ventanas", [
    ("¿va a llover mañana?", {"clima"}),
    ("¿qué tengo mañana?", {"calendario"}),
    ("¿tengo correos nuevos?", {"correo"}),
    ("¿cómo está la temperatura del cpu?", {"pc"}),
    ("¿cuánto espacio libre me queda?", {"discos"}),
    ("¿qué me está consumiendo tanto?", {"procesos"}),
    ("¿a cuántos tokens por segundo va el modelo local?", {"modelo"}),
    ("abre steam", set()),
])
def test_ventanas_por_contexto(texto, ventanas):
    assert ventanas_de(texto) == ventanas


def test_cada_herramienta_de_tema_tiene_su_ventana():
    assert set(VENTANA_DE_HERRAMIENTA.values()) <= set(NOMBRES)


def test_herramientas_de_ventanas():
    bus = _Bus()
    v = Ventanas(bus)
    assert v.mostrar_correos("todos").endswith("en pantalla.") and bus.eventos[-1][1] == {
        "nombre": "correo", "accion": "mostrar", "filtro": "todos"}
    assert v.mostrar_ventana("clima", cerrar=True) == "Cerré el clima."
    with pytest.raises(ValueError):
        v.mostrar_ventana("correo")  # el correo tiene su propia herramienta (con filtro)
    # 31/10: Gemma no pudo cerrar correo, calendario ni mercado con esta herramienta; ahora cierra cualquiera.
    for nombre in ("correo", "calendario", "mercado", "todas"):
        assert v.mostrar_ventana(nombre, cerrar=True).startswith("Cerré")
        assert bus.eventos[-1][1] == {"nombre": nombre, "accion": "cerrar"}
    with pytest.raises(ValueError):
        v.mostrar_ventana("mercado")
    assert pedido_de_ventana("cierra los widgets") == ("todas", "cerrar", "")
    assert pedido_de_ventana("Axi, cierra todas las ventanas de AXIOM por favor") == ("todas", "cerrar", "")
    assert pedido_de_ventana("cierra todas las ventanas") is None  # pueden ser tus programas: decide el cerebro
    assert pedido_de_ventana("muestra los widgets") is None
