import pytest

from axiom import carpetas, gpu_comfy


@pytest.fixture(autouse=True)
def carpetas_de_prueba(tmp_path):
    """Ninguna prueba escribe en el Documentos/AXIOM real: cada una tiene su carpeta de AXIOM temporal."""
    carpetas.configurar(str(tmp_path / "AXIOM"))
    yield tmp_path / "AXIOM"
    carpetas.configurar()


@pytest.fixture(autouse=True)
def comfyui_cerrado(monkeypatch):
    """Las reglas de GPU (axiom/gpu_comfy.py) no dependen de si el ComfyUI real está abierto mientras corren las
    pruebas (visto: con ComfyUI abierto, el respaldo al modelo local se saltaba). Ni callbacks de otras pruebas."""
    monkeypatch.setattr(gpu_comfy, "abierto", lambda *a, **k: False)
    monkeypatch.setattr(gpu_comfy, "_al_usar", [])
    monkeypatch.setattr(gpu_comfy, "_al_cerrar", [])
    monkeypatch.setitem(gpu_comfy.estado, "abierto_por_axiom", False)
    monkeypatch.setitem(gpu_comfy.estado, "guardia", False)
