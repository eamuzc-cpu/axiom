"""Archivos arrastrados al orbe o al chat, capturas para comentar y el lector de lo seleccionado."""
import asyncio
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from axiom.adjuntos import TOPE_DEFECTO, Adjuntos, extraer_texto, pedido_de_captura
from axiom.nucleo.conversacion import ConversacionMixin


class _Bus:
    def __init__(self):
        self.eventos = []

    def emitir(self, tipo, **datos):
        self.eventos.append((tipo, datos))


@pytest.mark.parametrize("texto, esperado", [
    ("Axi, toma una captura", ("nueva", False)),
    ("sácame un pantallazo y dime qué opinas", ("nueva", True)),
    ("¿qué opinas de mi pantalla?", ("nueva", True)),
    ("dime qué hay en la pantalla", ("nueva", True)),
    ("captura la pantalla", ("nueva", False)),
    ("¿qué ves en esta captura?", ("ultima", True)),
    ("revisa la última captura", ("ultima", True)),
    ("apaga la pantalla", None),
    ("sube el brillo de la pantalla", None),
    ("¿qué hora es?", None),
])
def test_pedido_de_captura(texto, esperado):
    assert pedido_de_captura(texto) == esperado


def test_extraer_texto_de_texto_codigo_word_y_rechazar_binarios(tmp_path):
    (tmp_path / "a.md").write_bytes("# Título\nñandú".encode("utf-8"))
    (tmp_path / "viejo.txt").write_bytes("canción".encode("cp1252"))
    (tmp_path / "x.bin").write_bytes(b"MZ\x00\x01\x02")
    assert extraer_texto(tmp_path / "a.md") == "# Título\nñandú"
    assert extraer_texto(tmp_path / "viejo.txt") == "canción"
    with pytest.raises(ValueError):
        extraer_texto(tmp_path / "x.bin")
    from docx import Document

    doc = Document()
    doc.add_paragraph("Informe de ventas")
    doc.save(tmp_path / "informe.docx")
    assert extraer_texto(tmp_path / "informe.docx") == "Informe de ventas"


def test_el_archivo_va_una_sola_vez_con_el_pedido_y_lo_que_no_cabe_se_pide_aparte(tmp_path):
    largo = tmp_path / "largo.txt"
    largo.write_text("x" * 10_000 + "FIN", encoding="utf-8")
    a = Adjuntos(_Bus(), ver=None, capturas=tmp_path)
    asyncio.run(a.adjuntar([largo, tmp_path / "no_existe.txt", tmp_path]))
    tipos = [t for t, _ in a.bus.eventos]
    assert tipos.count("adjunto") == 1 and tipos.count("error") == 2  # no existe, y una carpeta
    pedido = asyncio.run(a.preparar("resúmelo", "local"))  # el local recibe 8 mil caracteres
    assert pedido.startswith("[Archivo adjunto: largo.txt]") and pedido.endswith("resúmelo")
    assert "FIN" not in pedido and "leer_adjunto(nombre='largo.txt', desde=8000)" in pedido
    assert asyncio.run(a.preparar("¿y qué más?", "local")) == "¿y qué más?"  # ya no se repite
    resto = a.leer_adjunto("largo", desde=8000)
    assert resto.endswith("FIN\n[fin del archivo]") and "caracteres 8000-10003 de 10003" in resto
    assert "No hay ningún archivo «otro»" in a.leer_adjunto("otro")
    corto = tmp_path / "corto.txt"
    corto.write_text("hola", encoding="utf-8")
    asyncio.run(a.adjuntar([corto]))
    assert "leer_adjunto" not in asyncio.run(a.preparar("?", "gemini")) and TOPE_DEFECTO > 8000


def test_la_imagen_la_describe_el_modelo_de_vision_pensando_en_la_pregunta(tmp_path):
    ruta = tmp_path / "foto.png"
    Image.new("RGB", (20, 10), "red").save(ruta)
    vistas = []

    def ver(imagen, instruccion):
        vistas.append((imagen.size, instruccion))
        return "Un rectángulo rojo."

    a = Adjuntos(_Bus(), ver=ver, capturas=tmp_path)
    asyncio.run(a.adjuntar([ruta]))
    assert a.bus.eventos == [("adjunto", {"nombre": "foto.png", "detalle": "imagen"})]
    pedido = asyncio.run(a.preparar("¿de qué color es?", "gemini"))
    assert "[Imagen adjunta: foto.png" in pedido and "Un rectángulo rojo." in pedido
    assert vistas[0][0] == (20, 10) and "¿de qué color es?" in vistas[0][1]
    assert asyncio.run(a.ver_imagen("¿es cuadrada?")) == "Un rectángulo rojo."

    def sin_red(imagen, instruccion):
        raise OSError("sin internet")

    a._ver = sin_red
    asyncio.run(a.adjuntar([ruta]))
    assert "(no pude verla: sin internet)" in asyncio.run(a.preparar("?", "gemini"))


def test_ultima_captura_solo_si_es_reciente(tmp_path):
    a = Adjuntos(_Bus(), capturas=tmp_path)
    assert a.ultima_captura() is None
    vieja, nueva = tmp_path / "captura-1.png", tmp_path / "captura-2.png"
    for r in (vieja, nueva):
        Image.new("RGB", (4, 4)).save(r)
    os.utime(vieja, (time.time() - 3600, time.time() - 3600))
    assert a.ultima_captura() == nueva
    os.utime(nueva, (time.time() - 3600, time.time() - 3600))
    assert a.ultima_captura() is None


class _Voz:
    def __init__(self):
        self.dicho = []


class _Lector(ConversacionMixin):
    def __init__(self, voz):
        self.bus, self.voz, self.dicho = _Bus(), voz, []

    async def _decir(self, texto, origen):
        self.dicho.append((texto, origen))


def test_el_lector_dice_lo_seleccionado_sin_cerebro_y_lo_deja_como_propuesta():
    n = _Lector(_Voz())
    asyncio.run(n.leer_en_voz("  Hola mundo  "))
    assert n.dicho == [("Hola mundo", "local")] and ("propuesta", {"texto": "Hola mundo"}) in n.bus.eventos
    vacio = _Lector(_Voz())
    asyncio.run(vacio.leer_en_voz(""))
    assert vacio.dicho == [] and vacio.bus.eventos[0][0] == "estado"
    mudo = _Lector(None)
    asyncio.run(mudo.leer_en_voz("algo"))
    assert mudo.dicho == [] and ("propuesta", {"texto": "algo"}) in mudo.bus.eventos


def test_la_captura_por_voz_sin_pregunta_responde_sin_cerebro(tmp_path, monkeypatch):
    n = _Lector(None)
    n.adjuntos = Adjuntos(n.bus, capturas=tmp_path)
    monkeypatch.setattr("PIL.ImageGrab.grab", lambda **k: Image.new("RGB", (8, 8)))
    respuesta = asyncio.run(n._captura("nueva", False))
    assert respuesta.startswith("Listo, guardé la captura") and len(list(tmp_path.glob("captura-*.png"))) == 1
    fases = [d["fase"] for t, d in n.bus.eventos if t == "captura"]
    assert fases == ["antes", "despues"]  # el HUD se esconde y vuelve
    assert n.adjuntos.pendientes and asyncio.run(n._captura("nueva", True)) is None
    otro = _Lector(None)
    otro.adjuntos = Adjuntos(otro.bus, capturas=Path(tmp_path / "vacia"))
    assert "No veo ninguna captura" in asyncio.run(otro._captura("ultima", True))
