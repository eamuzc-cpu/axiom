"""Sesión del 29/10 (17:05-17:59): lo que falló y lo que se pidió.
- Un trabajo retomado tras reiniciar AXIOM se rendía al primer fallo (no traía cómo relanzarse).
- «No hay VRAM» con ComfyUI ocupado en otro trabajo (la VRAM era de ComfyUI mismo).
- «Muéstramela en pantalla, grande» lanzaba otra imagen; «abre el panel» abría el Panel de control de Windows.
- Gemini inventó «Qwen 2.5» y que no era el uncensored; el guardián avisó de AXIOM mismo («python,exe»).
- Pedido: todo lo que sale de ComfyUI (imagen, video, audio) en el chat, para verlo en grande o darle play."""
import json
import os
import time
import wave
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from axiom import gpu_comfy, vigia  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]


def _plugin():
    import importlib.util

    spec = importlib.util.spec_from_file_location("prueba_comfyui_medios", RAIZ / "plugins" / "comfyui" / "__init__.py",
                                                  submodule_search_locations=[str(RAIZ / "plugins" / "comfyui")])
    comfy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(comfy)
    return comfy


@pytest.fixture(autouse=True)
def _limpio(monkeypatch):
    monkeypatch.setattr(vigia, "_EXTERNO", [])
    monkeypatch.setattr(vigia, "TRABAJOS_COMFY", {})
    monkeypatch.setattr(vigia, "GENERADOS", [])
    monkeypatch.setattr(vigia, "_MOSTRADOS", set())
    monkeypatch.setattr(vigia, "relanzar_comfy", None)


# ---------- ComfyUI: trabajos retomados, VRAM y el modelo ----------

def test_un_trabajo_retomado_tras_reiniciar_axiom_tambien_se_relanza(tmp_path, monkeypatch):
    grafo = {"1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": "qwen-image-2.1-UC-Q4_K_M.gguf"}}}
    ruta = tmp_path / "vigia.json"
    antes = vigia.Vigia(ruta, fuentes=lambda: [])
    antes._a_pedido.append(vigia.TrabajoComfy("p-1", "qwen_imagen", "Santiago", "http://comfy", grafo=grafo,
                                              liberar=None))
    antes._guardar()
    assert json.loads(ruta.read_text(encoding="utf-8"))["vigilancias"][0]["grafo"] == grafo
    retomado = vigia.Vigia(ruta, fuentes=lambda: [])._a_pedido[0]
    assert retomado.grafo == grafo and retomado.modelo == "qwen-image-2.1-UC-Q4_K_M.gguf"
    relanzados = []
    monkeypatch.setattr(vigia, "relanzar_comfy", lambda g, reiniciar: relanzados.append((g, reiniciar)) or "p-2")
    retomado._liberar = None
    retomado._pedir = lambda url, espera=3: (_ for _ in ()).throw(ConnectionRefusedError())  # ComfyUI cerrado
    retomado._abierto = lambda url: False
    assert retomado.revisar(retomado.desde + 1) == []
    aviso = retomado.revisar(retomado.desde + 1 + vigia.CAIDO_S)
    assert "Lo intento de nuevo solo" in aviso[0].texto  # antes: «se cayó… No lo intento más»
    retomado._hilo.join(5)
    assert relanzados == [(grafo, True)] and retomado.prompt_id == "p-2"


def test_con_comfyui_trabajando_no_se_rechaza_por_vram(monkeypatch):
    comfy = _plugin()
    medidas = []
    monkeypatch.setattr(gpu_comfy, "cola_vacia", lambda url: False)
    monkeypatch.setattr(comfy, "_vram_libre_mb", lambda: medidas.append(1) or 936)
    comfy._memoria_libre()  # antes: «solo hay 936 MB de VRAM libre…» con la VRAM ocupada por ComfyUI mismo
    assert medidas == []
    monkeypatch.setattr(gpu_comfy, "cola_vacia", lambda url: True)
    monkeypatch.setattr(comfy, "_pedir", lambda *a, **k: {})
    monkeypatch.setattr(comfy.time, "sleep", lambda s: None)
    with pytest.raises(RuntimeError, match="936 MB"):
        comfy._memoria_libre()  # sin trabajo y con la VRAM llena: eso sí es otro programa


def test_qwen_es_el_uncensored_2_1_y_lo_dice_con_el_archivo():
    comfy = _plugin()
    flujos = RAIZ / "plugins" / "comfyui" / "flujos"
    assert comfy.modelo_del_flujo(flujos / "qwen_imagen.json") == "qwen-image-2.1-UC-Q4_K_M.gguf"
    assert comfy.modelo_del_flujo(flujos / "qwen_editar.json") == "qwen-image-2.1-UC-Q4_K_M.gguf"
    assert comfy.elegir_flujo("uncensored")[0] == "qwen_imagen" and comfy.elegir_flujo("sin censura")[0] == "qwen_imagen"
    assert "qwen_imagen · qwen-image-2.1-UC-Q4_K_M.gguf" in comfy.flujos_comfyui()


def test_lo_que_sale_trae_todos_los_archivos_y_el_modelo():
    entrada = {"status": {"status_str": "success"},
               "outputs": {"9": {"images": [{"filename": "a.png", "subfolder": "axiom", "type": "output"},
                                            {"filename": "b.png", "subfolder": "axiom", "type": "output"}]},
                           "12": {"audio": [{"filename": "musica.flac", "subfolder": "audio", "type": "output"}]}}}
    n = vigia.terminado_comfy("http://comfy", lambda url, espera=3: b"no es png", entrada, "qwen_imagen", 90,
                              modelo="qwen-image-2.1-UC-Q4_K_M.gguf")
    assert n.archivos == [str(vigia.COMFY_SALIDA / "axiom" / "a.png"), str(vigia.COMFY_SALIDA / "axiom" / "b.png"),
                          str(vigia.COMFY_SALIDA / "audio" / "musica.flac")]
    assert "2 imágenes · 1 audio · modelo qwen-image-2.1-UC-Q4_K_M.gguf" in n.texto


# ---------- todo lo de ComfyUI al chat ----------

def _archivo(carpeta: Path, nombre: str, hace_s: float) -> Path:
    ruta = carpeta / nombre
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(b"x")
    cuando = time.time() - hace_s
    os.utime(ruta, (cuando, cuando))
    return ruta


def test_lo_que_lanzas_tu_en_comfyui_llega_al_chat_y_no_a_telegram(tmp_path):
    salida = vigia.SalidaComfy(tmp_path)
    salida.desde = time.time() - 120
    _archivo(tmp_path, "viejo.png", 600)  # de antes de abrir AXIOM
    lista = _archivo(tmp_path / "videos", "ltx_00001_.mp4", 30)
    _archivo(tmp_path, "escribiendose.png", 2)  # todavía puede estar a medias: la próxima vuelta
    _archivo(tmp_path, "notas.txt", 30)
    hecho = _archivo(tmp_path, "pedido_a_axiom.png", 30)
    vigia._MOSTRADOS.add(vigia._clave_ruta(hecho))  # ya lo entregó su TrabajoComfy
    novedades = salida.revisar(time.time())
    assert len(novedades) == 1 and novedades[0].archivos == [str(lista)] and novedades[0].solo_chat
    assert salida.revisar(time.time()) == []  # no se repite
    avisados, eventos = [], []
    v = vigia.Vigia(tmp_path / "vigia.json", fuentes=lambda: [], avisar=lambda *a, **k: avisados.append(a),
                    bus=SimpleNamespace(emitir=lambda tipo, **d: eventos.append(d)))
    v._contar(novedades[0])
    assert avisados == [] and eventos[0]["archivos"] == [str(lista)] and vigia.GENERADOS == [str(lista)]


def test_lo_que_pediste_a_axiom_va_al_chat_y_a_telegram(tmp_path):
    avisados, eventos = [], []
    v = vigia.Vigia(tmp_path / "vigia.json", fuentes=lambda: [], avisar=lambda *a, **k: avisados.append(a),
                    bus=SimpleNamespace(emitir=lambda tipo, **d: eventos.append(d)))
    v._contar(vigia.Novedad("🎨 qwen_imagen terminó", categoria="aviso_imagen", archivos=[str(tmp_path / "q.png")]))
    assert len(avisados) == 1 and eventos[0]["archivos"] == [str(tmp_path / "q.png")]
    assert vigia._clave_ruta(tmp_path / "q.png") in vigia._MOSTRADOS  # SalidaComfy no lo repite


def test_ultimos_generados_primero_los_de_la_sesion_y_si_no_la_carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(vigia, "COMFY_SALIDA", tmp_path)
    viejo = _archivo(tmp_path, "viejo.png", 900)
    audio = _archivo(tmp_path, "tema.flac", 800)
    nueva = _archivo(tmp_path / "axiom", "qwen_imagen_00002_.png", 60)
    vigia.GENERADOS.append(str(nueva))
    assert vigia.ultimos_generados() == [str(nueva)]
    assert vigia.ultimos_generados(2, "imagen") == [str(viejo), str(nueva)]  # en el orden en que salieron
    assert vigia.ultimos_generados(1, "audio") == [str(audio)]


def test_mostrar_en_pantalla_muestra_lo_que_ya_salio_sin_generar_otra(tmp_path, monkeypatch):
    from axiom.ventanas import Ventanas

    eventos = []
    ventanas = Ventanas(SimpleNamespace(emitir=lambda tipo, **d: eventos.append((tipo, d))))
    monkeypatch.setattr(vigia, "COMFY_SALIDA", tmp_path / "vacia")
    with pytest.raises(ValueError, match="No encontré"):
        ventanas.mostrar_en_pantalla()
    imagen = _archivo(tmp_path, "qwen_imagen_00002_.png", 60)
    vigia.GENERADOS.append(str(imagen))
    assert ventanas.mostrar_en_pantalla() == "Te lo muestro en pantalla: qwen_imagen_00002_.png."
    assert eventos == [("mostrar", {"archivos": [str(imagen)], "grande": True})]
    with pytest.raises(ValueError, match="Solo muestro"):
        ventanas.mostrar_en_pantalla(str(_archivo(tmp_path, "notas.txt", 1)))
    with pytest.raises(ValueError, match="No encontré"):
        ventanas.mostrar_en_pantalla(str(tmp_path / "no_existe.png"))


@pytest.mark.parametrize("frase, args", [
    ("muéstrame la última imagen en grande", {"cuantas": 1, "tipo": "imagen"}),
    ("Oye AXIOM, muéstrame las últimas 3 imágenes que generaste", {"cuantas": 3, "tipo": "imagen"}),
    ("muéstramela en pantalla", {"cuantas": 1, "tipo": ""}),
    ("abre el video", {"cuantas": 1, "tipo": "video"}),
    ("quiero ver las fotos de comfyui", {"cuantas": 4, "tipo": "imagen"}),
])
def test_ordenes_rapidas_para_ver_lo_generado(frase, args):
    from axiom.rapido import Llamada, orden_rapida

    assert orden_rapida(frase, ahora=datetime(2026, 10, 29, 17, 19)) == Llamada("mostrar_en_pantalla", args)


def test_abre_el_panel_es_el_de_axiom_y_el_de_control_el_de_windows():
    from axiom.rapido import Especial, Llamada, orden_rapida

    assert orden_rapida("abre el panel") == Llamada("abrir_panel")
    assert orden_rapida("Axi, abre el panel central por favor") == Llamada("abrir_panel")
    assert orden_rapida("abre el panel de control") == Especial("abrir", "panel de control")


@pytest.mark.parametrize("oido, corregido", [
    ("Hola Acción, oye, genérate una imagen con un sensor de la torre",
     "Hola AXIOM, oye, genérate una imagen con uncensored de la torre"),
    ("Oye, Action, ya generaste la imagen del Sky Costanera con Gwen",
     "Oye, AXIOM, ya generaste la imagen del Sky Costanera con Qwen"),
    ("Puedes tirar una imagen para Gwen Image, un censoret", "Puedes tirar una imagen para Qwen Image, uncensored"),
    ("le gusta la serie con Gwen Stacy", "le gusta la serie con Gwen Stacy"),  # sin imágenes: el nombre de siempre
    ("compré un sensor de temperatura", "compré un sensor de temperatura"),
    ("la acción de hoy subió", "la acción de hoy subió"),
])
def test_la_voz_corrige_axiom_qwen_y_uncensored(oido, corregido):
    from axiom.personalidad import normalizar_nombre

    assert normalizar_nombre(oido) == corregido


def test_el_guardian_no_avisa_de_axiom_mismo_y_escribe_bien_el_nombre():
    from axiom.guardian import Guardian

    ventana = [{"top": [("python.exe", 13676, 1000 + 50 * i), ("chrome.exe", 77, 900 + 60 * i)]} for i in range(31)]
    alertas = Guardian._fugas(ventana, 1.0, propio=13676)
    assert [a.clave for a in alertas] == ["fuga77"]
    assert alertas[0].texto.startswith("📈 chrome.exe creció 1,8 GB de RAM")  # antes: «python,exe creció 1.4 GB»


# ---------- el chat y el visor ----------

def _png(ruta: Path, ancho=64, alto=48) -> Path:
    from PyQt6.QtGui import QColor, QImage

    imagen = QImage(ancho, alto, QImage.Format.Format_RGB32)
    imagen.fill(QColor("#336699"))
    imagen.save(str(ruta))
    return ruta


def _wav(ruta: Path) -> Path:
    with wave.open(str(ruta), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"\x00\x00" * 800)
    return ruta


def test_el_chat_muestra_imagenes_para_agrandar_y_audios_con_play(tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from axiom.hud.medios import Pantalla, Reproductor
    from axiom.hud.panel import Panel

    qt = QApplication.instance() or QApplication([])  # guardada: si no, Python la suelta y Qt se cae
    panel = Panel("gemini", {"local": True, "gemini": True, "claude": True})
    panel.show()
    a, b = _png(tmp_path / "a.png"), _png(tmp_path / "b.png", 40, 80)
    audio = _wav(tmp_path / "tema.wav")
    assert panel.agregar_medios([str(tmp_path / "borrado.png")]) is None  # nada que mostrar: no queda una tarjeta vacía
    tarjeta = panel.agregar_medios([str(a), str(b), str(audio)], "🎨 qwen_imagen terminó")
    vistas = tarjeta.findChildren(Pantalla)
    assert len(vistas) == 2 and [r.ruta for r in tarjeta.reproductores] == [str(audio)]
    pedidos = []
    panel.ver_en_grande.connect(lambda rutas, i: pedidos.append((rutas, i)))
    QTest.mouseClick(vistas[1], Qt.MouseButton.LeftButton, pos=vistas[1].rect().center())
    assert pedidos == [([str(a), str(b)], 1)]
    assert isinstance(tarjeta.reproductores[0], Reproductor) and tarjeta.reproductores[0].player is None  # hasta el play
    assert qt is not None


def test_el_visor_pasa_entre_archivos_y_se_cierra_con_esc(tmp_path):
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication

    from axiom.hud.medios import Pantalla, Reproductor, Visor

    qt = QApplication.instance() or QApplication([])
    rutas = [str(_png(tmp_path / "a.png")), str(_png(tmp_path / "b.png")), str(_wav(tmp_path / "c.wav"))]
    visor = Visor()
    visor.abrir(rutas + [str(tmp_path / "notas.txt")], 1, qt.primaryScreen())
    assert visor.isVisible() and visor.rutas == rutas and visor.nombre.text() == "b.png"
    assert isinstance(visor.contenido, Pantalla) and visor.contador.text() == "2 de 3"
    QTest.keyClick(visor, Qt.Key.Key_Right)
    assert visor.nombre.text() == "c.wav" and isinstance(visor.contenido, Reproductor)
    QTest.keyClick(visor, Qt.Key.Key_Right)
    assert visor.nombre.text() == "a.png"  # da la vuelta
    QTest.keyClick(visor, Qt.Key.Key_Escape)
    assert not visor.isVisible() and visor.contenido is None
