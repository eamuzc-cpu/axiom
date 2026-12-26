import json

from axiom.hud import datos


def test_clima_indicadores_y_noticias():
    clima = json.dumps({"current_condition": [{"temp_C": "24", "weatherDesc": [{"value": "Soleado"}], "lang_es": [{"value": "Despejado"}]}],
                        "weather": [{"mintempC": "12", "maxtempC": "26", "hourly": [{"chanceofrain": "0"}, {"chanceofrain": "30"}]},
                                    {"mintempC": "10", "maxtempC": "20", "hourly": []}]})
    assert datos.leer_clima(clima) == {"temp": 24, "desc": "Despejado", "min": 12, "max": 26, "lluvia": 30, "manana": "10-20 °C"}
    assert datos.leer_indicadores('{"dolar": {"valor": 987.03}, "uf": {"valor": 41162.7}, "x": {}}') == {"dolar": 987.03, "uf": 41162.7}
    rss = b"<rss><channel><item><title>Sube el dolar - La Tercera</title></item><item><title>Otra - Cooperativa</title></item></channel></rss>"
    assert datos.leer_noticias(rss) == ["Sube el dolar", "Otra"]


def test_la_tarjeta_sale_solo_con_el_tema_preguntado():
    assert datos.temas_de("¿Va a llover mañana?") == {"clima"}
    assert datos.temas_de("¿Cuánta VRAM libre tengo?") == {"pc"}
    assert datos.temas_de("¿Cómo está el dólar y la UF?") == {"indicadores"}
    assert datos.temas_de("¿Qué hora es?") == {"hora"}
    assert datos.temas_de("abre steam") == set() and datos.temas_de("cuéntame un chiste") == set()
    assert datos.TEMA_DE_HERRAMIENTA["estado_gpu"] == "pc"


def test_mostrar_solo_las_secciones_pedidas():
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QRect
    from PyQt6.QtWidgets import QApplication

    from axiom.hud.widgets import Widgets

    _qt = QApplication.instance() or QApplication([])
    w = Widgets()
    w.mostrar_temas({"clima"}, QRect(1700, 900, 160, 160))
    assert w.isVisible() and w.temp.isVisible() and not w.hora.isVisible() and not w.caja_pc.isVisible()
    w.mostrar_temas({"pc", "hora"}, QRect(1700, 900, 160, 160))
    assert w.caja_pc.isVisible() and w.hora.isVisible() and not w.temp.isVisible() and not w.noticia.isVisible()
    w.mostrar_temas({"cosa rara"}, QRect(1700, 900, 160, 160))  # tema desconocido: no cambia nada
    assert w.caja_pc.isVisible()
    chat = QRect(1500, 300, 420, 608)
    w.mostrar_temas({"clima"}, chat, al_lado=True)  # con el chat abierto: pegada a su lado, sin taparlo
    assert w.isVisible() and w.geometry().right() <= chat.left() + 28 + 1 and w.geometry().top() == chat.top()
    w.hide()


def test_musica_desde_los_titulos_de_ventana():
    assert datos.musica_desde_ventanas(["AXIOM", "Don Toliver - No Idea - YouTube Music - Google Chrome"]) == "Don Toliver - No Idea"
    assert datos.musica_desde_ventanas(["Netflix - Google Chrome", "YouTube - Google Chrome"]) is None  # portada, no un video
    assert datos.musica_desde_ventanas(["Spotify Free"]) is None
    assert datos.musica_desde_ventanas(["Bad Bunny - Titi me pregunto - YouTube - Microsoft Edge"]) == "Bad Bunny - Titi me pregunto"
