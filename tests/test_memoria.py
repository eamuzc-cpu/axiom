import asyncio
from pathlib import Path

from axiom.app import Axiom
from axiom.boveda import Boveda
from axiom.memoria import Memoria

RAIZ = Path(__file__).resolve().parents[1]


def test_boveda_diario_busqueda_y_notas(tmp_path):
    (tmp_path / "Proyectos").mkdir()
    (tmp_path / "Proyectos" / "Logo farmacia.md").write_text("Ideas para el logo: cruz verde y tipografía redonda.", encoding="utf-8")
    (tmp_path / ".obsidian").mkdir()
    (tmp_path / ".obsidian" / "oculta.md").write_text("logo logo logo", encoding="utf-8")
    b = Boveda(tmp_path)

    b({"tipo": "pedido", "texto": "hazme un logo", "origen": "local"})
    b({"tipo": "respuesta", "texto": "Listo, propuse tres.", "cerebro": "claude"})
    diario = next((tmp_path / "AXIOM" / "diario").glob("*.md")).read_text(encoding="utf-8")
    assert "hazme un logo" in diario and "AXIOM · claude" in diario

    hallado = b.buscar_notas("logo farmacia")
    assert hallado.startswith("[[Proyectos/Logo farmacia]]")  # el título pesa más que el diario
    assert ".obsidian" not in hallado
    assert "cruz verde" in b.leer_nota("[[Logo farmacia]]")  # por nombre, sin carpeta, como Obsidian
    assert "fuera de la bóveda" in b.leer_nota("../../Windows/win")

    assert "[[AXIOM/notas/Compras]]" in b.anotar("Compras", "leche")
    b.anotar("Compras", "pan")
    nota = (tmp_path / "AXIOM" / "notas" / "Compras.md").read_text(encoding="utf-8")
    assert "leche" in nota and "pan" in nota  # agrega, no reemplaza


def test_recordar_tolera_signos(tmp_path):
    m = Memoria(tmp_path / "m.db")
    m({"tipo": "pedido", "texto": "¿Puedes diseñar el logo de la bodega?", "origen": "local"})
    m({"tipo": "respuesta", "texto": "Claro, aquí van ideas.", "cerebro": "gemini"})
    assert "logo de la bodega" in m.recordar("¿qué te pedí del logo?")
    assert "No encontré" in m.recordar("dinosaurios")


def test_contexto_compartido_al_cambiar_de_cerebro():
    app = Axiom(RAIZ, cerebro="local", con_voz=False)
    app.cfg["memoria"] = {}
    app._sesion = [("local", "me llamo Ana", "Hola Ana"), ("gemini", "¿y el clima?", "Soleado")]
    app._visto = {"local": 1, "gemini": 2}
    solo = app._con_contexto("gemini", "hola")  # gemini ya vio todo: solo personalidad, la hora y el pedido
    assert solo.startswith("[Personalidad: ") and "\n\n[Ahora: " in solo and solo.endswith("\n\nhola")
    assert "Contexto" not in solo
    con = app._con_contexto("local", "¿cómo me llamo?")
    assert "¿y el clima?" in con and "me llamo Ana" not in con  # solo lo que local no vio
    assert "me llamo Ana" in app._con_contexto("claude", "x")  # cerebro nuevo: recibe todo


def test_herramientas_de_memoria_registradas():
    app = Axiom(RAIZ, cerebro="local", con_voz=False)
    nombres = {s["function"]["name"] for s in app.registro.schemas_openai(["sistema"])}
    assert {"recordar", "programar_tarea", "anotar_gusto", "olvidar_gusto"} <= nombres  # núcleo siempre, también en el local
    assert "buscar_notas" not in nombres  # la bóveda solo si el cerebro la incluye
    asyncio.run(asyncio.sleep(0))
