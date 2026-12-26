"""Noticias de los portales guardados (axiom/noticias.py) y la bienvenida al iniciar sesión (axiom/bienvenida.py)."""
import asyncio
from types import SimpleNamespace

import pytest

from axiom import config
from axiom.bienvenida import Bienvenida
from axiom.noticias import Noticias, leer_feed, normalizar_portal

RSS = b"""<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Hipertextual - Tecnologia</title>
<item><title>Nvidia presenta su IA nueva</title><link>https://hipertextual.com/a</link>
<pubDate>Wed, 29 Oct 2026 18:21:00 +0000</pubDate><description>&lt;p&gt;Una &lt;b&gt;inteligencia artificial&lt;/b&gt; m\xc3\xa1s r\xc3\xa1pida.&lt;/p&gt;</description></item>
<item><title>Windows 11 se reinstala desde la nube</title><link>https://hipertextual.com/b</link>
<pubDate>Wed, 29 Oct 2026 16:00:00 +0000</pubDate></item></channel></rss>"""
ATOM = b"""<?xml version="1.0" encoding="utf-8"?><feed xmlns="http://www.w3.org/2005/Atom"><title>Gizmodo en Espa\xc3\xb1ol</title>
<entry><title>Un hallazgo maya</title><link rel="alternate" href="https://es.gizmodo.com/maya"/>
<published>2026-10-29T17:15:00Z</published><summary>Dientes como ofrenda.</summary></entry></feed>"""
PORTADA = b'<html><head><link rel="alternate" type="application/rss+xml" title="Feed" href="/feed/"></head></html>'


class Web:
    def __init__(self, paginas):
        self.paginas, self.pedidas = paginas, []

    def __call__(self, url):
        self.pedidas.append(url)
        if url not in self.paginas:
            raise OSError(f"404 {url}")
        return self.paginas[url]


def test_lee_rss_y_atom_limpia_el_html_y_toma_el_nombre_del_portal():
    nombre, noticias = leer_feed(RSS, "https://hipertextual.com/")
    assert nombre == "Hipertextual" and len(noticias) == 2
    assert noticias[0].resumen == "Una inteligencia artificial más rápida." and noticias[0].fecha.hour == 18
    nombre, (maya,) = leer_feed(ATOM, "https://es.gizmodo.com/")
    assert nombre == "Gizmodo en Español" and maya.enlace == "https://es.gizmodo.com/maya" and maya.fecha.minute == 15


def test_encuentra_el_feed_solo_ordena_por_fecha_filtra_y_recuerda_el_feed(tmp_path):
    web = Web({"https://hipertextual.com/": PORTADA, "https://hipertextual.com/feed/": RSS,
               "https://es.gizmodo.com/": b"<html></html>", "https://es.gizmodo.com/feed": ATOM})
    portales = ["https://hipertextual.com/", "https://es.gizmodo.com/"]
    n = Noticias(lambda: portales, cache=tmp_path / "feeds.json", bajar=web)
    lista, fallas = n.titulares()
    assert [x.titulo for x in lista] == ["Nvidia presenta su IA nueva", "Un hallazgo maya", "Windows 11 se reinstala desde la nube"]
    assert not fallas and "https://es.gizmodo.com/feed" in (tmp_path / "feeds.json").read_text(encoding="utf-8")
    assert [x.titulo for x in n.titulares(tema="inteligencia")[0]] == ["Nvidia presenta su IA nueva"]  # también en el resumen
    otra = Noticias(lambda: portales, cache=tmp_path / "feeds.json", bajar=Web({"https://es.gizmodo.com/feed": ATOM}))
    assert otra.titulares(portal="gizmodo")[0][0].titulo == "Un hallazgo maya"  # usa el feed recordado, sin la portada
    texto = n.noticias(portal="gizmodo")
    assert "[29/10" in texto and "Gizmodo en Español] Un hallazgo maya" in texto


def test_la_lista_de_portales_se_cambia_y_solo_guarda_los_que_se_pueden_leer(tmp_path):
    lista = ["https://hipertextual.com/"]
    guardadas = []
    web = Web({"https://www.xataka.com/": b"<html></html>", "https://www.xataka.com/feed": RSS})
    n = Noticias(lambda: lista, guardar=lambda l: (guardadas.append(l), lista.__setitem__(slice(None), l)), bajar=web)
    assert "Agregado" in n.portales_de_noticias("agregar", "www.xataka.com") and lista[-1] == "https://www.xataka.com/"
    with pytest.raises(ValueError, match="no encontré el RSS"):
        n.portales_de_noticias("agregar", "sinfeed.com")
    with pytest.raises(ValueError, match="dirección web"):
        normalizar_portal("xataka")
    assert "Quitado" in n.portales_de_noticias("quitar", "hipertextual") and lista == ["https://www.xataka.com/"]
    assert "No tienes ningún portal" in n.portales_de_noticias("quitar", "gizmodo") and len(guardadas) == 2


def _app(tmp_path, herramientas):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "axiom.yaml").write_text("bienvenida:\n  trato: jefe\n", encoding="utf-8")
    eventos, ejecutadas, mostradas = [], [], []

    async def ejecutar(nombre, args, origen=None):
        ejecutadas.append((nombre, args, origen))
        return herramientas.get(nombre, f"La herramienta {nombre} no existe.")

    return SimpleNamespace(
        raiz=tmp_path, cfg=config.cargar(tmp_path), bus=SimpleNamespace(emitir=lambda t, **d: eventos.append((t, d))),
        registro=SimpleNamespace(ejecutar=ejecutar),
        noticias=SimpleNamespace(noticias=lambda *a: "• [Hipertextual] Nvidia presenta su IA nueva"),
        programador=SimpleNamespace(tareas_programadas=lambda: "[0] 06:00 (una vez): configurar un mejor TTS"),
        ventanas=SimpleNamespace(mostrar_en_pantalla=lambda archivos: mostradas.append(archivos)),
    ), eventos, ejecutadas, mostradas


def test_se_configura_pidiendolo_y_queda_en_ajustes(tmp_path):
    app, *_ = _app(tmp_path, {})
    b = Bienvenida(app, tmp_path / "data" / "bienvenida.json")
    assert "te cuento el clima, las noticias" in b.configurar_bienvenida()
    b.configurar_bienvenida("quitar", "el mercado")
    b.configurar_bienvenida("agregar", "Spotify")
    b.configurar_bienvenida("trato", "jefazo")
    guardado = config.cargar(tmp_path)["bienvenida"]
    assert "mercado" not in guardado["partes"] and guardado["abrir"] == ["Spotify"] and guardado["trato"] == "jefazo"
    b.configurar_bienvenida("agregar", "trading")  # sinónimo: vuelve el mercado, en su lugar
    assert config.cargar(tmp_path)["bienvenida"]["partes"] == ["clima", "noticias", "mercado", "correo", "calendario"]
    assert "No tengo «Discord»" in b.configurar_bienvenida("quitar", "Discord")
    b.configurar_bienvenida("desactivar")
    assert b.toca() is False


def test_una_vez_por_inicio_de_sesion(tmp_path):
    app, *_ = _app(tmp_path, {})
    sesion = [1000.0]
    b = Bienvenida(app, tmp_path / "data" / "bienvenida.json", sesion=lambda: sesion[0])
    assert b.toca()
    b._marcar()
    assert not b.toca()  # reiniciar AXIOM en la misma sesión no la repite
    sesion[0] = 90_000.0  # otro inicio de sesión (aunque el «inicio rápido» deje igual la hora de arranque)
    assert b.toca()


def test_da_la_bienvenida_con_todo_abre_los_widgets_y_las_apps(tmp_path, monkeypatch):
    from axiom.hud import clima_datos

    panel = tmp_path / "panel-vigilancia.png"
    panel.write_bytes(b"png")
    herramientas = {"trading_resumen_del_dia": f"📈 Novedades…\nGráficos: {panel}; C:\\x\\PLTR.png",
                    "buscar_gmail": "[1] ● 29/10 · Banco — Tu tarjeta venció", "agenda": "[a] jue 30/10 10:00-11:00 · Dentista"}
    app, eventos, ejecutadas, mostradas = _app(tmp_path, herramientas)
    app.cfg["bienvenida"]["abrir"] = ["Spotify"]
    pronostico = SimpleNamespace(ciudad="Santiago", temp=18, sensacion=17, descripcion="Despejado",
                                 dias=[SimpleNamespace(minima=9, maxima=27, lluvia=0)])
    monkeypatch.setattr(clima_datos, "traer_pronostico", lambda ciudad: pronostico)
    pedidos = []

    async def completar(mensajes, **_k):
        pedidos.append(mensajes)
        return "Bienvenido, jefe. Despejado y 27 grados."

    b = Bienvenida(app, tmp_path / "data" / "bienvenida.json", sesion=lambda: 5.0, completar=completar)
    assert asyncio.run(b.dar()) == "Bienvenido, jefe. Despejado y 27 grados."
    datos = pedidos[0][1]["content"]
    for esperado in ("Santiago: 18° ahora", "Nvidia presenta", "Novedades", "Tu tarjeta venció", "Dentista", "mejor TTS"):
        assert esperado in datos
    assert "Gráficos:" not in datos and "«jefe»" in pedidos[0][0]["content"]
    repartir = [d for t, d in eventos if t == "ventana"]  # una sola vez: el HUD las reparte parejas por la pantalla
    assert repartir == [{"accion": "repartir", "nombres": ["clima", "noticias", "correo", "calendario"],
                         "imagen": str(panel)}] and mostradas == []  # el panel del mercado va entre ellas, no en el visor
    assert ("abrir", {"objetivo": "Spotify"}, "programado") in ejecutadas and not b.toca()


def test_si_el_modelo_no_responde_saluda_igual_sin_inventar(tmp_path, monkeypatch):
    app, *_ = _app(tmp_path, {})
    app.cfg["bienvenida"]["partes"] = ["noticias", "correo"]

    async def caido(*_a, **_k):
        raise TimeoutError("sin red")

    texto = asyncio.run(Bienvenida(app, tmp_path / "b.json", sesion=lambda: 1.0, completar=caido).dar())
    assert texto.startswith("Bienvenido, jefe. Hoy es") and "las noticias de tus portales, el correo importante" in texto
