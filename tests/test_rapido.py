"""Catálogo de órdenes rápidas: cada frase va a la herramienta correcta sin LLM, y lo que no calza va al cerebro."""
from datetime import datetime

import pytest

from axiom.rapido import Especial, Llamada, calcular, en_palabras, es_cancelacion, orden_rapida

AHORA = datetime(2026, 10, 27, 14, 5, 30)


def _orden(texto):
    return orden_rapida(texto, "Santiago", AHORA)


@pytest.mark.parametrize("texto, herramienta, args", [
    ("Axi, sube el volumen", "volumen", {"cambio": 10}),
    ("bájale harto al volumen", None, None),  # orden rara: al cerebro
    ("baja el volumen un poco por favor", "volumen", {"cambio": -10}),
    ("pon el volumen al 35%", "volumen", {"porcentaje": 35}),
    ("silencia el pc", "volumen", {"silenciar": "si"}),
    ("activa el sonido", "volumen", {"silenciar": "no"}),
    ("abre la carpeta de descargas", "abrir", None),
    ("cierra chrome", "cerrar", {"texto": "chrome", "todo": True}),
    ("cierra la pestaña de YouTube", "pestana", {"accion": "cerrar", "destino": "YouTube"}),
    ("cierra esta pestaña", "pestana", {"accion": "cerrar"}),
    ("cierra Netflix", "cerrar", {"texto": "Netflix"}),
    ("siguiente pestaña", "pestana", {"accion": "siguiente"}),
    ("nueva pestaña", "pestana", {"accion": "nueva"}),
    ("recarga la página", "pestana", {"accion": "recargar"}),
    ("ve a la pestaña de Gmail", "pestana", {"accion": "ir", "destino": "Gmail"}),
    ("qué pestañas tengo abiertas", "pestana", {"accion": "listar"}),
    ("minimiza todo", "presionar_teclas", {"combinacion": "win+d"}),
    ("pon Spotify a la izquierda", "ordenar_ventana", {"titulo": "Spotify", "posicion": "izquierda"}),
    ("bloquea el pc", "energia", {"accion": "bloquear"}),
    ("apaga el computador", "energia", {"accion": "apagar"}),
    ("Apaga el PC", "energia", {"accion": "apagar"}),  # 31/10 por Telegram (la música lo atrapaba antes: test_musica)
    ("cancela el apagado", "energia", {"accion": "cancelar"}),
    ("¿cuánta VRAM tengo libre?", "estado_gpu", {}),
    ("¿tengo internet?", "red", {}),
    ("cuánto espacio me queda", "disco", {}),
    ("¿va a llover hoy?", "clima", {"ciudad": "Santiago"}),
    ("dame las noticias", "noticias", {"cantidad": 5, "breve": True}),
    ("qué tengo copiado", "portapapeles_leer", {}),
    ("qué copié hoy", "historial_portapapeles", {"cantidad": 10}),
    ("pausa el pomodoro", "pausar_pomodoro", {}),
    ("detén el pomodoro", "detener_pomodoro", {}),
    ("anota que mañana llamo al banco", "anotar", None),
    ("activa el modo trabajo", "modo", {"nombre": "trabajo"}),
    ("pon Thriller en youtube", "reproducir", {"busqueda": "Thriller", "donde": "youtube"}),
    ("qué ves en la cámara", "camara_web", None),
    ("copia el texto de la pantalla", "ocr_pantalla_o_pdf", {"ruta_o_region": "", "copiar": True}),
    ("pasa el sonido a los audífonos", "cambiar_dispositivo_audio", {"dispositivo": "audífonos", "tipo": "salida"}),
    ("graba la reunión de ventas", "grabar_reunion", {"accion": "iniciar", "titulo": "ventas"}),
    ("detén la grabación de la reunión", "grabar_reunion", {"accion": "detener"}),
    ("mándame la última captura a telegram", "enviar_a_telegram", {"ruta": "ultima_captura"}),
])
def test_cada_frase_va_a_su_herramienta(texto, herramienta, args):
    orden = _orden(texto)
    if herramienta is None:
        assert orden is None
        return
    assert isinstance(orden, Llamada) and orden.herramienta == herramienta, orden
    if args is not None:
        assert orden.args == args


def test_recordatorios_y_temporizadores_calculan_la_hora():
    assert _orden("recuérdame en 10 minutos sacar la ropa").args == {"hora": "14:16", "tarea": "sacar la ropa"}
    assert _orden("avísame en media hora").args["hora"] == "14:36"
    assert _orden("pon un temporizador de cinco minutos").args["hora"] == "14:11"
    assert _orden("recuérdame a las 5 de la tarde que llame a mamá").args == {"hora": "17:00", "tarea": "llame a mamá"}
    assert _orden("avísame a las 3 que salga").args["hora"] == "15:00"  # dicho a las 14:05: la tarde
    assert _orden("pon una alarma a las 7:30").args["hora"] == "07:30"


def test_respuestas_directas_sin_herramienta():
    assert _orden("¿qué hora es?") == "Son las 14:05."
    assert _orden("Axi, ¿qué día es hoy?") == "Hoy es martes 27 de octubre de 2026."
    assert _orden("cuánto es 25 por 4 más 3") == "Son 103."
    assert _orden("calcula el 15 por ciento de 2.000") == "Son 300."


@pytest.mark.parametrize("texto, especial", [
    ("abre Steam", Especial("abrir", "Steam")), ("ábreme youtube", Especial("abrir", "youtube")),
    ("cuánta ram tengo", Especial("ram_cpu")), ("a cuánto está el dólar", Especial("indicador", "dolar")),
    ("léeme lo que tengo seleccionado", Especial("leer_seleccion")), ("Axi, dicta", Especial("dictar")),
])
def test_especiales(texto, especial):
    assert _orden(texto) == especial


@pytest.mark.parametrize("texto", [
    "abre el archivo informe.pdf de la carpeta de ventas",  # no es un programa
    "busca un video para aprender a abrir Excel",
    "cuánto es el pasaje a Valparaíso",
    "anota que me gusta el café sin azúcar",  # es un gusto: lo conversa el cerebro
    "modo local",  # cambio de cerebro, no un modo de apps
    "explícame cómo funciona la fotosíntesis en las plantas",
    "pon una reunión mañana a las 10 en el calendario con Juan y Pedro para revisar el informe",
])
def test_lo_que_no_es_orden_va_al_cerebro(texto):
    assert _orden(texto) is None


def test_calculadora_segura():
    assert calcular("2,5 x 4") == 10
    assert calcular("raíz de 81") == 9
    assert calcular("2 elevado a 10") == 1024
    for malo in ("__import__('os')", "2 ** 1000", "hola", ""):
        with pytest.raises((ValueError, SyntaxError)):
            calcular(malo)
    assert en_palabras(1234567) == "1.234.567" and en_palabras(2.5) == "2,5"


@pytest.mark.parametrize("texto, esperado", [("basta", True), ("Axi, cancela", True), ("para", True),
                                             ("cállate por favor", True), ("para la música", False),
                                             ("cancela la reunión del lunes con Juan", False)])
def test_cancelacion(texto, esperado):
    assert es_cancelacion(texto) is esperado
