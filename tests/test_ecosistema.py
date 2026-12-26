"""Herramientas nuevas del ecosistema: dispositivo de audio, OCR, reuniones, portapapeles, Telegram, UI Automation y la
voz que habla mientras la respuesta llega."""
import asyncio
import importlib.util
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest

from axiom import uia
from axiom.portapapeles import Portapapeles
from axiom.reuniones import TASA, mezclar, minutos
from axiom.voz.habla import Locucion

RAIZ = Path(__file__).resolve().parents[1]


def _plugin(nombre: str):
    spec = importlib.util.spec_from_file_location(f"prueba_{nombre}", RAIZ / "plugins" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def test_elegir_dispositivo_por_nombre_o_por_como_se_dice():
    audio = _plugin("audio")
    nombres = ["Auriculares (SLEVE PULSE ANC Stereo)", "Altavoces (Realtek High Definition Audio)", "NVIDIA Output (HDMI)"]
    assert audio.elegir_dispositivo(nombres, "los audífonos") == nombres[0]
    assert audio.elegir_dispositivo(nombres, "parlantes") == nombres[1]
    assert audio.elegir_dispositivo(nombres, "sleve") == nombres[0]
    assert audio.elegir_dispositivo(nombres, "la tele") == nombres[2]
    assert audio.elegir_dispositivo(nombres, "bocina bluetooth jbl") == nombres[1]  # por cómo se dice
    assert audio.elegir_dispositivo(nombres, "nada parecido") is None


def test_elegir_pestana_por_nombre():
    nombres = ["Gmail - Bandeja de entrada", "YouTube", "Análisis de datos - Google Docs"]
    assert uia.elegir(nombres, "youtube") == 1
    assert uia.elegir(nombres, "analisis") == 2  # sin tildes
    assert uia.elegir(nombres, "bandeja") == 0
    assert uia.elegir(nombres, "netflix") is None


def test_mezclar_pistas_de_la_reunion(tmp_path):
    def wav(nombre, segundos, valor):
        ruta = tmp_path / nombre
        with wave.open(str(ruta), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(TASA)
            w.writeframes((np.full(int(TASA * segundos), valor) * 32767).astype(np.int16).tobytes())
        return ruta

    mezcla = mezclar([wav("a.wav", 2, 0.2), wav("b.wav", 1, 0.2), tmp_path / "no_existe.wav"])
    assert len(mezcla) == 2 * TASA and abs(float(mezcla.max()) - 0.9) < 1e-3  # normalizada a 0,9
    assert abs(mezcla[0] / mezcla[-1] - 2) < 0.01  # donde suenan las dos, el doble
    assert len(mezclar([])) == 0 and minutos(125) == "02:05"


def test_historial_del_portapapeles_ordenado_sin_repetidos_y_con_claves_ocultas():
    p = Portapapeles()
    for texto in ("primero", "segundo", "primero", "", "clave AIzaSyA1234567890abcdefghijklmnopqrstuv"):
        p.agregar(texto)
    assert [t for _h, t in p.historial][:2] == ["segundo", "primero"]
    texto = p.historial_portapapeles(5)
    assert texto.startswith("1. [") and "AIza" not in texto and "[secreto oculto]" in texto
    assert p.ultimo().startswith("clave")
    for i in range(40):
        p.agregar(f"copia {i}")
    assert len(p.historial) == 25


def test_telegram_sin_configurar_explica_como(monkeypatch):
    telegram = _plugin("telegram_salida")
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    assert "Falta configurar Telegram" in asyncio.run(telegram.enviar_a_telegram("hola"))


def test_ocr_de_windows_lee_una_imagen_en_espanol():
    from PIL import Image, ImageDraw, ImageFont

    from axiom.ocr import leer_imagen

    imagen = Image.new("RGB", (900, 160), "white")
    ImageDraw.Draw(imagen).text((20, 40), "Factura número 1234 · Ñuñoa", fill="black",
                                font=ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 48))
    texto = leer_imagen(imagen)
    assert "1234" in texto and "Factura" in texto


class _VozFalsa:
    def __init__(self):
        self.hablando, self._callar = threading.Event(), threading.Event()
        self.nivel, self.sonado = 0.0, []
        self._sintesis = ThreadPoolExecutor(max_workers=1)

    def _sintetizar(self, frase):
        time.sleep(0.01)
        return frase, 24000

    def _reproducir(self, pcm, frecuencia):
        self.sonado.append(pcm)
        return not self._callar.is_set()

    def callar(self):
        self._callar.set()


def test_la_voz_en_vivo_dice_las_frases_en_orden_y_se_puede_cortar(monkeypatch):
    monkeypatch.setattr("axiom.voz.habla.COLA_ECO", 0)
    voz = _VozFalsa()
    locucion = Locucion(voz)
    locucion.agregar("Hola, soy Axi y te cuento algo.")
    locucion.agregar("Son las 3 de la tarde.")
    locucion.terminar()
    locucion.esperar()
    assert voz.sonado == ["Hola, soy Axi y te cuento algo.", "Son las tres de la tarde."] and not voz.hablando.is_set()
    otra = Locucion(voz)
    assert not otra.algo_dicho
    otra.agregar("Una frase bastante larga para que suene.")
    otra.cancelar()
    assert voz._callar.is_set()


@pytest.mark.parametrize("descripcion", ["el botón Guardar", "Guardar"])
def test_ui_automation_encuentra_un_boton_por_su_nombre(descripcion):
    from PyQt6.QtWidgets import QApplication, QPushButton, QVBoxLayout, QWidget

    qt = QApplication.instance() or QApplication([])
    if qt.platformName() == "offscreen":  # otra prueba ya abrió Qt sin ventanas reales: UI Automation no las ve
        pytest.skip("Qt en modo offscreen")
    ventana = QWidget()
    caja = QVBoxLayout(ventana)
    for nombre in ("Cancelar", "Guardar"):
        caja.addWidget(QPushButton(nombre))
    ventana.setWindowTitle("prueba uia")
    ventana.show()
    qt.processEvents()
    try:
        hallado = uia.buscar_elemento(int(ventana.winId()), descripcion)
        assert hallado is not None and hallado[2] == "Guardar"
        boton = ventana.findChildren(QPushButton)[1]
        centro = boton.mapToGlobal(boton.rect().center())
        escala = ventana.screen().devicePixelRatio()
        assert abs(hallado[0] - centro.x() * escala) < 6 and abs(hallado[1] - centro.y() * escala) < 6
    finally:
        ventana.close()
