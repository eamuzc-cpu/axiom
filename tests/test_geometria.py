"""Geometría del HUD sin ventanas: qué borde agarras, cuánto mide el chat al cambiar de tamaño,
dónde se abre el panel y la burbuja, y cuál es la posición guardada del orbe."""
from PyQt6.QtCore import QRect, QRectF, QSize

from axiom.hud.geometria import bordes_en, destino_panel, inicio_animacion, posicion_orbe, redimensionar, ubicar_burbuja

PANTALLA = QRect(0, 0, 1920, 1040)
CAJA = QRectF(0, 0, 400, 600)  # el área pintada del panel, sin la sombra
ORBE = QRect(1800, 950, 60, 60)  # orbe abajo a la derecha


def test_bordes_adentro_y_en_cada_lado():
    assert bordes_en(CAJA, 200, 300) == ""  # adentro: no agarra nada
    assert bordes_en(CAJA, 2, 300) == "L"
    assert bordes_en(CAJA, 200, 2) == "T"
    assert bordes_en(CAJA, 397, 300) == "R"


def test_las_esquinas_agarran_mas_area():
    assert bordes_en(CAJA, 3, 3) == "LT"  # dentro de ESQUINA (18 px), aunque no esté en el borde fino
    assert bordes_en(CAJA, 397, 597) == "RB"


def test_redimensionar_por_un_borde():
    g = redimensionar(QRect(100, 100, 300, 400), "R", 50, 0, QSize(200, 200))
    assert g.width() == 350 and g.height() == 400 and g.left() == 100


def test_redimensionar_nunca_baja_del_minimo():
    g = redimensionar(QRect(100, 100, 300, 400), "L", 500, 0, QSize(200, 200))
    assert g.width() >= 200  # arrastrar de más no achica más que el mínimo
    assert g.right() == 399  # el borde opuesto no se mueve


def test_el_panel_se_abre_del_lado_donde_hay_espacio():
    destino = destino_panel(ORBE, PANTALLA, 392, 580)
    assert destino.x() == 1477 and destino.y() == 400  # arriba y a la izquierda del orbe (QRect.right() = x + ancho - 1)
    assert PANTALLA.contains(destino)


def test_el_panel_no_se_sale_de_la_pantalla():
    orbe = QRect(0, 0, 60, 60)  # esquina arriba a la izquierda
    destino = destino_panel(orbe, PANTALLA, 392, 580)
    assert PANTALLA.contains(destino)


def test_la_animacion_entra_desde_la_esquina_del_orbe():
    destino = destino_panel(ORBE, PANTALLA, 392, 580)
    inicio, esquina = inicio_animacion(destino, ORBE)
    assert esquina == "LT"
    assert inicio.width() < destino.width()  # entra al 94 %, no de la nada


def test_posicion_guardada_si_el_monitor_sigue_conectado():
    assert posicion_orbe({"orbe": [100, 100]}, (1700, 900), [PANTALLA], 90) == (100, 100)


def test_posicion_por_defecto_si_el_monitor_ya_no_esta():
    assert posicion_orbe({"orbe": [5000, 5000]}, (1700, 900), [PANTALLA], 90) == (1700, 900)


def test_posicion_por_defecto_si_el_archivo_esta_roto():
    assert posicion_orbe({}, (1700, 900), [PANTALLA], 90) == (1700, 900)
    assert posicion_orbe({"orbe": "x"}, (1700, 900), [PANTALLA], 90) == (1700, 900)


def test_la_burbuja_sale_al_lado_contrario_del_orbe_y_queda_en_pantalla():
    x, y = ubicar_burbuja(ORBE, PANTALLA, 368, 100)
    assert (x, y) == (1450, 929)  # a la izquierda del orbe, centrada en su alto (centro = 979)
    assert PANTALLA.contains(QRect(x, y, 368, 100))
