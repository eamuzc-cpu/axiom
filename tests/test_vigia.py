"""Modo centinela: cada fuente (descargas, Explorador, Steam, ComfyUI, carpeta, programa) con datos falsos, el panel en
Telegram (editar si sigue abajo, si no volver a mandarlo) y los avisos con captura y frase de AXIOM."""
import json

from axiom.avisos import Avisos
from axiom.vigia import ComfyUI, Carpeta, Descargas, Explorador, Fuente, Novedad, Programa, Steam, Vigia, leer_acf


# ---------- descargas ----------

def test_una_descarga_crece_termina_y_otra_se_corta(tmp_path):
    d = Descargas([tmp_path])
    (tmp_path / "viejo.pdf").write_bytes(b"ya estaba")
    parcial = tmp_path / "juego.zip.crdownload"
    parcial.write_bytes(b"x" * 1000)
    assert d.revisar(0) == []  # la foto de partida
    parcial.write_bytes(b"x" * 1_000_000)
    assert d.revisar(10) == [] and d.lineas() == ["⬇️ juego.zip · 976,6 KB · 97,6 KB/s"]
    parcial.rename(tmp_path / "juego.zip")
    assert d.revisar(20) == []  # recién llegó: espera a que su tamaño no cambie
    assert [n.texto for n in d.revisar(30)] == ["✅ Descarga terminada: juego.zip (976,6 KB)"]
    otra = tmp_path / "video.mp4.part"
    otra.write_bytes(b"x")
    d.revisar(40)
    otra.unlink()
    assert [n.texto for n in d.revisar(50)] == ["⚠️ La descarga de video.mp4 se cortó o se canceló."]
    assert d.revisar(60) == [] and d.lineas() == []


# ---------- Explorador ----------

def test_las_copias_del_explorador(tmp_path):
    ventanas = {1: "58% completado"}
    e = Explorador(lambda: dict(ventanas))
    e.revisar(0)
    assert e.lineas() == ["📁 Explorador: 58% completado"]
    ventanas[1] = "100% completado"
    e.revisar(1)
    ventanas.clear()
    assert [n.texto for n in e.revisar(2)] == ["✅ El Explorador terminó de copiar/mover."]
    ventanas[2] = "40% completado"
    e.revisar(3)
    ventanas.clear()
    assert "al 40 %" in e.revisar(4)[0].texto


# ---------- Steam ----------

def _acf(nombre, flags, bajado, total):
    return (f'"AppState"\n{{\n\t"appid"\t\t"1"\n\t"name"\t\t"{nombre}"\n\t"StateFlags"\t\t"{flags}"\n'
            f'\t"BytesToDownload"\t\t"{total}"\n\t"BytesDownloaded"\t\t"{bajado}"\n\t"InstalledDepots"\n\t{{\n'
            f'\t\t"2"\n\t\t{{\n\t\t\t"name"\t\t"otro"\n\t\t}}\n\t}}\n}}\n')


def test_steam_dice_el_porcentaje_y_avisa_al_terminar(tmp_path):
    assert leer_acf(_acf("Hollow Knight", 4, 0, 0))["name"] == "Hollow Knight"  # no el «name» de un depot
    manifiesto = tmp_path / "appmanifest_367520.acf"
    manifiesto.write_text(_acf("Hollow Knight", 1026, 2 * 2**30, 8 * 2**30), encoding="utf-8")
    s = Steam(lambda: [tmp_path])
    s.revisar(0)
    assert s.lineas() == ["🎮 Steam · Hollow Knight: 25 % (2,0 GB de 8,0 GB)"]
    manifiesto.write_text(_acf("Hollow Knight", 4, 8 * 2**30, 8 * 2**30), encoding="utf-8")
    assert [n.texto for n in s.revisar(10)] == ["🎮 Steam terminó: Hollow Knight ya está listo para jugar."]
    assert s.lineas() == []


# ---------- ComfyUI ----------

def test_comfyui_avisa_lo_que_termino_con_su_imagen_y_los_errores():
    estado = {"cola": {"queue_running": [[1, "p1", {}]], "queue_pending": [[2, "p2", {}]]}}
    historia = {"p1": {"status": {"status_str": "success"},
                       "outputs": {"9": {"images": [{"filename": "a.png", "subfolder": "", "type": "output"}]}}},
                "p2": {"status": {"status_str": "error", "messages": [["execution_error", {
                    "node_type": "KSampler", "exception_message": "CUDA out of memory"}]]}}}

    def pedir(url, espera=3):
        if url.endswith("/queue"):
            return json.dumps(estado["cola"]).encode()
        if "/history/" in url:
            pid = url.rsplit("/", 1)[1]
            return json.dumps({pid: historia[pid]}).encode()
        assert "filename=a.png" in url
        return b"PNG"

    c = ComfyUI("http://comfy", pedir)
    c.revisar(0)
    assert c.lineas()[0].startswith("🎨 ComfyUI: generando") and "1 en cola" in c.lineas()[0]
    estado["cola"] = {"queue_running": [[2, "p2", {}]], "queue_pending": []}
    terminado = c.revisar(30)
    assert terminado[0].texto.startswith("🎨 ComfyUI terminó (30 s) · 1 imagen.\n📁 ") and terminado[0].imagen == b"PNG"
    assert terminado[0].texto.endswith("output\\a.png")  # dónde quedó en el PC
    estado["cola"] = {"queue_running": [], "queue_pending": []}
    error = c.revisar(40)[0].texto
    assert error.startswith("❌ ComfyUI falló") and "CUDA out of memory" in error and c.lineas() == []


def test_comfyui_apagado_no_molesta():
    def caido(url, espera=3):
        raise OSError("sin servidor")
    c = ComfyUI("http://comfy", caido)
    assert c.revisar(0) == [] and c.lineas() == []


# ---------- a pedido ----------

def test_una_carpeta_que_crece_y_se_queda_quieta():
    medidas = iter([(0, 0), (500, 2), (2000, 5), (2000, 5), (2000, 5)])
    c = Carpeta(".", quieta_s=60, medir=lambda _r: next(medidas))
    assert c.revisar(0) == [] and c.revisar(15) == [] and c.revisar(30) == [] and c.revisar(60) == []
    assert c.revisar(95)[0].texto.startswith("✅ . dejó de cambiar: 2,0 KB en 5 archivos") and c.terminada


def test_un_programa_que_se_cierra():
    abiertos = [["setup.exe"]]
    p = Programa("setup", buscar=lambda: abiertos[-1])
    assert p.revisar(0) == [] and not p.terminada
    abiertos.append([])
    assert p.revisar(5)[0].texto.startswith("✅ Se cerró setup") and p.terminada


# ---------- el panel en Telegram ----------

class _Puerta:
    activo = True

    def __init__(self):
        self.mensajes, self.editados, self.borrados, self.ultimo_id = [], [], [], 0

    def avisar(self, texto, botones=None, silencioso=False):
        self.ultimo_id += 1
        self.mensajes.append((self.ultimo_id, texto, silencioso))
        return self.ultimo_id

    def editar(self, mid, texto, botones=None):
        self.editados.append((mid, texto))
        return True

    def borrar(self, mid):
        self.borrados.append(mid)


class _Fuente(Fuente):
    nombre = "falsa"
    cada = 0

    def __init__(self):
        self.pendientes, self.texto = [], "⬇️ algo · 1 MB"

    def revisar(self, ahora):
        salida, self.pendientes = self.pendientes, []
        return salida

    def lineas(self):
        return [self.texto]


def _vigia(tmp_path, fuente, puerta, avisos):
    return Vigia(tmp_path / "vigia.json", lambda: {"panel_s": 30}, None, None,
                 lambda texto, botones=None, frase="", ventana=None, extra=None: avisos.append((texto, frase, extra)),
                 lambda: puerta, lambda categoria, **d: f"[{categoria}]", fuentes=lambda: [fuente])


def test_el_panel_se_edita_abajo_y_vuelve_a_salir_si_llegan_otros_mensajes(tmp_path):
    fuente, puerta, avisos = _Fuente(), _Puerta(), []
    v = _vigia(tmp_path, fuente, puerta, avisos)
    assert v.activar(True).startswith("Modo centinela activo")
    assert len(puerta.mensajes) == 1 and "⬇️ algo · 1 MB" in puerta.mensajes[0][1]
    fuente.texto = "⬇️ algo · 2 MB"
    v.tick(v._panel_hora + 31)
    assert puerta.editados and "2 MB" in puerta.editados[-1][1]  # sigue siendo el último: se edita, no suena
    fuente.pendientes = [Novedad("✅ Descarga terminada: algo", b"IMG")]
    puerta.ultimo_id += 1  # la novedad (u otro mensaje) quedó debajo del panel
    v.tick(v._panel_hora + 1)
    assert avisos == [("✅ Descarga terminada: algo", "[aviso_centinela]", b"IMG")]
    assert puerta.borrados == [1] and puerta.mensajes[-1][2] is True  # el panel viejo se borra y sale de nuevo abajo
    assert json.loads((tmp_path / "vigia.json").read_text(encoding="utf-8"))["activo"] is True
    editados = len(puerta.editados)
    v.refrescar(forzar=True)  # botón «Actualizar» sin nada nuevo: igual se edita (con la hora al segundo)
    assert len(puerta.editados) == editados + 1 and "🔄 Revisado a las" in puerta.editados[-1][1]
    assert v.activar(False).startswith("Modo centinela apagado") and "apagado" in puerta.editados[-1][1]
    fuente.pendientes = [Novedad("no debería salir")]
    assert v.tick() == []  # apagado: sus fuentes no corren


def test_lo_vigilado_a_pedido_avisa_aunque_el_modo_este_apagado_y_sobrevive_al_reinicio(tmp_path):
    puerta, avisos = _Puerta(), []
    v = _vigia(tmp_path, _Fuente(), puerta, avisos)
    assert v.vigilar(str(tmp_path)).startswith("Vigilo") and "Ya estaba" in v.vigilar(str(tmp_path))
    assert "No encontré" in v.vigilar("programa-que-no-existe-xyz")
    otra = _vigia(tmp_path, _Fuente(), puerta, avisos)  # AXIOM reinició
    assert [f.nombre for f in otra._a_pedido] == [tmp_path.name]


# ---------- captura + frase ----------

class _Tg:
    activo = True

    def __init__(self):
        self.enviados = []

    def avisar(self, texto, botones=None, silencioso=False):
        self.enviados.append(("texto", texto, botones))
        return len(self.enviados)

    def foto(self, datos, pie="", botones=None):
        self.enviados.append(("foto", pie, botones))
        return len(self.enviados)


def test_cada_aviso_lleva_captura_y_frase_sin_pasarse_del_pie_ni_del_ritmo():
    tg, reloj = _Tg(), [0.0]
    avisos = Avisos(lambda: tg, lambda: {"captura_cada_s": 15}, capturar=lambda v: b"JPG", reloj=lambda: reloj[0])
    assert avisos.mandar("✅ Claude terminó", [[("👀", "cc:ver:x")]], frase="¡Listo!") == [1]
    assert tg.enviados[0] == ("foto", "¡Listo!\n\n✅ Claude terminó", [[("👀", "cc:ver:x")]])
    reloj[0] = 5
    largo = "r" * 3000
    assert avisos.mandar(largo, frase="Terminó") == [2]  # a los 5 s no hay otra captura: solo texto
    assert tg.enviados[1][0] == "texto"
    reloj[0] = 30
    assert avisos.mandar(largo, [[("b", "d")]], frase="Terminó") == [3, 4]  # no cabe bajo la foto: foto + detalle
    assert tg.enviados[2] == ("foto", "Terminó", None) and tg.enviados[3] == ("texto", largo, [[("b", "d")]])
    sin_capturas = Avisos(lambda: tg, lambda: {"capturas": False}, capturar=lambda v: b"JPG")
    sin_capturas.mandar("hola")
    assert tg.enviados[-1][0] == "texto"
    assert Avisos(lambda: None).mandar("hola") == []  # sin Telegram no pasa nada


def test_con_el_pc_bloqueado_el_aviso_llega_igual_sin_foto():
    tg = _Tg()
    Avisos(lambda: tg, lambda: {}, capturar=lambda v: None).mandar("texto", frase="frase")
    assert tg.enviados == [("texto", "frase\n\ntexto", None)]


# ---------- frases ----------

import pytest  # noqa: E402

from axiom.rapido import orden_rapida  # noqa: E402


@pytest.mark.parametrize("frase, herramienta, args", [
    ("Axi, me voy", "modo_centinela", {"activar": True}), ("activa el modo centinela", "modo_centinela", {"activar": True}),
    ("quédate vigilando", "modo_centinela", {"activar": True}), ("ya volví", "modo_centinela", {"activar": False}),
    ("apaga el modo centinela", "modo_centinela", {"activar": False}), ("cómo va todo", "estado_centinela", {}),
    ("activa el modo trabajo", "modo", {"nombre": "trabajo"}),  # los otros modos siguen igual
])
def test_frases_del_modo_centinela(frase, herramienta, args):
    accion = orden_rapida(frase)
    assert (accion.herramienta, accion.args) == (herramienta, args)
    assert orden_rapida("me voy a dormir") is None


def test_una_descarga_botada_no_aparece_como_en_curso(tmp_path):
    import os
    import time

    viejo = tmp_path / "abandonado.zip.crdownload"
    viejo.write_bytes(b"x" * 100)
    os.utime(viejo, (time.time() - 3600, time.time() - 3600))  # nadie la toca hace una hora
    d = Descargas([tmp_path])
    d.revisar(0)
    d.revisar(10)
    assert d.lineas() == []


def test_chrome_renombra_sin_confirmar_y_no_es_una_descarga_cortada(tmp_path):
    d = Descargas([tmp_path])
    d.revisar(0)
    temporal = tmp_path / "Sin confirmar 482913.crdownload"
    temporal.write_bytes(b"x" * 10)
    d.revisar(5)
    temporal.rename(tmp_path / "juego.zip.crdownload")  # Chrome ya sabe el nombre
    assert d.revisar(10) == [] and d.lineas()[0].startswith("⬇️ juego.zip")
    (tmp_path / "juego.zip.crdownload").rename(tmp_path / "juego.zip")
    assert d.revisar(15) == [] and [n.texto for n in d.revisar(20)] == ["✅ Descarga terminada: juego.zip (10 B)"]


def test_el_tamano_de_una_descarga_abierta_se_lee_del_archivo(tmp_path, monkeypatch):
    """El listado de la carpeta trae el tamaño viejo de un archivo abierto que crece (se vio «16 KB · detenida» con
    Chrome bajando a 10 MB/s): para los parciales se le pregunta al archivo."""
    import os

    parcial = tmp_path / "juego.zip.crdownload"
    parcial.write_bytes(b"x" * 100)
    preguntados = []
    real = os.stat
    monkeypatch.setattr("axiom.vigia.os.stat", lambda p, *a, **k: preguntados.append(str(p)) or real(p, *a, **k))
    Descargas([tmp_path]).revisar(0)
    assert preguntados == [str(parcial)]