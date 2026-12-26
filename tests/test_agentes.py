"""Lo inspirado en Meta Muse, ChatGPT Dots y Claude Duet (2026-10-29): el revisor de acciones, las aprobaciones por
Telegram, las rutinas por evento, el dueto de Claude Code, tomar el control del navegador y las claves fuera del
modelo. Sin red, sin Telegram real y sin abrir diálogos."""
import asyncio
import json
import time
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import credenciales
from axiom.centinela import Centinela
from axiom.dueto import Dueto
from axiom.puerta_telegram import PuertaTelegram
from axiom.relevo import Relevo
from axiom.revisor import Revision, Revisor, leer_veredicto, por_reglas
from axiom.rutinas import PAUSA_S, Rutinas, cumple

# ---------- revisor ----------


def test_reglas_fijas_del_revisor():
    assert por_reglas("powershell", {"comando": "Remove-Item C:\\x -Recurse"}, "ordena mis fotos").veredicto == "bloquear"
    assert por_reglas("powershell", {"comando": "Remove-Item C:\\x -Recurse"}, "borra la carpeta x").veredicto == \
        "confirmar"
    assert por_reglas("Bash", {"command": "rm -rf build"}, "compila").veredicto == "bloquear"
    assert por_reglas("navegar", {"tarea": "compra las zapatillas en falabella"}, "").veredicto == "confirmar"
    assert por_reglas("escribir_texto", {"texto": "AIzaSyA1234567890abcdefghijklmnopqrstuv"}, "").veredicto == "bloquear"
    assert por_reglas("escribir_archivo", {"contenido": "pagar la luz el lunes"}, "") is None  # una nota no es un pago
    assert por_reglas("powershell", {"comando": "Get-ChildItem"}, "") is None


def test_el_modelo_revisor_solo_cuando_nadie_mira():
    vistos = []

    async def completar(mensajes):
        vistos.append(mensajes[-1]["content"])
        return '{"veredicto": "confirmar", "motivo": "manda el archivo fuera del PC"}'

    revisor = Revisor(completar=completar)
    assert asyncio.run(revisor("enviar_correo", {"para": "x@y.cl"}, "manda el informe", profundo=False)) is None
    r = asyncio.run(revisor("enviar_correo", {"para": "x@y.cl"}, "manda el informe", profundo=True))
    assert r == Revision("confirmar", "manda el archivo fuera del PC") and "manda el informe" in vistos[0]
    assert asyncio.run(revisor("clic_en", {"elemento": "Aceptar"}, "", profundo=True)) is None  # clics: sin modelo
    assert leer_veredicto("bla") is None and leer_veredicto('{"veredicto": "quizas"}') is None


def test_si_el_revisor_falla_decides_tu():
    async def caido(_m):
        raise OSError("sin internet")

    assert asyncio.run(Revisor(completar=caido)("enviar_correo", {}, "", profundo=True)).veredicto == "confirmar"
    apagado = Revisor(ajustes=lambda: {"activo": False})
    assert asyncio.run(apagado("powershell", {"comando": "rm -rf /"}, "", profundo=True)) is None


def test_centinela_con_revisor_y_aprobacion_por_telegram():
    preguntas, remotas = [], []

    async def confirmar(detalle, resumen):
        preguntas.append(detalle)
        return True

    async def remoto(detalle, resumen):
        remotas.append(detalle)
        return resumen != "rechazala"

    async def revisor(herramienta, args, pedido, profundo=False):
        return {"peligrosa": Revision("bloquear", "no lo pediste"), "dudosa": Revision("confirmar", "toca dinero")}.get(
            herramienta)

    c = Centinela({}, confirmar)
    c.modo, c.revisor = "automatico", revisor
    correr = asyncio.run
    assert correr(c.autorizar("preguntar", "x", "normal"))[0] and not preguntas  # automático: sin preguntar
    assert correr(c.autorizar("preguntar", "x", "peligrosa")) == (False, "el revisor la bloqueó: no lo pediste")
    assert correr(c.autorizar("preguntar", "x", "dudosa"))[0] and "toca dinero" in preguntas[-1]  # escaló a preguntar
    assert not correr(c.autorizar("preguntar", "x", "normal", origen="telegram"))[0]  # sin Telegram: nunca a distancia
    c.confirmar_remoto = remoto
    assert correr(c.autorizar("preguntar", "x", "normal", origen="telegram")) == (True, "preguntar (aprobado en Telegram)")
    assert correr(c.autorizar("preguntar", "x", "rechazala", origen="rutina")) == (False, "no lo aprobaste en Telegram")
    assert correr(c.autorizar("preguntar", "x", "dudosa", origen="programado"))[0] and len(remotas) == 3


# ---------- aprobaciones por Telegram ----------


def test_boton_aprobar_sirve_una_vez(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", "555")
    puerta = PuertaTelegram(None, None)
    puerta._app, puerta._bucle_tg = SimpleNamespace(), object()  # «activo»
    enviados = []

    async def enviar(texto, botones=None, chat=None):
        enviados.append(botones[0][0][1])
        return 10

    puerta._enviar = enviar

    async def flujo():
        pendiente = asyncio.create_task(puerta.aprobar("¿Borro x?", espera=2))
        await asyncio.sleep(0.05)
        token = enviados[0].split(":")[2]
        assert puerta._decidir(token, True) == "¿Borro x?"
        aprobado = await pendiente
        return aprobado, puerta._decidir(token, False)

    aprobado, segunda = asyncio.run(flujo())
    assert aprobado is True and segunda is None  # el token ya no sirve


# ---------- rutinas ----------


@pytest.fixture
def reloj():
    return SimpleNamespace(t=time.time())


def _rutinas(tmp_path, reloj, **kw):
    disparos = []
    r = Rutinas(tmp_path / "rutinas.json", lambda rutina, detalle: disparos.append((rutina["id"], detalle)),
                reloj=lambda: reloj.t, **kw)
    return r, disparos


def test_rutina_de_archivo_espera_que_termine_de_llegar(tmp_path, reloj):
    from axiom.rutinas import _nacimiento

    carpeta = tmp_path / "Descargas"
    carpeta.mkdir()
    viejo = carpeta / "viejo.pdf"
    viejo.write_bytes(b"1")
    rutinas, _ = _rutinas(tmp_path, reloj)
    rutinas.crear("archivo", "resúmelo", str(carpeta), "pdf", "PDFs")
    rutinas._lista[0]["desde"] = _nacimiento(viejo.stat())  # la rutina nació después del archivo viejo
    time.sleep(0.05)
    (carpeta / "boleta.pdf").write_bytes(b"%PDF")
    (carpeta / "foto.jpg").write_bytes(b"x")  # no calza con el filtro
    (carpeta / "grande.zip.crdownload").write_bytes(b"x")  # sigue bajando
    assert rutinas.revisar(reloj.t) == []  # primera vuelta: anota el tamaño
    disparo = rutinas.revisar(reloj.t + 1)
    assert len(disparo) == 1 and "boleta.pdf" in disparo[0][1] and "viejo" not in disparo[0][1]
    assert disparo[0][0]["archivos"] == [str(carpeta / "boleta.pdf")]  # va adjunto: el cerebro lo lee, no lo imagina
    assert rutinas.revisar(reloj.t + 2 * PAUSA_S) == []  # no se repite
    assert json.loads(rutinas.ruta.read_text(encoding="utf-8"))[0]["veces"] == 1


def test_rutina_de_correo_solo_con_lo_nuevo(tmp_path, reloj):
    bandeja = [SimpleNamespace(id="a", de="Banco", asunto="Pago", extracto="ok")]
    rutinas, _ = _rutinas(tmp_path, reloj, gmail=lambda consulta: list(bandeja))
    rutinas.crear("correo", "avísame", filtro="from:banco")
    assert rutinas.revisar(reloj.t + 200) == []  # lo que ya estaba no dispara
    bandeja.insert(0, SimpleNamespace(id="b", de="Banco", asunto="Transferencia", extracto="recibiste $"))
    disparo = rutinas.revisar(reloj.t + 400)
    assert len(disparo) == 1 and "Transferencia" in disparo[0][1] and "Pago" not in disparo[0][1]
    assert rutinas.revisar(reloj.t + 450) == []  # cada 2 minutos, no en cada vuelta


def test_rutina_termina_se_borra_al_cumplirse(tmp_path, reloj):
    carpeta = tmp_path / "copia"
    carpeta.mkdir()
    rutinas, _ = _rutinas(tmp_path, reloj)
    rutinas.crear("termina", "apaga el PC", str(carpeta))
    fuente = SimpleNamespace(revisar=lambda ahora: [SimpleNamespace(texto="✅ copia dejó de cambiar")])
    rutinas._termina[rutinas._lista[0]["id"]] = fuente
    assert rutinas.revisar(reloj.t + 100)[0][1] == "✅ copia dejó de cambiar"
    assert rutinas._lista == [] and "No hay rutinas" in rutinas.lista()


def test_errores_al_crear_rutinas(tmp_path, reloj):
    rutinas, _ = _rutinas(tmp_path, reloj)
    with pytest.raises(ValueError, match="¿Cuándo?"):
        rutinas.crear("mañana", "algo")
    with pytest.raises(ValueError, match="conecta Google"):
        rutinas.crear("correo", "avísame")
    with pytest.raises(ValueError, match="No encontré"):
        rutinas.crear("termina", "apaga", "programa-que-no-existe-xyz")
    with pytest.raises(ValueError, match="No existe la rutina"):
        rutinas.borrar(3)


def test_webhook_local_con_token(tmp_path, reloj):
    import socket

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    rutinas, disparos = _rutinas(tmp_path, reloj, puerto=puerto)
    r = rutinas.crear("webhook", "corre el respaldo", nombre="respaldo")
    try:
        malo = rutinas.url(r).replace(r["token"], "x")
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(malo, timeout=5)
        assert error.value.code == 404 and disparos == []
        pedido = urllib.request.Request(rutinas.url(r), data=b"terminado el build", method="POST")
        assert json.load(urllib.request.urlopen(pedido, timeout=5))["ok"]
        assert disparos == [(r["id"], "terminado el build")]
        assert rutinas.disparar_webhook(r["id"], r["token"])[0] == 429  # una vez por minuto
        assert "127.0.0.1" in rutinas.lista()
    finally:
        rutinas.detener()


def test_filtros_de_rutina(tmp_path):
    for nombre in ("a.PDF", "factura_10.xlsx", "foto.jfif", "x.zip"):
        (tmp_path / nombre).write_bytes(b"1")
    assert cumple(tmp_path / "a.PDF", "pdf") and cumple(tmp_path / "foto.jfif", "imagenes")
    assert cumple(tmp_path / "factura_10.xlsx", "factura") and cumple(tmp_path / "x.zip", "*.zip")
    assert not cumple(tmp_path / "x.zip", "pdf") and cumple(tmp_path / "x.zip", "")


# ---------- dueto ----------


class _Claude:
    def __init__(self):
        self.escrito = []

    def elegir(self, cual=""):
        return SimpleNamespace(id="s1", nombre="axiom2")

    def texto_termino(self, s, largo):
        return f"✅ Claude Code terminó · {s.nombre}\n{s.respuesta}"

    def escribir(self, texto, cual="", via="axiom"):
        self.escrito.append((texto, cual, via))
        return "Listo, se lo escribí a Claude Code en axiom2."

    def pantalla(self, cual=""):
        return "> 12 tests passed"


def test_dueto_codigo_invitados_y_espejo():
    claude, reloj = _Claude(), SimpleNamespace(t=1000.0)
    d = Dueto(claude, reloj=lambda: reloj.t)
    avisos = []
    d.avisar_invitado = lambda chat, texto: avisos.append((chat, texto))
    with pytest.raises(ValueError, match="No hay ningún dueto"):
        d.unir(7, "Ana", "X")
    texto = d.iniciar()
    assert d.codigo in texto and "/unirme" in texto
    for _ in range(5):
        with pytest.raises(ValueError, match="inválido"):
            d.unir(9, "Intruso", "000000")
    with pytest.raises(ValueError, match="Demasiados"):
        d.unir(9, "Intruso", d.codigo)  # ya ni con el código bueno
    assert "Entraste" in d.unir(7, "Ana", d.codigo.lower())
    d.observar("termino", SimpleNamespace(id="otra", respuesta="x"))  # otra sesión: nada
    d.observar("termino", SimpleNamespace(id="s1", nombre="axiom2", respuesta="listo, clave AIzaSyA1234567890abcdefghijklmnopqrstuv"))
    assert len(avisos) == 1 and avisos[0][0] == 7 and "AIza" not in avisos[0][1]
    assert Dueto.pedido_a_claude("@claude corre los tests") == "corre los tests"
    assert Dueto.pedido_a_claude("/claude@AxiomBot hola") == "hola" and Dueto.pedido_a_claude("hola") is None
    reloj.t += 2000
    with pytest.raises(ValueError, match="vencido"):
        d.unir(8, "Luis", d.codigo)
    assert d.terminar() == "Dueto cerrado (1 invitado)." and avisos[-1] == (7, "👋 El anfitrión cerró el dueto.")


def test_invitado_por_telegram_solo_puede_lo_del_dueto(monkeypatch):
    monkeypatch.setenv("TELEGRAM_ALLOWED_CHAT_ID", "555")
    claude = _Claude()
    d = Dueto(claude)
    puerta = PuertaTelegram(None, None, claude=claude, dueto=d)
    al_anfitrion, decisiones = [], iter([True, False])

    async def enviar(texto, botones=None, chat=None):
        al_anfitrion.append((chat, texto))
        return 50 + len(al_anfitrion)

    async def aprobar(texto, espera=0):
        return next(decisiones)

    puerta._enviar, puerta.aprobar = enviar, aprobar
    d.iniciar()

    async def flujo():
        assert await puerta.atender_invitado(9, "Intruso", "hola") is None  # no es del dueto: «No autorizado»
        assert "Entraste" in await puerta.atender_invitado(7, "Ana", f"/unirme {d.codigo}")
        assert await puerta.atender_invitado(7, "Ana", "/ver") == "> 12 tests passed"
        assert "Se lo mandé" in await puerta.atender_invitado(7, "Ana", "@claude corre los tests")
        assert "esperando" in await puerta.atender_invitado(7, "Ana", "@claude otra cosa")
        await asyncio.sleep(0.05)
        assert await puerta.atender_invitado(7, "Ana", "@claude borra todo") == "⏳ Se lo mandé al anfitrión para que lo apruebe."
        await asyncio.sleep(0.05)
        assert await puerta.atender_invitado(7, "Ana", "¿vamos bien?") == ""
        assert "@claude" in await puerta.atender_invitado(7, "Ana", "/estado")  # comandos de AXIOM: no

    asyncio.run(flujo())
    assert claude.escrito == [("corre los tests", "s1", "dueto")]  # «borra todo» se rechazó: nunca llegó a Claude
    a_ana = [t for c, t in al_anfitrion if c == 7]
    assert a_ana[0].startswith("✅ Aprobado.") and a_ana[1] == "❌ El anfitrión no lo aprobó."
    assert any("Ana (dueto): ¿vamos bien?" in t for c, t in al_anfitrion if c is None) and 7 in puerta._charla.values()


# ---------- tomar el control ----------


def test_relevo_espera_listo_y_no_se_come_otros_textos():
    relevo = Relevo()
    avisos = []

    async def avisar(que):
        avisos.append(que)

    relevo.avisar = avisar

    async def flujo():
        espera = asyncio.create_task(relevo.pedir("resuelve el captcha", espera=2))
        await asyncio.sleep(0.05)
        assert relevo.pendiente and not relevo.responder_texto("abre Steam")  # otro pedido: no es la respuesta
        assert relevo.responder_texto("ya está")
        listo = await espera
        no = asyncio.create_task(relevo.pedir("el código", espera=2))
        await asyncio.sleep(0.05)
        relevo.responder_texto("no puedo")
        return listo, await no, await relevo.pedir("nada", espera=0.05)

    assert asyncio.run(flujo()) == (True, False, False) and avisos[0] == "resuelve el captcha"
    assert not relevo.responder_texto("listo")  # nada pendiente


# ---------- claves fuera del modelo ----------


def test_dominios_y_marcadores():
    assert credenciales.dominio("https://www.Falabella.com/cl/login") == "falabella.com"
    assert credenciales.dominio("bancoestado.cl") == "bancoestado.cl" and credenciales.dominio("falabella") == ""
    datos, pista = credenciales.para_navegar("Inicia sesión en Falabella y revisa mi pedido",
                                             ["falabella.com", "bancoestado.cl"], leer=lambda d: ("yo@x.cl", "s3cr3t"))
    assert set(datos) == {"https://falabella.com", "https://*.falabella.com"}  # el banco no viaja en esta tarea
    assert datos["https://falabella.com"] == {"x_falabella_com_usuario": "yo@x.cl", "x_falabella_com_clave": "s3cr3t"}
    assert "x_falabella_com_clave" in pista and "s3cr3t" not in pista
    assert credenciales.para_navegar("busca el clima", ["falabella.com"], leer=lambda d: ("a", "b")) == ({}, "")


def test_administrador_de_credenciales_de_windows():
    sitio = "prueba-axiom-borrar.example"
    try:
        credenciales.guardar(sitio, "usuario", "cláve ñ 123")
        assert credenciales.leer(sitio) == ("usuario", "cláve ñ 123")
        assert sitio in credenciales.sitios()
    finally:
        assert credenciales.borrar(sitio)
    assert credenciales.leer(sitio) is None and not credenciales.borrar(sitio)


def test_guardar_contrasena_no_abre_dialogos_desde_lejos():
    c = credenciales.Credenciales(origen=lambda: "telegram")
    assert "frente a él" in c.guardar_contrasena("falabella.com")
    assert "dominio" in c.guardar_contrasena("falabella")


def test_la_accion_de_tomar_el_control_entra_en_browser_use():
    from browser_use import Tools

    herramientas = Tools()

    @herramientas.action("Pídele al usuario que tome el control del navegador.")
    async def pedir_ayuda_al_usuario(que_hacer: str):
        return None

    assert "pedir_ayuda_al_usuario" in herramientas.registry.registry.actions
    assert Path(__file__).resolve().parents[1].joinpath("plugins", "web.py").read_text(encoding="utf-8").count(
        "pedir_ayuda_al_usuario") == 1
