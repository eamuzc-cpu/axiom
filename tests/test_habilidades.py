from pathlib import Path

from axiom.habilidades import Habilidades

RAIZ = Path(__file__).resolve().parents[1]


def test_habilidades_reales_cargan_y_se_leen():
    h = Habilidades(RAIZ / "skills")
    assert {"foto-producto", "resumen-del-dia", "cli-anything"} <= set(h.indice)
    assert "usar_habilidad" in h.catalogo()
    assert "1088" in h.usar_habilidad("foto-producto")
    assert "No existe" in h.usar_habilidad("inventada")


def test_coincidencia_determinista():
    h = Habilidades(RAIZ / "skills")
    assert h.coincidencia("Quiero una foto de producto de una taza") == "foto-producto"
    assert h.coincidencia("Hazme el resumen del día") == "resumen-del-dia"
    assert h.coincidencia("¿Qué hora es?") is None
    assert h.coincidencia("una foto de mi perro") is None  # falta "producto"


def test_skill_mal_formada_se_informa_y_no_rompe(tmp_path):
    (tmp_path / "rota").mkdir()
    (tmp_path / "rota" / "SKILL.md").write_text("sin frontmatter", encoding="utf-8")
    (tmp_path / "buena").mkdir()
    (tmp_path / "buena" / "SKILL.md").write_text("---\nname: buena\ndescription: sirve\nactivadores: [modo cine]\n---\nPasos.", encoding="utf-8")
    errores = []
    bus = type("B", (), {"emitir": lambda self, _t, **d: errores.append(d["texto"])})()
    h = Habilidades(tmp_path, bus)
    assert list(h.indice) == ["buena"] and len(errores) == 1
    assert h.coincidencia("ponte en modo cine") == "buena"
