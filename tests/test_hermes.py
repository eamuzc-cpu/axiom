"""Lo de Hermes Agent (NousResearch/hermes-agent) en AXIOM: habilidades en categorías con archivos de apoyo y
filtro de plataforma, gestionar_habilidad (skill_manage) y el bucle de aprendizaje, subagentes en paralelo
(delegate_task), lista de tareas (todo_list), plugins generales de Hermes (register(ctx)) y el instalador de sus
habilidades opcionales. Sin red ni modelos de verdad."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from axiom import aprendizaje
from axiom.habilidades import Habilidades
from axiom.herramientas import NO_EJECUTADA, Registro, herramienta

RAIZ = Path(__file__).resolve().parents[1]


def _skill(carpeta: Path, nombre: str, descripcion: str = "Sirve para algo.", extra: str = "", cuerpo: str = "Pasos.") -> Path:
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "SKILL.md").write_text(f"---\nname: {nombre}\ndescription: {descripcion}\n{extra}---\n{cuerpo}",
                                      encoding="utf-8")
    return carpeta


# ---------- habilidades al estilo Hermes ----------

def test_las_habilidades_de_hermes_vienen_en_categorias_y_solo_las_de_windows(tmp_path):
    _skill(tmp_path / "propia", "propia")
    arxiv = _skill(tmp_path / "hermes" / "research" / "arxiv", "arxiv", extra="platforms: [linux, macos, windows]\n")
    (arxiv / "references").mkdir()
    (arxiv / "references" / "api.md").write_text("La API de arXiv.", encoding="utf-8")
    _skill(tmp_path / "hermes" / "apple" / "notes", "apple-notes", extra="platforms: [macos]\n")
    h = Habilidades(tmp_path)
    assert set(h.indice) == {"propia", "arxiv"}  # la de macOS no carga en Windows
    assert h.categorias["arxiv"] == "research" and "research:\n- arxiv" in h.catalogo()
    assert "web_extract → leer_pagina" in h.catalogo()  # cómo se llaman aquí las herramientas de Hermes
    assert "references/api.md" in h.usar_habilidad("arxiv")
    assert h.usar_habilidad("arxiv", "references/api.md") == "La API de arXiv."
    assert "no es un archivo" in h.usar_habilidad("arxiv", "../../propia/SKILL.md")  # nunca fuera de su carpeta
    assert h.coincidencia("busca en arxiv papers de visión") is None  # las de Hermes las elige el cerebro
    assert h.coincidencia("usa la propia") == "propia"


def test_las_33_habilidades_de_hermes_copiadas_cargan():
    h = Habilidades(RAIZ / "skills")
    de_hermes = [n for n, (_d, r) in h.indice.items() if "hermes" in r.parts]
    assert len(de_hermes) >= 30 and {"arxiv", "github", "pdf", "maps", "obsidian"} <= set(de_hermes)
    assert "apple-notes" not in h.indice and "hermes-agent" not in h.indice  # de macOS / del interior de Hermes
    assert (RAIZ / "skills" / "hermes" / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")


def test_axiom_crea_y_mejora_sus_propias_habilidades_y_no_toca_las_otras(tmp_path):
    _skill(tmp_path / "hermes" / "research" / "arxiv", "arxiv")
    h = Habilidades(tmp_path)
    assert h.gestionar_habilidad("crear", "ordenar-fotos", "Ordenar fotos por fecha en carpetas.",
                                 "## Pasos\n1. listar_carpeta\n2. mover") == "Aprendí la habilidad «ordenar-fotos»: Ordenar fotos por fecha en carpetas."
    assert "ordenar-fotos" in h.aprendidas and "(aprendida)" in h.listar_habilidades()
    assert h.gestionar_habilidad("parchar", "ordenar-fotos", buscar="2. mover", reemplazo="2. mover con escribir_archivo")
    assert "mover con escribir_archivo" in h.usar_habilidad("ordenar-fotos")
    assert h.gestionar_habilidad("escribir_archivo", "ordenar-fotos", archivo="references/notas.md", contenido="ok")
    assert h.usar_habilidad("ordenar-fotos", "references/notas.md") == "ok"
    with pytest.raises(ValueError, match="ruta dentro"):
        h.gestionar_habilidad("escribir_archivo", "ordenar-fotos", archivo="../../fuera.md", contenido="x")
    with pytest.raises(ValueError, match="no es una habilidad aprendida"):
        h.gestionar_habilidad("reescribir", "arxiv", contenido="otra cosa")  # las de Hermes no se tocan
    with pytest.raises(ValueError, match="Ya existe"):
        h.gestionar_habilidad("crear", "ordenar-fotos", "Otra.", "x")
    with pytest.raises(ValueError, match="nombre"):
        h.gestionar_habilidad("crear", "Con Espacios", "x", "y")
    assert "Archivé" in h.gestionar_habilidad("archivar", "ordenar-fotos")
    assert "ordenar-fotos" not in h.indice and list((tmp_path / "aprendidas" / ".archivo").iterdir())  # nunca se borra


def test_tras_un_pedido_de_varios_pasos_aprende_una_habilidad(tmp_path, monkeypatch):
    h = Habilidades(tmp_path)
    avisos = []
    respuesta = {"guardar": True, "nombre": "informe-de-descargas", "descripcion": "Armar un informe de lo bajado hoy.",
                 "contenido": "## Pasos\n1. listar_carpeta descargas\n2. crear_word"}

    async def completar(mensajes, **_k):
        completar.visto = mensajes[1]["content"]
        return json.dumps(respuesta)
    monkeypatch.setattr(aprendizaje.modelo_rapido, "completar", completar)
    yo = aprendizaje.Aprendiz(h, SimpleNamespace(emitir=lambda tipo, **d: avisos.append(d)))
    pasos = [f"herramienta_{i}(...) -> ok" for i in range(5)]
    assert asyncio.run(yo.revisar("haz un informe de descargas", pasos[:3], "listo")) is None  # muy corto
    assert asyncio.run(yo.revisar("haz un informe", pasos, "listo", origen="rutina:archivo")) is None  # texto de afuera
    texto = asyncio.run(yo.revisar("haz un informe de descargas", pasos, "Listo, quedó en Documentos."))
    assert texto.startswith("Aprendí la habilidad «informe-de-descargas»") and "informe-de-descargas" in h.aprendidas
    assert "herramienta_4" in completar.visto and avisos[0]["titulo"] == "AXIOM aprendió"
    respuesta["guardar"] = False
    assert asyncio.run(yo.revisar("otro pedido largo", pasos, "ok")) is None


# ---------- subagentes y lista de tareas ----------

def _registro():
    async def autorizar(nivel, *a, **k):
        autorizar.niveles.append(nivel)
        return True, ""
    autorizar.niveles = []
    registro = Registro(SimpleNamespace(autorizar=autorizar))

    @herramienta(riesgo="seguro")
    def leer(ruta: str) -> str:
        """Lee."""
        return f"contenido de {ruta}"

    @herramienta(riesgo="preguntar")
    def borrar(ruta: str) -> str:
        """Borra."""
        return f"borré {ruta}"
    registro.agregar(leer)
    registro.agregar(borrar)
    return registro, autorizar


def test_los_subagentes_trabajan_a_la_vez_con_herramientas_de_lectura(tmp_path):
    from axiom.subagentes import Subagentes

    registro, _ = _registro()
    vistos = []

    class _Cerebro:
        def __init__(self, prompt, acotado):
            vistos.append(set(acotado.herramientas))
            self.acotado = acotado

        async def responder(self, tarea):
            if "falla" in tarea:
                raise RuntimeError("sin cuota")
            await asyncio.sleep(0.05)
            return await self.acotado.ejecutar("leer", {"ruta": tarea}) + " · " + await self.acotado.ejecutar("borrar", {"ruta": "x"})

    subagentes = Subagentes(_Cerebro, registro, tmp_path)
    inicio = asyncio.get_event_loop_policy().new_event_loop()
    resultado = inicio.run_until_complete(subagentes.delegar_tareas("- carpeta A\n- carpeta B\n- esta falla"))
    assert vistos == [{"leer"}] * 3  # solo lectura; un subagente tampoco delega
    assert "## 1. carpeta A\ncontenido de carpeta A · Herramienta no disponible para el subagente: borrar" in resultado
    assert "## 3. esta falla\n(no terminó: RuntimeError: sin cuota)" in resultado
    assert subagentes.permitidas("todas") == {"leer", "borrar"}


def test_la_lista_de_tareas_se_escribe_entera_y_se_retoma(tmp_path):
    from axiom.subagentes import Subagentes

    subagentes = Subagentes(lambda *a: None, _registro()[0], tmp_path)
    assert subagentes.lista_de_tareas() == "La lista de tareas está vacía."
    texto = subagentes.lista_de_tareas("[x] bajar los datos\n[>] limpiar la tabla\narmar el gráfico")
    assert texto.startswith("Lista de tareas (1 de 3 hechas)") and "▶ 2. limpiar la tabla" in texto and "⬜ 3. armar el gráfico" in texto
    assert Subagentes(lambda *a: None, _registro()[0], tmp_path).lista_de_tareas() == texto  # sobrevive al reinicio


# ---------- plugins de Hermes ----------

PLUGIN = '''
from hermes_constants import get_hermes_home  # como disk-cleanup: lo da compat_hermes
from . import ayudante  # import relativo dentro del plugin

CASA = get_hermes_home()

def _clima(args, **kwargs):
    return {"ciudad": args["ciudad"], "temperatura": ayudante.TEMPERATURA}

def _antes(tool_name, args, **kwargs):
    if tool_name == "borrar":
        return {"action": "block", "message": "el plugin no deja borrar"}
    if tool_name == "leer" and args.get("ruta") == "secreto":
        return {"action": "approve"}

def _despues(tool_name, args, result, **kwargs):
    VISTOS.append((tool_name, result))

VISTOS = []

def register(ctx):
    ctx.register_tool("clima_hermes", "demo", {"name": "clima_hermes", "description": "Clima de una ciudad.",
                      "parameters": {"type": "object", "properties": {"ciudad": {"type": "string"}},
                                     "required": ["ciudad"]}}, _clima)
    ctx.register_tool("sin_clave", "demo", {"name": "sin_clave", "parameters": {}}, _clima, requires_env=["NO_EXISTE_XYZ"])
    ctx.register_hook("pre_tool_call", _antes)
    ctx.register_hook("post_tool_call", _despues)
    ctx.register_command("hola", lambda raw: f"hola {raw}", description="Saluda.")
'''


def test_un_plugin_general_de_hermes_carga_y_funciona_en_axiom(tmp_path):
    from axiom.plugins_hermes import PluginsHermes

    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "plugin.yaml").write_text("name: demo\nversion: 1.0.0\naxiom_riesgo: seguro\n", encoding="utf-8")
    (tmp_path / "demo" / "__init__.py").write_text(PLUGIN, encoding="utf-8")
    (tmp_path / "demo" / "ayudante.py").write_text("TEMPERATURA = 21\n", encoding="utf-8")
    (tmp_path / "plataforma").mkdir()  # pide algo del interior de Hermes: no carga, avisa
    (tmp_path / "plataforma" / "__init__.py").write_text("def register(ctx):\n    ctx.register_platform('irc')\n",
                                                         encoding="utf-8")
    registro, autorizar = _registro()
    errores = []
    plugins = PluginsHermes(tmp_path, registro, SimpleNamespace(emitir=lambda tipo, **d: errores.append(d["texto"])))
    assert plugins.cargar() == ["demo"] and "register_platform" in errores[0]
    assert "sin_clave" not in registro.herramientas  # sin su variable de entorno, como en Hermes
    assert registro.herramientas["clima_hermes"].plugin == "hermes:demo"
    assert json.loads(asyncio.run(registro.ejecutar("clima_hermes", {"ciudad": "Santiago"}))) == {"ciudad": "Santiago", "temperatura": 21}
    assert asyncio.run(registro.ejecutar("borrar", {"ruta": "x"})) == f"{NO_EJECUTADA}: el plugin no deja borrar."
    autorizar.niveles.clear()
    asyncio.run(registro.ejecutar("leer", {"ruta": "secreto"}))
    assert autorizar.niveles == ["preguntar"]  # «approve»: lo apruebas tú
    import sys
    assert sys.modules["hermes_plugins.demo"].CASA.name == "hermes_home"
    vistos = sys.modules["hermes_plugins.demo"].VISTOS
    assert vistos[0][0] == "clima_hermes" and vistos[-1] == ("leer", "contenido de secreto")
    assert asyncio.run(plugins.comando_hermes("/hola", "mundo")) == "hola mundo"
    assert "Disponibles: hola (Saluda.)" in asyncio.run(plugins.comando_hermes("chao"))


def test_un_gancho_que_falla_no_tumba_la_herramienta():
    registro, _ = _registro()
    errores = []
    registro.bus = SimpleNamespace(emitir=lambda tipo, **d: errores.append(d.get("texto")))
    registro.ganchos["pre_tool_call"] = [lambda **k: 1 / 0]
    assert asyncio.run(registro.ejecutar("leer", {"ruta": "a"})) == "contenido de a"
    assert any("gancho de plugin falló" in (e or "") for e in errores)


# ---------- instalar habilidades opcionales de Hermes ----------

def test_instala_una_habilidad_opcional_de_hermes_fijada_al_commit(tmp_path):
    from axiom import hermes_hub

    skill = "---\nname: stocks\ndescription: Stock quotes via Yahoo.\nplatforms: [linux, macos, windows]\n---\nUsa scripts/quote.py"
    mac = "---\nname: findmy\ndescription: Track devices.\nplatforms: [macos]\n---\nx"
    arbol = {"tree": [{"type": "blob", "path": p} for p in (
        "optional-skills/finance/stocks/SKILL.md", "optional-skills/finance/stocks/scripts/quote.py",
        "optional-skills/finance/stocks/tests/test_x.py", "skills/apple/findmy/SKILL.md", "README.md")]}
    bajados = []

    def bajar(url, espera=30):
        bajados.append(url)
        if "git/trees" in url:
            return json.dumps(arbol).encode()
        assert hermes_hub.COMMIT in url  # nunca lo que haya hoy en main
        ruta = url.split(hermes_hub.COMMIT + "/", 1)[1]
        return {"optional-skills/finance/stocks/SKILL.md": skill, "optional-skills/finance/stocks/scripts/quote.py": "print(1)",
                "skills/apple/findmy/SKILL.md": mac}[ruta].encode()

    h = Habilidades(tmp_path)
    hub = hermes_hub.HubHermes(h, tmp_path / "arbol.json", bajar)
    assert "findmy" in hub.instalar_habilidad_hermes() and "stocks" in hub.instalar_habilidad_hermes()
    assert hub.instalar_habilidad_hermes("stocks") == "Instalé «stocks» de Hermes (2 archivos): Stock quotes via Yahoo."
    assert (tmp_path / "hermes" / "finance" / "stocks" / "scripts" / "quote.py").exists() and "stocks" in h.indice
    assert not any("tests" in u for u in bajados)  # sus pruebas no se bajan
    assert "solo para macos" in hub.instalar_habilidad_hermes("findmy")
    assert "¿Será stocks?" in hub.instalar_habilidad_hermes("stock")
    assert sum("git/trees" in u for u in bajados) == 1  # el árbol se pide una vez y queda guardado
