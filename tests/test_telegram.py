"""Archivos del celular al PC por Telegram: dónde quedan, nombres seguros, pedidos en la leyenda, álbumes, notas de voz
y lo que nunca se hace (bajar más de 20 MB, abrir ejecutables, aceptar otro chat)."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import puerta_telegram as pt
from axiom.puerta_telegram import PuertaTelegram, leer_leyenda, marcar_de_internet, nombre_seguro, que_llego, ruta_libre

MI_CHAT = "555"


@pytest.mark.parametrize("nombre, esperado", [
    ("informe.pdf", "informe.pdf"), ("../../Windows/evil.exe", "evil.exe"), ("C:\\x\\y.txt", "y.txt"),
    ('a<b>:c?.pdf', "a_b__c_.pdf"), ("CON.txt", "_CON.txt"), ("nul", "_nul"), ("  .  ", "archivo"), ("", "archivo"),
])
def test_nombres_seguros(nombre, esperado):
    assert nombre_seguro(nombre) == esperado
    assert len(nombre_seguro("x" * 300 + ".pdf")) <= 150 and nombre_seguro("x" * 300 + ".pdf").endswith(".pdf")


def test_nunca_pisa_un_archivo_que_ya_estaba(tmp_path):
    (tmp_path / "foto.jpg").write_bytes(b"1")
    (tmp_path / "foto (2).jpg").write_bytes(b"2")
    assert ruta_libre(tmp_path / "foto.jpg") == tmp_path / "foto (3).jpg"
    assert ruta_libre(tmp_path / "nueva.jpg") == tmp_path / "nueva.jpg"


def test_la_leyenda_dice_donde_guardarlo_o_que_hacer(tmp_path):
    assert leer_leyenda("guárdalo en documentos", tmp_path) == (Path("~/Documents").expanduser(), "")
    assert leer_leyenda("en el escritorio", tmp_path) == (Path("~/Desktop").expanduser(), "")
    assert leer_leyenda("resúmelo en 3 puntos", tmp_path) == (tmp_path, "resúmelo en 3 puntos")
    assert leer_leyenda("guárdalo en la luna", tmp_path) == (tmp_path, "guárdalo en la luna")  # no es una carpeta conocida
    assert leer_leyenda("", tmp_path) == (tmp_path, "")


def test_queda_marcado_como_bajado_de_internet(tmp_path):
    ruta = tmp_path / "a.pdf"
    ruta.write_bytes(b"%PDF")
    marcar_de_internet(ruta)
    assert "ZoneId=3" in Path(f"{ruta}:Zone.Identifier").read_text(encoding="ascii")


# ---------- el bot, con mensajes falsos ----------

class _Bajable:
    def __init__(self, datos=b"datos", nombre=None, peso=None):
        self.datos, self.file_name, self.file_size = datos, nombre, peso if peso is not None else len(datos)
        self.performer = self.title = None

    async def get_file(self):
        async def bajar(custom_path):
            Path(custom_path).write_bytes(self.datos)
        return SimpleNamespace(download_to_drive=bajar)


def _mensaje(id_=1, caption=None, album=None, **adjunto):
    m = SimpleNamespace(document=None, photo=None, video=None, audio=None, video_note=None, voice=None, text=None,
                        caption=caption, media_group_id=album, message_id=id_, respuestas=[])

    async def reply_text(texto):
        m.respuestas.append(texto)
    m.reply_text = reply_text
    for clave, valor in adjunto.items():
        setattr(m, clave, valor)
    return m


def _update(mensaje, chat=MI_CHAT):
    return SimpleNamespace(effective_chat=SimpleNamespace(id=int(chat)), message=mensaje)


def _puerta(tmp_path, monkeypatch, recibidos=None, pedidos=None):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", MI_CHAT)

    async def recibir(rutas, pedido):
        recibidos.append(([r.name for r in rutas], pedido))
        return "Es un informe de ventas." if pedido else None

    async def encolar(texto, origen):
        pedidos.append((texto, origen))
        return "Son las 14:05."

    async def transcribir(ruta):
        assert ruta.exists()
        return "qué hora es"

    return PuertaTelegram(encolar, None, carpeta=str(tmp_path), recibir=recibir, transcribir=transcribir)


def _correr(puerta, corrutina):
    async def principal():
        puerta._bucle = asyncio.get_running_loop()
        await corrutina
        await asyncio.sleep(0.2)  # el cierre de un álbum
    asyncio.run(principal())


def test_un_documento_queda_en_la_carpeta_y_el_bot_dice_donde(tmp_path, monkeypatch):
    recibidos, pedidos = [], []
    puerta = _puerta(tmp_path, monkeypatch, recibidos, pedidos)
    m = _mensaje(document=_Bajable(b"%PDF-1.4", "Informe octubre.pdf"))
    _correr(puerta, puerta._archivo(_update(m), None))
    assert (tmp_path / "Informe octubre.pdf").read_bytes() == b"%PDF-1.4"
    assert m.respuestas[0].startswith("✅ Guardado en el PC:") and "Informe octubre.pdf" in m.respuestas[0]
    assert recibidos == [(["Informe octubre.pdf"], "")]


def test_con_un_pedido_en_la_leyenda_responde_sobre_el_archivo(tmp_path, monkeypatch):
    recibidos, pedidos = [], []
    puerta = _puerta(tmp_path, monkeypatch, recibidos, pedidos)
    m = _mensaje(caption="resúmelo", document=_Bajable(b"texto", "ventas.txt"))
    _correr(puerta, puerta._archivo(_update(m), None))
    assert recibidos == [(["ventas.txt"], "resúmelo")] and m.respuestas[0].endswith("Es un informe de ventas.")


def test_ejecutables_se_guardan_pero_nunca_se_abren(tmp_path, monkeypatch):
    abiertos = []
    monkeypatch.setattr(pt.os, "startfile", abiertos.append, raising=False)
    puerta = _puerta(tmp_path, monkeypatch, [], [])
    m = _mensaje(caption="ábrelo", document=_Bajable(b"MZ", "instalador.exe"))
    _correr(puerta, puerta._archivo(_update(m), None))
    assert (tmp_path / "instalador.exe").exists() and abiertos == [] and "no lo abro" in m.respuestas[0]
    pdf = _mensaje(id_=2, caption="ábrelo", document=_Bajable(b"%PDF", "plano.pdf"))
    _correr(puerta, puerta._archivo(_update(pdf), None))
    assert abiertos == [tmp_path / "plano.pdf"] and "Abierto en el PC" in pdf.respuestas[0]


def test_mas_de_20_mb_no_se_intenta_bajar(tmp_path, monkeypatch):
    puerta = _puerta(tmp_path, monkeypatch, [], [])
    m = _mensaje(video=_Bajable(nombre="viaje.mp4", peso=50 * 2**20))
    _correr(puerta, puerta._archivo(_update(m), None))
    assert "20 MB" in m.respuestas[0] and not list(tmp_path.iterdir())


def test_otro_chat_no_puede_mandar_nada(tmp_path, monkeypatch):
    recibidos = []
    puerta = _puerta(tmp_path, monkeypatch, recibidos, [])
    m = _mensaje(document=_Bajable(b"x", "virus.pdf"))
    _correr(puerta, puerta._archivo(_update(m, chat="999"), None))
    assert "No autorizado" in m.respuestas[0] and not list(tmp_path.iterdir()) and recibidos == []


def test_un_album_se_guarda_entero_y_responde_una_vez(tmp_path, monkeypatch):
    monkeypatch.setattr(pt, "ESPERA_ALBUM", 0.05)
    recibidos = []
    puerta = _puerta(tmp_path, monkeypatch, recibidos, [])
    mensajes = [_mensaje(id_=i, album="A1", caption="guárdalo en documentos" if i == 1 else None,
                         photo=[_Bajable(b"chica"), _Bajable(f"foto{i}".encode())]) for i in (1, 2, 3)]
    monkeypatch.setitem(pt.CARPETAS, "documentos", str(tmp_path / "Documentos"))

    async def todas():
        for m in mensajes:
            await puerta._archivo(_update(m), None)
    _correr(puerta, todas())
    fotos = sorted((tmp_path / "Documentos").glob("foto-*.jpg"))
    assert [f.read_bytes() for f in fotos] == [b"foto1", b"foto2", b"foto3"]  # la de más resolución de cada una
    respuestas = [r for m in mensajes for r in m.respuestas]
    assert len(respuestas) == 1 and respuestas[0].startswith("✅ 3 archivos guardados") and len(recibidos[0][0]) == 3


def test_una_nota_de_voz_es_un_pedido(tmp_path, monkeypatch):
    pedidos = []
    puerta = _puerta(tmp_path, monkeypatch, [], pedidos)
    m = _mensaje(voice=_Bajable(b"OggS"))
    _correr(puerta, puerta._voz(_update(m), None))
    assert pedidos == [("qué hora es", "telegram")]
    assert m.respuestas == ["🎙️ «qué hora es»\n\nSon las 14:05."] and not list(tmp_path.iterdir())  # no queda guardada


def test_el_bot_real_se_arma_con_todos_sus_manejadores(tmp_path, monkeypatch):
    from telegram.ext import CallbackQueryHandler, CommandHandler, MessageHandler

    app = _puerta(tmp_path, monkeypatch, [], []).aplicacion("123456:ABCdefGHIjklMNOpqrSTUvwxYZ0123456789")
    manejadores = app.handlers[0]
    manejados = set().union(*(m.commands for m in manejadores if isinstance(m, CommandHandler)))
    assert {c for c, _ in pt.COMANDOS} | {"start"} <= manejados  # cada comando del menú «/» tiene quien lo atienda
    assert sum(isinstance(m, MessageHandler) for m in manejadores) == 3
    assert sum(isinstance(m, CallbackQueryHandler) for m in manejadores) == 1  # los botones bajo los avisos

    def mensaje_real(**campos):
        from datetime import datetime

        from telegram import Chat, Message
        return Message(1, datetime.now(), Chat(int(MI_CHAT), "private"), **campos)

    from telegram import Document, PhotoSize, Update, Voice
    casos = {"documento": mensaje_real(document=Document("f1", "u1", file_name="a.pdf")),
             "foto": mensaje_real(photo=(PhotoSize("f2", "u2", 90, 90),)),
             "voz": mensaje_real(voice=Voice("f3", "u3", 3)), "texto": mensaje_real(text="hola")}
    quien = {nombre: next(m.callback.__name__ for m in manejadores
                          if isinstance(m, MessageHandler) and m.check_update(Update(1, message=msg)))
             for nombre, msg in casos.items()}
    assert quien == {"documento": "_archivo", "foto": "_archivo", "voz": "_voz", "texto": "_mensaje"}


def test_que_llego_en_cada_tipo_de_mensaje():
    assert que_llego(_mensaje(document=_Bajable(nombre="a.pdf")))[1:] == ("a.pdf", "documento")
    assert que_llego(_mensaje(photo=[_Bajable(), _Bajable()]))[2] == "foto"
    audio = _Bajable(nombre=None)
    audio.performer, audio.title = "Don Toliver", "Lemonade"
    assert que_llego(_mensaje(audio=audio))[1] == "Don Toliver - Lemonade.mp3"
    assert que_llego(_mensaje()) is None


def test_el_nucleo_avisa_en_el_chat_y_hace_el_pedido_con_los_archivos(tmp_path):
    from axiom.adjuntos import Adjuntos
    from axiom.nucleo.conversacion import ConversacionMixin

    class Nucleo(ConversacionMixin):
        def __init__(self):
            self.bus = SimpleNamespace(eventos=[], emitir=lambda tipo, **d: self.bus.eventos.append((tipo, d)))
            self.adjuntos = Adjuntos(self.bus, ver=None, capturas=tmp_path)
            self.encolados = []

        async def encolar(self, texto, origen):
            self.encolados.append((texto, origen, [a.nombre for a in self.adjuntos.pendientes]))
            return "Resumen listo."

    ruta = tmp_path / "notas.txt"
    ruta.write_text("hola mundo", encoding="utf-8")
    n = Nucleo()
    assert asyncio.run(n.recibido_de_telegram([ruta], "")) is None and n.encolados == []
    assert n.bus.eventos[0][0] == "recibido" and n.adjuntos.recibidos == [ruta]
    assert n.adjuntos.de_telegram("resume lo que te mandé por Telegram") == [ruta]
    assert n.adjuntos.de_telegram("resume esto") == []
    assert asyncio.run(n.recibido_de_telegram([ruta], "resúmelo")) == "Resumen listo."
    assert n.encolados == [("resúmelo", "telegram", ["notas.txt"])]


# ---------- Claude Code y modo centinela por Telegram ----------

class _ClaudeFalso:
    def __init__(self):
        self.llamadas = []

    def sesion_de_mensaje(self, mensaje_id):
        return "s1" if mensaje_id == 77 else None

    def escribir(self, texto, cual="", via="axiom", enter=True):
        self.llamadas.append(("escribir", texto, cual, via))
        return "Listo, se lo escribí a Claude Code en axiom2."

    def teclas(self, nombres, cual=""):
        self.llamadas.append(("teclas", nombres, cual))
        return "Tecla enter en axiom2."

    def estado_claude_code(self, sesion=""):
        return "1. ⏳ axiom2 · trabajando 2 min"

    def pantalla(self, cual="", lineas=30):
        raise ValueError("No hay ninguna sesión de Claude Code abierta en una terminal.")


def _puerta_claude(tmp_path, monkeypatch, pedidos, claude, vigia=None):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", MI_CHAT)

    async def encolar(texto, origen):
        pedidos.append((texto, origen))
        return "respuesta de AXIOM"
    return PuertaTelegram(encolar, None, carpeta=str(tmp_path), claude=claude, vigia=vigia)


def test_responder_a_un_aviso_de_claude_le_escribe_a_esa_sesion(tmp_path, monkeypatch):
    pedidos, claude = [], _ClaudeFalso()
    puerta = _puerta_claude(tmp_path, monkeypatch, pedidos, claude)
    m = _mensaje(text="ahora agrega pruebas")
    m.reply_to_message = SimpleNamespace(message_id=77)
    _correr(puerta, puerta._mensaje(_update(m), None))
    assert claude.llamadas == [("escribir", "ahora agrega pruebas", "s1", "telegram")] and pedidos == []
    suelto = _mensaje(id_=2, text="qué hora es")
    suelto.reply_to_message = None
    _correr(puerta, puerta._mensaje(_update(suelto), None))
    assert pedidos == [("qué hora es", "telegram")]  # lo que no responde a un aviso va a AXIOM, como siempre


def test_los_comandos_de_claude(tmp_path, monkeypatch):
    claude = _ClaudeFalso()
    puerta = _puerta_claude(tmp_path, monkeypatch, [], claude)
    m = _mensaje()
    _correr(puerta, puerta._cmd_claude(_update(m), SimpleNamespace(args=["corre", "los", "tests"])))
    _correr(puerta, puerta._cmd_claude(_update(m), SimpleNamespace(args=[])))
    _correr(puerta, puerta._cmd_ver(_update(m), SimpleNamespace(args=[])))
    _correr(puerta, puerta._cmd_tecla(_update(m), SimpleNamespace(args=["esc"])))
    assert claude.llamadas == [("escribir", "corre los tests", "", "telegram"), ("teclas", ["esc"], "")]
    assert m.respuestas[0].startswith("Listo, se lo escribí") and m.respuestas[1].startswith("1. ⏳ axiom2")
    assert m.respuestas[2] == "⚠️ No hay ninguna sesión de Claude Code abierta en una terminal."  # el error, como mensaje


def test_los_botones_responden_el_permiso_una_sola_vez(tmp_path, monkeypatch):
    claude = _ClaudeFalso()
    puerta = _puerta_claude(tmp_path, monkeypatch, [], claude)
    aviso, quitado = _mensaje(id_=77), []

    async def nada(*_a, **_k):
        quitado.append(_a)
    consulta = SimpleNamespace(data="cc:si:s1", message=aviso, answer=nada, edit_message_reply_markup=nada)
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=int(MI_CHAT)), effective_message=aviso,
                             message=None, callback_query=consulta)
    _correr(puerta, puerta._boton(update, None))
    assert claude.llamadas == [("teclas", ["enter"], "s1")] and (None,) in quitado
    assert aviso.respuestas == ["✅ Permitido: Claude sigue."]
    ajeno = SimpleNamespace(effective_chat=SimpleNamespace(id=999), effective_message=aviso, message=None,
                            callback_query=SimpleNamespace(data="cc:si:s1", message=aviso, answer=nada,
                                                           edit_message_reply_markup=nada))
    _correr(puerta, puerta._boton(ajeno, None))
    assert len(claude.llamadas) == 1  # otro chat no puede apretar nada


@pytest.mark.parametrize("texto, pide", [
    ("Mándame una captura de pantalla", True), ("captura", True), ("un pantallazo por favor", True),
    ("Axi, toma una captura del PC", True), ("mándame una foto de la pantalla", True),
    ("mándame una foto", False), ("qué ves en esta captura", False), ("abre las capturas", False),
])
def test_que_es_pedir_una_captura(texto, pide):
    assert pt.pide_captura(texto) is pide


def test_la_captura_sale_al_tiro_sin_pasar_por_el_cerebro(tmp_path, monkeypatch):
    from axiom import avisos

    pedidos = []
    puerta = _puerta(tmp_path, monkeypatch, [], pedidos)
    monkeypatch.setattr(avisos, "captura_jpeg", lambda ventana=None: b"JPEG")
    m = _mensaje(text="Mándame una captura de pantalla")
    fotos = []

    async def reply_photo(foto, caption=None, **_k):
        fotos.append((foto, caption))
        return SimpleNamespace(message_id=9)
    m.reply_photo = reply_photo
    m.reply_to_message = None
    _correr(puerta, puerta._mensaje(_update(m), None))
    assert pedidos == [] and fotos[0][0] == b"JPEG" and fotos[0][1].startswith("🖥️ Tu pantalla")
    monkeypatch.setattr(avisos, "captura_jpeg", lambda ventana=None: None)  # pantalla bloqueada
    _correr(puerta, puerta._mensaje(_update(m), None))
    assert m.respuestas == ["No pude capturar la pantalla (¿está bloqueada o el PC en reposo?)."]


def test_el_boton_actualizar_manda_la_pantalla_y_el_panel_de_nuevo(tmp_path, monkeypatch):
    """31/10: «Actualizar» solo editaba el texto del panel; ahora manda la captura del PC y el panel sale debajo."""
    from axiom import avisos

    monkeypatch.setattr(avisos, "captura_jpeg", lambda ventana=None: b"JPEG")
    llamadas, fotos = [], []
    vigia = SimpleNamespace(activo=True, refrescar=lambda *a: llamadas.append((a, len(fotos))),
                            panel=lambda: "📊 Estado del PC · 16:40")
    puerta = _puerta_claude(tmp_path, monkeypatch, [], None, vigia)
    panel = _mensaje(id_=50)

    async def reply_photo(foto, caption=None, **k):
        fotos.append((foto, caption, k.get("do_quote")))
        return SimpleNamespace(message_id=60 + len(fotos))
    panel.reply_photo = reply_photo

    async def nada(*_a, **_k):
        pass
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=int(MI_CHAT)), effective_message=panel, message=None,
                             callback_query=SimpleNamespace(data="vg:actualizar", message=panel, answer=nada))
    _correr(puerta, puerta._boton(update, None))
    assert fotos[0][0] == b"JPEG" and fotos[0][1].startswith("🖥️ Tu pantalla") and fotos[0][2] is False
    assert llamadas == [((False, None, True), 1)]  # el panel, forzado y DESPUÉS de la foto: queda abajo con sus botones
    assert puerta.ultimo_id == 61  # la foto es el último mensaje: refrescar saca el panel de nuevo debajo
    vigia.activo = False  # un panel viejo, con el modo apagado: igual responde, con la pantalla
    _correr(puerta, puerta._boton(update, None))
    assert fotos[-1][1].startswith("📊 Estado del PC") and "/centinela on" in fotos[-1][1]
    monkeypatch.setattr(avisos, "captura_jpeg", lambda ventana=None: None)  # pantalla bloqueada: el texto igual llega
    _correr(puerta, puerta._boton(update, None))
    assert panel.respuestas[-1].startswith("📊 Estado del PC") and "No pude capturar" in panel.respuestas[-1]


def test_centinela_por_comando(tmp_path, monkeypatch):
    llamado = []
    vigia = SimpleNamespace(activar=lambda encender=True: llamado.append(encender) or ("activo" if encender else "apagado"))
    puerta = _puerta_claude(tmp_path, monkeypatch, [], None, vigia)
    m = _mensaje()
    _correr(puerta, puerta._cmd_centinela(_update(m), SimpleNamespace(args=[])))
    _correr(puerta, puerta._cmd_centinela(_update(m), SimpleNamespace(args=["off"])))
    _correr(puerta, puerta._cmd_claude(_update(m), SimpleNamespace(args=[])))
    assert llamado == [True, False] and m.respuestas[:2] == ["activo", "apagado"]
    assert "no está disponible" in m.respuestas[2]


def test_nueva_por_telegram_abre_y_responde(tmp_path, monkeypatch):
    abiertas = []
    claude = _ClaudeFalso()
    claude.nueva = lambda texto="", via="telegram": abiertas.append((texto, via)) or "Abrí Claude Code en Encargos."
    puerta = _puerta_claude(tmp_path, monkeypatch, [], claude)
    m = _mensaje()
    _correr(puerta, puerta._cmd_nueva(_update(m), SimpleNamespace(args=["ventas:", "haz", "una", "lista"])))
    assert abiertas == [("ventas: haz una lista", "telegram")]
    assert m.respuestas == ["Abriendo Claude Code en el PC… (unos segundos)", "Abrí Claude Code en Encargos."]
