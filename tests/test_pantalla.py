import ctypes
import importlib.util
import os
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("prueba_pantalla", RAIZ / "plugins" / "pantalla.py")
pantalla = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pantalla)


def test_codigos_de_teclas():
    assert pantalla.codigos_teclas("ctrl+s") == [0x11, ord("S")]
    assert pantalla.codigos_teclas("Alt + Tab") == [0x12, 0x09]
    assert pantalla.codigos_teclas("f5") == [0x74]
    assert pantalla.codigos_teclas("mayus+intro") == [0x10, 0x0D]
    with pytest.raises(ValueError):
        pantalla.codigos_teclas("ctrl+hiperespacio")


def test_estructura_input_coincide_con_windows():
    # 40 bytes en 64 bits: si no coincide, SendInput rechaza todo en silencio.
    assert ctypes.sizeof(pantalla._INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)
    # F24 no hace nada en ninguna app: prueba real e inofensiva de que Windows acepta la estructura.
    pantalla._enviar(pantalla._tecla(0x87), pantalla._tecla(0x87, arriba=True))


def _imagen_con_botones():
    from PIL import Image, ImageDraw, ImageFont

    img = Image.new("RGB", (1600, 900), "#f3f3f3")
    d = ImageDraw.Draw(img)
    fuente = ImageFont.truetype("C:/Windows/Fonts/segoeui.ttf", 28)
    d.rectangle((0, 0, 1600, 60), fill="#2b579a")
    d.text((20, 12), "Documento sin título - Editor", fill="white", font=fuente)
    botones = {"Cancelar": (900, 760, 1100, 830), "Guardar": (1150, 760, 1350, 830), "Ayuda": (100, 760, 300, 830)}
    for texto, caja in botones.items():
        d.rounded_rectangle(caja, 10, fill="#0f6cbd" if texto == "Guardar" else "#e0e0e0")
        d.text((caja[0] + 50, caja[1] + 18), texto, fill="white" if texto == "Guardar" else "black", font=fuente)
    return img, botones


@pytest.mark.skipif(not os.environ.get("AXIOM_PRUEBAS_EN_VIVO"), reason="usa la API de visión (AXIOM_PRUEBAS_EN_VIVO=1)")
def test_ubicar_boton_en_captura_sintetica():
    from dotenv import load_dotenv

    load_dotenv(RAIZ / ".env")
    img, botones = _imagen_con_botones()
    x, y = pantalla.ubicar(img, "el botón Guardar")
    x0, y0, x1, y1 = botones["Guardar"]
    assert x0 - 20 <= x <= x1 + 20 and y0 - 20 <= y <= y1 + 20, (x, y)
    assert pantalla.ubicar(img, "un ícono de una jirafa") is None
