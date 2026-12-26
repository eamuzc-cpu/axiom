"""Carpetas del PC desde el chat y desde Telegram (2026-10-29): listar lo más nuevo primero y por tipo, mandar varios
archivos en un álbum, lo seleccionado en el Explorador, /carpeta y /enviar, y lo que nunca sale (claves, inventados)."""
import asyncio
import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import explorador
from axiom import puerta_telegram as pt
from axiom.puerta_telegram import PuertaTelegram, mandar, problema_envio

RAIZ = Path(__file__).resolve().parents[1]


def _plugin(nombre):
    spec = importlib.util.spec_from_file_location(f"prueba_{nombre}", RAIZ / "plugins" / f"{nombre}.py")
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@pytest.fixture
def descargas(tmp_path):
    """4 imágenes nuevas, un PDF viejo, una carpeta y un .env (con fechas distintas)."""
    for n, nombre in enumerate(["viejo.pdf", "a.jfif", "b.jfif", "c.png", "d.jpg"]):
        ruta = tmp_path / nombre
        ruta.write_bytes(b"x" * (n + 1))
        os.utime(ruta, (1_700_000_000 + n * 60,) * 2)
    (tmp_path / "Proyectos").mkdir()
    os.utime(tmp_path / "Proyectos", (1_600_000_000,) * 2)
    (tmp_path / ".env").write_text("CLAVE=1")
    os.utime(tmp_path / ".env", (1_500_000_000,) * 2)
    return tmp_path


def test_alias_de_carpetas():
    assert explorador.resolver("descargas") == explorador.resolver("la descarga") == Path("~/Downloads").expanduser()
    assert explorador.resolver("~/x") == Path("~/x").expanduser()


def test_listar_lo_mas_nuevo_primero_y_por_tipo(descargas):
    imagenes = explorador.listar(descargas, "recientes", "imagenes")
    assert [p.name for p in imagenes] == ["d.jpg", "c.png", "b.jfif", "a.jfif"]  # .jfif también es imagen
    assert [p.name for p in explorador.listar(descargas, "nombre", "pdf")] == ["viejo.pdf"]
    texto = _plugin("archivos").listar_carpeta(str(descargas), orden="recientes", tipo="imagenes", cantidad=2)
    assert texto.startswith(f"Carpeta {descargas} · 4 imagenes, lo más nuevo primero:")
    assert "📄 d.jpg · 0 KB · " in texto and "c.png" in texto and "b.jfif" not in texto and "(… y 2 más)" in texto


def test_nada_seleccionado_sugiere_mirar_o_preguntar(monkeypatch):
    archivos = _plugin("archivos")
    monkeypatch.setattr(explorador, "seleccionados", lambda: [])
    assert "ver_pantalla" in archivos.archivos_seleccionados() and "pregúntale" in archivos.archivos_seleccionados()


def test_lo_que_no_se_manda(descargas):
    assert "No existe" in problema_envio([descargas / "inventado.png"])
    assert "No existe" in problema_envio([descargas / "Proyectos"])  # una carpeta no es un archivo
    assert "claves" in problema_envio([descargas / ".env"])
    assert problema_envio([descargas / "a.jfif"]) is None


class _Bot:
    def __init__(self):
        self.envios = []

    async def send_photo(self, chat, datos, caption=None, **esperas):
        self.envios.append(("foto", caption, esperas["write_timeout"]))

    async def send_media_group(self, chat, medios, **esperas):
        self.envios.append(("album", len(medios), medios[0].caption))

    async def send_document(self, chat, datos, filename=None, caption=None, **esperas):
        self.envios.append(("archivo", filename, caption))

    async def send_message(self, chat, texto):
        self.envios.append(("texto", texto))

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


def test_varias_fotos_van_en_un_album_y_lo_demas_como_archivo(descargas):
    bot = _Bot()
    archivos = [descargas / n for n in ("a.jfif", "b.jfif", "c.png", "viejo.pdf")]
    asyncio.run(mandar(bot, "1", archivos, "tus fotos"))
    assert bot.envios == [("album", 3, "tus fotos"), ("archivo", "viejo.pdf", None)]
    bot = _Bot()
    asyncio.run(mandar(bot, "1", [descargas / "a.jfif"]))
    assert bot.envios == [("foto", None, 180)]  # 5 s por defecto no alcanzaba a subir una foto de 2 MB


def test_enviar_a_telegram_lo_seleccionado_y_sin_inventar(descargas, monkeypatch, tmp_path):
    salida = _plugin("telegram_salida")
    bot = _Bot()
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:x")
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", "555")
    monkeypatch.setitem(sys.modules, "telegram", SimpleNamespace(
        Bot=lambda _t: bot, InputMediaPhoto=lambda _datos, caption=None: SimpleNamespace(caption=caption)))
    monkeypatch.setattr(salida, "respaldar_enviado", lambda *_: None)
    monkeypatch.setattr(explorador, "seleccionados", lambda: [descargas / "a.jfif", descargas / "Proyectos"])
    assert asyncio.run(salida.enviar_a_telegram(ruta="seleccionados")) == \
        "Listo, te mandé 1 archivo a Telegram: a.jfif."  # la carpeta seleccionada no se manda
    varios = f"{descargas / 'c.png'}; {descargas / 'd.jpg'}"
    assert asyncio.run(salida.enviar_a_telegram(ruta=varios)).startswith("Listo, te mandé 2 archivos")
    assert bot.envios[-1][0] == "album"
    antes = len(bot.envios)
    respuesta = asyncio.run(salida.enviar_a_telegram(ruta=f"{descargas / 'c.png'}; {descargas / 'Gemini_1.png'}"))
    assert respuesta.startswith("No existe") and len(bot.envios) == antes  # uno inventado: no sale ninguno


def test_carpeta_y_enviar_desde_telegram(descargas, monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", "555")
    puerta = PuertaTelegram(None, None, carpeta=str(descargas))
    texto = puerta.ver_carpeta(str(descargas))
    assert "1. 📄 d.jpg" in texto and "2. 📄 c.png" in texto and "/enviar" in texto
    assert [p.name for p in puerta._elegidos("1-2, 4")] == ["d.jpg", "c.png", "a.jfif"]
    with pytest.raises(ValueError, match="del 1 al"):
        puerta._elegidos("99")
    with pytest.raises(ValueError, match="¿Cuáles?"):
        puerta._elegidos("")
    with pytest.raises(ValueError, match="es un archivo"):
        puerta.ver_carpeta("1")
    numero = next(n for n, p in enumerate(puerta._listado, 1) if p.name == "Proyectos")
    assert puerta.ver_carpeta(str(numero)).startswith(f"📂 {descargas / 'Proyectos'}")  # entra a la carpeta
    assert pt.COMANDOS[-1][0] == "ayuda" and {"carpeta", "enviar"} <= {c for c, _ in pt.COMANDOS}
