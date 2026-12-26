"""Calendario de la HUD (grilla, eventos por día, pedidos por voz, ubicación) y el atajo para escuchar."""
from datetime import date, datetime

import pytest
from PyQt6.QtCore import QRect

from axiom.hud.atajo import AtajoGlobal, leer_combinacion
from axiom.hud.calendario_datos import (COLOR_DEFECTO, Evento, fecha_pedida, leer_evento, mover_mes, por_dia, proximos,
                                        rango_a_traer, semanas_del_mes, titulo_dia)
from axiom.hud.componentes import SOMBRA
from axiom.hud.geometria import al_lado, alrededor, lugar_libre, repartir
from axiom.ventanas import Ventanas, mes_nombrado, pedido_de_ventana

HOY = date(2026, 10, 27)  # martes


# ---------- grilla y eventos ----------

def test_la_grilla_va_de_lunes_a_domingo_y_siempre_mide_seis_semanas():
    semanas = semanas_del_mes(2026, 10)  # octubre de 2026 parte un jueves
    assert len(semanas) == 6 and all(len(s) == 7 for s in semanas)
    assert semanas[0][0] == date(2026, 9, 28) and all(s[0].weekday() == 0 for s in semanas)
    dias = [d for s in semanas for d in s]
    assert date(2026, 10, 1) in dias and date(2026, 10, 31) in dias


def test_mover_mes_cruza_el_anio():
    assert mover_mes(2026, 12, 1) == (2027, 1)
    assert mover_mes(2026, 1, -1) == (2025, 12)
    assert mover_mes(2026, 10, 14) == (2027, 12)


def test_el_rango_cubre_la_grilla_y_una_semana_mas():
    desde, hasta = rango_a_traer(2026, 10)
    assert desde == date(2026, 9, 28) and hasta == date(2026, 11, 16)


def test_eventos_con_hora_de_dia_completo_y_de_varios_dias():
    con_hora = leer_evento({"summary": "Reunión", "colorId": "11", "location": "Oficina",
                            "start": {"dateTime": "2026-10-28T15:00:00-03:00"}, "end": {"dateTime": "2026-10-28T16:00:00-03:00"}})
    esperado = datetime.fromisoformat("2026-10-28T15:00:00-03:00").astimezone().replace(tzinfo=None)
    assert con_hora.inicio == esperado and not con_hora.todo_el_dia and con_hora.color == "#D50000"
    viaje = leer_evento({"summary": "Viaje", "start": {"date": "2026-10-30"}, "end": {"date": "2026-11-02"}})
    assert viaje.todo_el_dia and viaje.color == COLOR_DEFECTO
    assert viaje.dias() == [date(2026, 10, 30), date(2026, 10, 31), date(2026, 11, 1)]  # el fin es exclusivo
    assert viaje.hora() == "Todo el día"


def test_un_evento_que_pasa_la_medianoche_sale_en_los_dos_dias():
    fiesta = Evento("Fiesta", datetime(2026, 10, 31, 22, 0), datetime(2026, 11, 1, 2, 0), False)
    assert fiesta.dias() == [date(2026, 10, 31), date(2026, 11, 1)]
    corto = Evento("Café", datetime(2026, 10, 31, 22, 0), datetime(2026, 11, 1, 0, 0), False)
    assert corto.dias() == [date(2026, 10, 31)]  # termina justo a medianoche: no ocupa el día siguiente


def test_por_dia_pone_primero_los_de_dia_completo():
    tarde = Evento("Tarde", datetime(2026, 10, 28, 18, 0), datetime(2026, 10, 28, 19, 0), False)
    manana = Evento("Mañana", datetime(2026, 10, 28, 9, 0), datetime(2026, 10, 28, 10, 0), False)
    feriado = Evento("Feriado", datetime(2026, 10, 28), datetime(2026, 10, 29), True)
    assert [e.titulo for e in por_dia([tarde, manana, feriado])[date(2026, 10, 28)]] == ["Feriado", "Mañana", "Tarde"]


def test_proximos_siempre_muestra_el_dia_elegido_y_despues_solo_los_que_tienen_algo():
    reunion = Evento("Reunión", datetime(2026, 10, 30, 9, 0), datetime(2026, 10, 30, 10, 0), False)
    lista = proximos(por_dia([reunion]), HOY, 7)
    assert [d for d, _ in lista] == [HOY, date(2026, 10, 30)] and lista[0][1] == []


def test_titulo_del_dia():
    assert titulo_dia(HOY, HOY) == "Hoy, martes 27 de octubre"
    assert titulo_dia(date(2026, 10, 28), HOY) == "Mañana, miércoles 28 de octubre"
    assert titulo_dia(date(2026, 10, 30), HOY) == "Viernes 30 de octubre"


@pytest.mark.parametrize("texto, fecha", [("2026-12", date(2026, 12, 1)), ("2026-12-05", date(2026, 12, 5)),
                                          ("", None), ("diciembre", None), ("2026-13", None)])
def test_fecha_pedida(texto, fecha):
    assert fecha_pedida(texto) == fecha


# ---------- pedirlo por voz ----------

@pytest.mark.parametrize("texto, esperado", [
    ("Axi, ponme el calendario en pantalla", ("calendario", "mostrar", "")),
    ("muéstrame el calendario", ("calendario", "mostrar", "")),
    ("abre mi calendario", ("calendario", "mostrar", "")),
    ("muéstrame mi agenda", ("calendario", "mostrar", "")),
    ("AXIOM, muéstrame el calendario de diciembre", ("calendario", "mostrar", "2026-12")),
    ("muestra el calendario de enero", ("calendario", "mostrar", "2027-01")),  # enero ya pasó este año: el que viene
    ("ponme el calendario del próximo mes", ("calendario", "mostrar", "2026-11")),
    ("Axi, cierra el calendario", ("calendario", "cerrar", "")),
    ("pon una reunión en el calendario el jueves", None),  # crear un evento no abre la ventana
    ("qué tengo en el calendario mañana", None),  # una pregunta: la responde el cerebro
])
def test_pedido_de_ventana(texto, esperado):
    assert pedido_de_ventana(texto, HOY) == esperado


def test_proximo_mes_en_diciembre_es_enero_del_anio_siguiente():
    assert mes_nombrado("el próximo mes", date(2026, 12, 10)) == "2027-01"


def test_la_herramienta_emite_el_evento_y_valida_la_fecha():
    eventos = []
    bus = type("Bus", (), {"emitir": lambda self, tipo, **d: eventos.append((tipo, d))})()
    ventanas = Ventanas(bus)
    assert "en pantalla" in ventanas.mostrar_calendario("2026-12")
    assert eventos == [("ventana", {"nombre": "calendario", "accion": "mostrar", "fecha": "2026-12"})]
    ventanas.mostrar_calendario(cerrar=True)
    assert eventos[-1][1]["accion"] == "cerrar"
    with pytest.raises(ValueError):
        ventanas.mostrar_calendario("diciembre")


# ---------- ubicación junto al chat ----------

def test_junto_al_chat_del_lado_con_espacio_y_sin_salirse():
    pantalla = QRect(0, 0, 1920, 1040)
    chat_derecha = QRect(1500, 300, 392 + 2 * SOMBRA, 580 + 2 * SOMBRA)
    x, y = al_lado(chat_derecha, pantalla, 372, 610)
    assert x + 372 - SOMBRA == chat_derecha.left() + SOMBRA - 10 and y == 300  # a su izquierda, 10 px entre lo visible
    chat_izquierda = QRect(20, 600, 420, 608)
    x, y = al_lado(chat_izquierda, pantalla, 372, 610)
    assert x > chat_izquierda.left() and y + 610 <= 1040  # a su derecha y sin salirse por abajo


# ---------- regla: las ventanas no se pisan al aparecer ----------

PANTALLA = QRect(0, 0, 1920, 1040)


def _visible(x, y, ancho, alto, margen=SOMBRA):
    return QRect(x + margen, y + margen, ancho - 2 * margen, alto - 2 * margen)


def test_una_candidata_libre_se_usa_tal_cual():
    assert lugar_libre(372, 610, [], PANTALLA, [(100, 100)]) == (100, 100)


def test_si_la_primera_choca_toma_la_siguiente():
    chat = _visible(80, 80, 420, 608)
    assert lugar_libre(372, 610, [chat], PANTALLA, [(100, 100), (900, 100)]) == (900, 100)


def test_si_todas_chocan_busca_un_hueco_que_no_toque_nada():
    ocupados = [_visible(1400, 300, 420, 608), QRect(1700, 900, 90, 90)]  # el chat y la esfera del orbe
    x, y = lugar_libre(380, 470, ocupados, PANTALLA, [(1450, 320), (1300, 400)])
    nueva = _visible(x, y, 380, 470)
    assert PANTALLA.contains(nueva) and not any(nueva.adjusted(-10, -10, 10, 10).intersects(o) for o in ocupados)


def test_sin_espacio_al_menos_queda_dentro_de_la_pantalla():
    llena = [QRect(0, 0, 1920, 1040)]
    x, y = lugar_libre(372, 610, llena, PANTALLA, [(5000, 5000)])
    assert PANTALLA.contains(_visible(x, y, 372, 610))


def test_pegada_a_otra_queda_a_diez_pixeles_de_lo_visible():
    vecino = QRect(500, 200, 400, 600)
    derecha, izquierda, abajo, arriba = alrededor(vecino, 360, 330)
    assert _visible(*derecha, 360, 330).left() - _visible(500, 200, 400, 600).right() == 11  # 10 px de aire entre medio
    assert _visible(500, 200, 400, 600).left() - _visible(*izquierda, 360, 330).right() == 11
    assert _visible(*abajo, 360, 330).top() - _visible(500, 200, 400, 600).bottom() == 11


def test_varias_ventanas_seguidas_no_se_pisan():
    """Como cuando por contexto aparecen varias juntas: cada una mira las que ya quedaron."""
    ocupados, tamanos = [QRect(1700, 900, 90, 90)], [(372, 610), (420, 640), (380, 470), (360, 330), (380, 400)]
    for ancho, alto in tamanos:
        candidatos = [(1400, 300)] + [c for o in ocupados for c in alrededor(o.adjusted(-SOMBRA, -SOMBRA, SOMBRA, SOMBRA), ancho, alto)]
        x, y = lugar_libre(ancho, alto, ocupados, PANTALLA, candidatos)
        nueva = _visible(x, y, ancho, alto)
        assert PANTALLA.contains(nueva) and not any(nueva.intersects(o) for o in ocupados), (ancho, alto)
        ocupados.append(nueva)


def test_la_bienvenida_reparte_las_ventanas_parejas_sin_apilarlas():
    area = QRect(0, 0, 1700, 1040)  # la pantalla sin la franja del orbe
    tamanos = [(380, 470), (420, 560), (420, 640), (372, 610)]  # clima, noticias, correo, calendario
    pos = repartir(tamanos, area)
    cajas = [_visible(x, y, w, h) for (x, y), (w, h) in zip(pos, tamanos)]
    assert all(area.contains(c) for c in cajas)
    assert len({c.top() + c.height() // 2 for c in cajas}) == 1  # una fila, centradas a la misma altura
    huecos = [b.left() - a.right() for a, b in zip(cajas, cajas[1:])] + [cajas[0].left() - area.left()]
    assert max(huecos) - min(huecos) <= 2 and min(huecos) > 0  # el mismo aire entre todas
    cinco = repartir(tamanos + [(600, 450)], area)  # con el gráfico del mercado ya no caben en una fila
    assert len({y for _, y in cinco}) > 1 and len(set(cinco)) == 5


# ---------- atajo ----------

@pytest.mark.parametrize("texto, esperado", [("ctrl+space", (0x0002, 0x20)), ("Ctrl + Shift + Space", (0x0006, 0x20)),
                                             ("f8", (0, 0x77)), ("ctrl+alt+k", (0x0003, ord("K"))), ("win+3", (0x0008, 0x33))])
def test_leer_combinacion(texto, esperado):
    assert leer_combinacion(texto) == esperado


@pytest.mark.parametrize("texto", ["ctrl+raton", "hiper+space", ""])
def test_una_combinacion_rara_explica_el_formato(texto):
    with pytest.raises(ValueError, match="ctrl\\+space"):
        leer_combinacion(texto)


def test_el_atajo_se_puede_soltar_y_volver_a_registrar():
    """El arreglo: antes, el segundo iniciar() devolvía el resultado viejo sin registrar nada."""
    atajo = AtajoGlobal(lambda: None, *leer_combinacion("ctrl+alt+shift+f12"), ident=97)  # combinación que nadie usa
    try:
        assert atajo.iniciar() and atajo.activo
        atajo.detener()
        assert not atajo.activo
        assert atajo.iniciar() and atajo.activo  # el orbe volvió: se registra de nuevo
    finally:
        atajo.detener()
