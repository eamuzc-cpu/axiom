"""El informe de mejoras (2026-10-29): trazas de cada acción, recuerdos, guardián del PC, encargos verificados,
automatizaciones con pasos validados, laboratorio de código (con git de verdad) y el panel (con HTTP de verdad)."""
import asyncio
import json
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import pytest

from axiom.centinela import Centinela
from axiom.ejecutivo import Ejecutivo, verificar_simple
from axiom.guardian import Guardian, pendiente
from axiom.herramientas import Registro, herramienta, validar
from axiom.laboratorio import Laboratorio, git
from axiom.panel_web import Metricas, Panel
from axiom.recuerdos import Recuerdos, recuerdo_dicho
from axiom.rutinas import Rutinas, rellenar


def _registro():
    eventos = []
    r = Registro(Centinela({}), SimpleNamespace(emitir=lambda tipo, **d: eventos.append((tipo, d))))

    @herramienta(riesgo="seguro")
    def mover(origen: Annotated[str, "desde"], destino: str, copias: int = 1) -> str:
        """Mueve un archivo."""
        return f"Moví {origen} a {destino}."

    @herramienta(riesgo="seguro")
    def falla(x: str = "") -> str:
        """Siempre falla."""
        raise OSError("disco lleno")

    r.agregar(mover)
    r.agregar(falla)
    return r, eventos


# ---------- observabilidad ----------


def test_cada_accion_queda_con_id_duracion_estado_y_sin_claves():
    r, eventos = _registro()
    asyncio.run(r.ejecutar("mover", {"origen": "a.txt", "destino": "password: hunter22222"}))
    asyncio.run(r.ejecutar("falla", {}))
    ok, error = [d for t, d in eventos if t == "herramienta"]
    assert ok["estado"] == "ok" and error["estado"] == "error" and len(ok["id"]) == 8 and ok["ms"] >= 0
    assert "hunter" not in json.dumps(ok["args"]) and ok["origen"] == "local"
    assert validar(r.herramientas["mover"], {"origen": "a", "destino": "{archivo}"}) == []
    problemas = validar(r.herramientas["mover"], {"origen": 3, "color": "x"})
    assert any("destino" in p for p in problemas) and any("color" in p for p in problemas) and \
        any("origen" in p and "string" in p for p in problemas)


# ---------- recuerdos ----------


def test_recuerdos_se_guardan_buscan_corrigen_y_olvidan(tmp_path):
    m = Recuerdos(tmp_path / "r.db")
    a = m.anotar("Mi Tienda es para farmacias de barrio en Chile", "proyecto")
    assert m.anotar("mi tienda es para farmacias de barrio en chile") == a  # repetido: no se duplica
    m.anotar("decidí usar Django y SQLite para la bodega", "decision")
    m.anotar("clave sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789", "dato")
    assert "sk-ant" not in m.buscar_recuerdos("clave")  # una clave dicha por error no queda
    bloque = m.contexto("¿qué le falta a Mi Tienda para las farmacias?")
    assert f"#{a} (proyecto)" in bloque and "Django" not in bloque
    assert m.contexto("hola") == ""
    assert m.corregir(a, "Mi Tienda es para farmacias y almacenes") and "almacenes" in m.buscar_recuerdos("Tienda")
    assert m.olvidar(a) and not m.olvidar(a) and "Tienda" not in m.buscar_recuerdos()


@pytest.mark.parametrize("texto, dato", [
    ("Axi, recuerda que mi cumpleaños es el 3 de mayo", "mi cumpleaños es el 3 de mayo"),
    ("anota que el router está en la pieza", "el router está en la pieza"),
    ("recuérdame en 10 minutos sacar la ropa", None),  # un recordatorio a una hora, no un recuerdo
    ("anota en Obsidian que compré pan", None),
    ("¿recuerdas que te dije lo del banco?", None),
])
def test_recuerda_que(texto, dato):
    assert recuerdo_dicho(texto) == dato


# ---------- guardián ----------


def _muestra(t, libre=100.0, ram=50.0, cpu=10.0, top=None, gpu=60):
    return {"t": t, "cpu": cpu, "ram": ram, "gpu_temp": gpu, "discos": {"C:": libre}, "top": top or [["x", 1, 100]]}


def test_guardian_ve_un_disco_que_se_llena_y_una_fuga():
    g = Guardian(Path("no-existe.json"), avisar=None)
    t0 = 1_000_000.0
    for i in range(60):  # 1 h: el disco baja 1 GB por hora (24 GB al día) y chrome crece 40 MB por minuto
        g.muestras.append(_muestra(t0 + i * 60, libre=40 - i / 60, top=[["chrome.exe", 77, 1000 + 40 * i]]))
    claves = {a.clave for a in g.analizar()}
    assert claves == {"discoC:", "fuga77"}
    assert "se llena en ~2 días" in next(a.texto for a in g.analizar() if a.clave == "discoC:")
    assert {a.clave for a in g.nuevas(t0)} == claves and g.nuevas(t0 + 60) == []  # cada alerta, una vez por hora
    assert "Guardián" in g.resumen() and "chrome.exe" in g.resumen()


def test_guardian_sin_falsas_alarmas_y_ram_sostenida():
    g = Guardian(Path("no-existe.json"))
    for i in range(40):
        g.muestras.append(_muestra(i * 60, ram=95 if i >= 35 else 60, top=[["juego.exe", 5, 3000 + (i % 2) * 500]]))
    assert [a.clave for a in g.analizar()] == ["ram"]  # sube y baja: no es fuga; el disco quieto: nada
    assert abs(pendiente([(0, 0), (1, 2), (2, 4)]) - 2) < 1e-9


# ---------- encargos ----------


def _ejecutivo(tmp_path, respuestas, pasos_ok, origen="local"):
    """respuestas del modelo (plan y verificaciones) en orden; pasos_ok: cuántos pasos «hacen algo»."""
    salidas = iter(respuestas)
    corridos, avisos = [], []

    async def completar(_mensajes):
        return next(salidas)

    async def correr_paso(texto, origen_paso):
        corridos.append((texto, origen_paso))
        return "Hecho.", ["listar_carpeta({}) -> 3 archivos"]

    async def avisar(texto, botones, mensaje, final):
        avisos.append((texto, final))
        return 99

    e = Ejecutivo(tmp_path / "encargos.json", lambda: "- listar_carpeta: lista", correr_paso, avisar, completar,
                  origen=lambda: origen)
    return e, corridos, avisos


def test_encargo_planea_ejecuta_verifica_y_termina(tmp_path):
    plan = ('{"pasos": [{"hacer": "lista la carpeta descargas", "comprobar": "hay una lista"}, '
            '{"hacer": "manda el resumen por Telegram"}]}')
    e, corridos, avisos = _ejecutivo(tmp_path, [plan, '{"cumplido": true, "motivo": "listó"}',
                                                '{"cumplido": true, "motivo": "mandó"}'], 2)

    async def flujo():
        texto = await e.crear("revisa mis descargas y mándame un resumen")
        await asyncio.wait_for(e._tareas["e1"], 2)
        return texto

    texto = asyncio.run(flujo())
    assert "Encargo e1 en marcha, 2 pasos" in texto
    assert [o for _t, o in corridos] == ["encargo", "encargo"] and "paso 2 de 2" in corridos[1][0]
    assert "Pasos ya hechos" in corridos[1][0] and e.encargos[0]["estado"] == "terminado"
    assert avisos[-1][1] is True and "✅ terminado" in avisos[-1][0]
    assert json.loads((tmp_path / "encargos.json").read_text(encoding="utf-8"))[0]["actual"] == 2  # checkpoint


def test_encargo_que_falla_reintenta_pausa_y_se_retoma(tmp_path):
    plan = '{"pasos": [{"hacer": "borra los archivos temporales de Windows", "comprobar": "quedó vacío"}]}'
    no = '{"cumplido": false, "motivo": "quedaron archivos"}'
    e, corridos, _ = _ejecutivo(tmp_path, [plan, no, no, '{"cumplido": true, "motivo": "ok"}'], 1, origen="telegram")

    async def flujo():
        await e.crear("limpia los temporales")
        await asyncio.wait_for(e._tareas["e1"], 2)
        pausado = dict(e.encargos[0])
        respuesta = await e.controlar("e1", "seguir")
        await asyncio.wait_for(e._tareas["e1"], 2)
        return pausado, respuesta

    pausado, respuesta = asyncio.run(flujo())
    assert pausado["estado"] == "pausado" and "quedaron archivos" in pausado["motivo"]
    assert len(corridos) == 3 and "intento anterior" in corridos[1][0]  # 1 reintento con el motivo, luego pausa
    assert corridos[0][1] == "encargo-remoto"  # pedido por Telegram: sus pasos se aprueban allá
    assert "Sigo con el encargo e1" in respuesta and e.encargos[0]["estado"] == "terminado"
    reabierto = Ejecutivo(tmp_path / "encargos.json")
    assert reabierto.encargos[0]["estado"] == "terminado"


def test_un_plan_con_pasos_que_son_solo_nombres_de_herramientas_se_rehace(tmp_path):
    malo = '{"pasos": [{"hacer": "listar_carpeta"}, {"hacer": "powershell"}]}'
    bueno = '{"pasos": [{"hacer": "lista la carpeta descargas con tipo=pdf"}]}'
    e, corridos, _ = _ejecutivo(tmp_path, [malo, bueno, '{"cumplido": true, "motivo": "ok"}'], 1)

    async def flujo():
        texto = await e.crear("cuenta los PDF de descargas")
        await asyncio.wait_for(e._tareas["e1"], 2)
        return texto

    assert "1 pasos" in asyncio.run(flujo()) and "con tipo=pdf" in corridos[0][0]


def test_encargo_pregunta_en_vez_de_adivinar_y_no_se_anida(tmp_path):
    e, corridos, _ = _ejecutivo(tmp_path, ['{"pregunta": "¿A qué correo lo mando?"}'], 0)
    assert asyncio.run(e.crear("mándale el informe a mi jefe")) == "Antes de armar el plan necesito saber: ¿A qué correo lo mando?"
    anidado, _, _ = _ejecutivo(tmp_path, [], 0, origen="encargo")
    assert "no puede abrir otro encargo" in asyncio.run(anidado.crear("otro"))
    assert verificar_simple("Hecho", ["x() -> Error ejecutando x: nada"])[0] is False
    assert verificar_simple("Ok, no lo hice (no confirmaste).", [])[0] is False


def test_encargo_cortado_por_reinicio_queda_pausado(tmp_path):
    (tmp_path / "encargos.json").write_text(json.dumps([{"id": "e1", "objetivo": "x", "pasos": [], "estado": "en_curso",
                                                         "actual": 0, "inicio": 0, "motivo": ""}]), encoding="utf-8")
    e = Ejecutivo(tmp_path / "encargos.json")
    assert e.encargos[0]["estado"] == "pausado" and "reinició" in e.encargos[0]["motivo"]


# ---------- automatizaciones con pasos ----------


def test_automatizacion_borrador_simulacion_y_activacion(tmp_path):
    r, _ = _registro()
    carpeta = tmp_path / "Descargas"
    carpeta.mkdir()
    (carpeta / "factura.pdf").write_bytes(b"%PDF")
    salidas = iter(['{"cuando": "archivo", "donde": "' + str(carpeta).replace("\\", "/") + '", "filtro": "pdf", '
                    '"pasos": [{"herramienta": "mover", "args": {"origen": "{archivo}"}}]}',
                    '{"cuando": "archivo", "donde": "' + str(carpeta).replace("\\", "/") + '", "filtro": "pdf", '
                    '"nombre": "facturas", "pasos": [{"herramienta": "mover", "args": {"origen": "{archivo}", '
                    '"destino": "C:/Facturas"}}]}'])

    async def completar(_m):
        return next(salidas)

    rutinas = Rutinas(tmp_path / "rutinas.json", registro=r, completar=completar)
    texto = asyncio.run(rutinas.armar("cada factura PDF que llegue a descargas muévela a C:/Facturas"))
    assert "BORRADOR" in texto and "prueba la rutina 1" in texto  # el primer intento (sin destino) se corrigió solo
    assert rutinas._lista[0]["activa"] is False and rutinas.revisar(time.time() + 999) == []  # borrador: no actúa
    simulacion = rutinas.probar(1)
    assert "factura.pdf" in simulacion and "sin preguntar" in simulacion and "No se ejecutó nada" in simulacion
    assert "activa" in rutinas.activar(1) and rutinas._lista[0]["activa"]
    with pytest.raises(ValueError, match="no es una acción permitida"):
        rutinas.crear("archivo", "", str(carpeta), pasos=[{"herramienta": "crear_rutina", "args": {}}])
    assert rellenar(["{archivo}", "fijo", "{nada}"], {"archivo": "a.pdf"}) == ["a.pdf", "fijo", "{nada}"]


def test_los_pasos_de_una_automatizacion_corren_sin_cerebro_y_se_cortan_al_fallar():
    from axiom.nucleo.conversacion import ConversacionMixin

    r, _ = _registro()
    nucleo = SimpleNamespace(registro=r)
    rutina = {"pasos": [{"herramienta": "mover", "args": {"origen": "{archivo}", "destino": "C:/x"}},
                        {"herramienta": "falla", "args": {}}, {"herramienta": "mover", "args": {"origen": "b", "destino": "c"}}],
              "datos": {"archivo": "C:/d/factura.pdf"}}
    texto = asyncio.run(ConversacionMixin._pasos_de_rutina(nucleo, rutina))
    assert "Moví C:/d/factura.pdf a C:/x" in texto and "Me detuve en el paso 2" in texto and "3." not in texto


# ---------- laboratorio (git de verdad) ----------


@pytest.fixture
def repo(tmp_path):
    raiz = tmp_path / "proyecto"
    (raiz / "tests").mkdir(parents=True)
    (raiz / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n', encoding="utf-8")
    (raiz / "calc.py").write_text("def suma(a, b):\n    return a + b\n", encoding="utf-8")
    (raiz / "tests" / "test_calc.py").write_text("from calc import suma\n\ndef test_suma():\n    assert suma(2, 2) == 4\n",
                                                 encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", "main", str(raiz)], check=True)
    git(raiz, "add", "-A")
    git(raiz, "commit", "-q", "-m", "inicio")
    return raiz


class _Claude:
    def __init__(self):
        self.abiertos = []

    def abrir(self, carpeta, pedido, via="", extra=None):
        self.abiertos.append((carpeta, pedido, extra))
        return "Abrí Claude Code. Lo que mandes con /claude va a esta sesión."


def test_laboratorio_copia_aislada_pruebas_diff_e_integrar(tmp_path, repo):
    claude, avisos = _Claude(), []
    lab = Laboratorio(tmp_path / "labs.json", claude, lambda texto, botones: avisos.append((texto, botones)), repo)
    texto = lab.abrir("agrega resta")
    copia = Path(lab.labs[0]["ruta"])
    assert "lab1" in texto and copia.is_dir() and "COPIA AISLADA" in claude.abiertos[0][1]
    assert claude.abiertos[0][2] == ["--permission-mode", "acceptEdits"]
    (copia / "calc.py").write_text("def suma(a, b):\n    return a + b\n\ndef resta(a, b):\n    return a - b\n",
                                   encoding="utf-8")
    assert "resta" not in (repo / "calc.py").read_text(encoding="utf-8")  # la estable no se toca
    lab.observar("termino", SimpleNamespace(cwd=str(copia)))
    for _ in range(100):
        if lab.labs[0]["estado"] != "trabajando" and lab.labs[0]["estado"] != "probando":
            break
        time.sleep(0.2)
    assert lab.labs[0]["estado"] == "listo" and lab.labs[0]["pruebas_ok"] is True and lab.labs[0]["archivos"] == ["calc.py"]
    assert avisos and avisos[0][1][0][0][0] == "✅ Integrar"
    assert "+def resta" in lab.diff("lab1")
    assert "Integré" in lab.integrar("lab1") and "resta" in (repo / "calc.py").read_text(encoding="utf-8")
    assert not copia.exists() and lab.labs[0]["estado"] == "integrado"


def test_laboratorio_no_integra_si_fallan_las_pruebas_o_toca_lo_protegido(tmp_path, repo):
    lab = Laboratorio(tmp_path / "labs.json", _Claude(), None, repo)
    lab.abrir("rompe la suma")
    copia = Path(lab.labs[0]["ruta"])
    (copia / "calc.py").write_text("def suma(a, b):\n    return a - b\n", encoding="utf-8")
    (copia / ".env").write_text("CLAVE=1", encoding="utf-8")
    lab.revisar("lab1")
    info = lab.labs[0]
    assert info["pruebas_ok"] is False and ".env" in info["protegidos"]
    assert [b[0] for b in lab.botones(info)[0]] == ["📄 Diff", "🗑 Descartar"]  # sin «Integrar»
    assert "no lo integro" in lab.integrar("lab1")
    assert "Descarté" in lab.descartar("lab1") and not copia.exists()
    assert "a + b" in (repo / "calc.py").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="no es un repositorio git"):
        Laboratorio(tmp_path / "x.json", _Claude(), None, tmp_path).abrir("algo")


# ---------- panel ----------


def test_un_puerto_ocupado_por_otro_programa_se_detecta():
    from http.server import BaseHTTPRequestHandler

    from axiom.http_local import ServidorLocal

    with socket.socket() as otro:  # como wslrelay en 8766/8767
        otro.bind(("127.0.0.1", 0))
        otro.listen()
        with pytest.raises(OSError):
            ServidorLocal(("127.0.0.1", otro.getsockname()[1]), BaseHTTPRequestHandler)
        panel = Panel(Metricas(), puerto=otro.getsockname()[1])
        assert panel.iniciar() and panel.puerto != otro.getsockname()[1]  # el panel prueba el siguiente
        panel.detener()


def test_panel_de_solo_lectura_con_token():
    m = Metricas()
    for e in ({"tipo": "respuesta", "hora": time.time(), "cerebro": "gemini", "segundos": 2.0, "primera": 1.2},
              {"tipo": "respuesta", "hora": time.time(), "cerebro": "gemini", "segundos": 0.1, "rapido": True},
              {"tipo": "herramienta", "hora": time.time(), "id": "ab12cd34", "nombre": "volumen", "estado": "ok", "ms": 40},
              {"tipo": "audio", "hora": time.time(), "ms": 300}, {"tipo": "error", "hora": time.time(), "texto": "x falló"}):
        m(e)
    assert m.resumen()["primera_palabra_s"] == 1.2 and m.resumen()["orden_rapida_s"] == 0.1
    assert m.resumen()["transcribir_ms"] == 300 and m.resumen()["acciones_ok"] == 1
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    panel = Panel(m, lambda: {"encargos": "🧭 e1"}, puerto)
    assert panel.iniciar()
    try:
        with pytest.raises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(f"http://127.0.0.1:{puerto}/estado.json?token=malo", timeout=5)
        assert error.value.code == 403
        datos = json.load(urllib.request.urlopen(panel.url.replace("/?", "/estado.json?"), timeout=5))
        assert datos["encargos"] == "🧭 e1" and datos["acciones"][0]["id"] == "ab12cd34"
        assert "Panel de AXIOM" in urllib.request.urlopen(panel.url, timeout=5).read().decode("utf-8")
    finally:
        panel.detener()
