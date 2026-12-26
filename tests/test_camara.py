"""La cámara: cortar el video en JPEG, encender/apagar por uso, la foto para el modelo de visión y la ventana en vivo.
Sin encender la cámara real: ffmpeg genera una imagen de prueba (testsrc)."""
import asyncio
import time

import pytest

from axiom.camara import CUADROS_PARA_EXPONER, Camara, cortar_jpeg
from axiom.ventanas import pedido_de_ventana


class CamaraDePrueba(Camara):
    def _entrada(self):
        return ["-f", "lavfi", "-i", "testsrc=size=640x480:rate=24"]


class _Bus:
    def __init__(self):
        self.eventos = []

    def emitir(self, tipo, **datos):
        self.eventos.append((tipo, datos))


def test_cortar_jpeg_saca_cuadros_completos_y_guarda_el_resto():
    bufer = bytearray(b"basura\xff\xd8uno\xff\xd9\xff\xd8dos\xff\xd9\xff\xd8tr")
    assert cortar_jpeg(bufer) == [b"\xff\xd8uno\xff\xd9", b"\xff\xd8dos\xff\xd9"]
    assert bytes(bufer) == b"\xff\xd8tr"
    bufer += b"es\xff\xd9"
    assert cortar_jpeg(bufer) == [b"\xff\xd8tres\xff\xd9"] and bufer == bytearray()


def test_se_enciende_al_usarla_y_se_apaga_cuando_nadie_la_usa():
    c = CamaraDePrueba()
    vistos = []
    c.oyentes.append(vistos.append)
    c.tomar()
    c.tomar()  # la ventana y la herramienta a la vez: un solo ffmpeg
    foto = c.foto()
    assert foto.startswith(b"\xff\xd8") and c.cuadros >= CUADROS_PARA_EXPONER and vistos
    c.soltar()
    assert c.encendida and c._proceso is not None  # todavía la usa la otra
    proceso = c._proceso
    c.soltar()
    assert not c.encendida and c._proceso is None
    proceso.wait(5)
    assert proceso.poll() is not None  # ffmpeg terminó: la luz de la cámara se apaga


def test_la_herramienta_muestra_la_ventana_y_dice_lo_que_ve(monkeypatch, carpetas_de_prueba):
    monkeypatch.setattr("axiom.vision.preguntar", lambda imagen, instruccion: f"Veo una imagen de {imagen.width} px.")
    c = CamaraDePrueba(_Bus())
    respuesta = asyncio.run(c.camara_web("¿qué ves?"))
    assert respuesta == "Veo una imagen de 960 px."
    notas = [d.get("nota") for t, d in c._bus.eventos if t == "ventana" and d["nombre"] == "camara"]
    assert notas == ["Mirando…", respuesta]
    assert len(list((carpetas_de_prueba / "Cámara").glob("camara-*.jpg"))) == 1 and not c.encendida


def test_sin_camara_lo_dice():
    class SinCamara(Camara):
        def _entrada(self):
            raise RuntimeError("no encontré ninguna cámara conectada")

    c = SinCamara()
    respuesta = asyncio.run(c.camara_web())
    assert respuesta == "No pude usar la cámara: no encontré ninguna cámara conectada" and not c.encendida


def test_las_camaras_ip_salen_de_la_config_y_las_mira_quien_se_eligio(monkeypatch, carpetas_de_prueba):
    ip = {"patio": "rtsp://u:c@192.168.1.50:554/stream1", "Entrada": "http://192.168.1.51/video.mjpg"}
    c = Camara(ip=lambda: ip)
    c._nombre = "patio"
    assert c._entrada() == ["-rtsp_transport", "tcp", "-i", ip["patio"]]  # RTSP por TCP
    c._nombre = "entrada"
    assert c._entrada() == ["-i", ip["Entrada"]]

    class IpDePrueba(CamaraDePrueba):
        def _entrada(self):
            assert self._nombre == "patio"
            return super()._entrada()
    mirados = []
    c = IpDePrueba(_Bus(), mirar=lambda imagen, instruccion: mirados.append(instruccion) or "Hay un auto.", ip=lambda: ip)
    assert asyncio.run(c.camara_web("¿hay alguien?", "patio")) == "Hay un auto." and "cámara patio" in mirados[0]


def test_con_otra_camara_en_la_ventana_no_mira_la_equivocada():
    c = CamaraDePrueba(_Bus())
    c.tomar("")  # la ventana muestra la cámara web
    try:
        assert asyncio.run(c.camara_web("¿qué hay?", "patio")).startswith("La ventana «Cámara» está mostrando otra")
    finally:
        c.soltar()


def test_minicpm_sin_archivos_o_con_gemini_elegido_mira_gemini(monkeypatch, tmp_path):
    from axiom import gpu_comfy, vision

    monkeypatch.setattr(vision, "preguntar", lambda imagen, instruccion, **_k: "Veo una mesa.")
    monkeypatch.setattr(gpu_comfy, "abierto", lambda *a, **k: False)
    cfg = {"camaras": {"vision": "minicpm", "minicpm": {"modelo": str(tmp_path / "no.gguf"), "mmproj": "x",
                                                         "servidor": "y"}}}
    m = vision.MiniCPM(lambda: cfg)
    assert m.mirar(None, "¿qué ves?") == "(Lo miró Gemini: no encontré servidor de MiniCPM (y).) Veo una mesa."
    assert m._proceso is None  # no arrancó nada
    cfg["camaras"]["vision"] = "gemini"
    assert m.mirar(None, "¿qué ves?") == "Veo una mesa."
    monkeypatch.setattr(gpu_comfy, "abierto", lambda *a, **k: True)
    cfg["camaras"]["vision"] = "minicpm"
    assert m.mirar(None, "x").startswith("(Lo miró Gemini: ComfyUI está usando la GPU.)")


@pytest.mark.parametrize("texto, esperado", [("muéstrame la cámara", ("camara", "mostrar", "")),
                                             ("Axi, pon la webcam", ("camara", "mostrar", "")),
                                             ("cierra la cámara", ("camara", "cerrar", "")),
                                             ("¿qué ves en la cámara?", None)])
def test_pedir_la_ventana_de_la_camara(texto, esperado):
    assert pedido_de_ventana(texto) == esperado


def test_la_ventana_muestra_el_video_y_se_apaga_al_cerrarla():
    from PyQt6.QtWidgets import QApplication

    from axiom.hud.camara import VentanaCamara

    qt = QApplication.instance() or QApplication([])
    c = CamaraDePrueba()
    ventana = VentanaCamara(c)
    ventana.mostrar("Veo un patrón de colores.")
    fin = time.monotonic() + 5
    while (ventana.imagen.pixmap() is None or ventana.imagen.pixmap().isNull()) and time.monotonic() < fin:
        qt.processEvents()
        time.sleep(0.02)
    assert not ventana.imagen.pixmap().isNull() and c.encendida
    assert ventana.lbl_nota.text() == "Veo un patrón de colores."
    ventana.hide()
    assert not c.encendida
