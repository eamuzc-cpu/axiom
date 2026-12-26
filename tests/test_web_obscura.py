"""leer_pagina recurre a obscura cuando la descarga simple trae poco texto o falla."""
from plugins import web


def _leer(monkeypatch, bajar, obscura):
    monkeypatch.setattr(web, "_bajar", bajar)
    monkeypatch.setattr(web, "_con_obscura", lambda url: obscura)
    return web.leer_pagina("https://ejemplo.cl")


def test_pagina_con_javascript_usa_obscura(monkeypatch):
    r = _leer(monkeypatch, lambda url: "<div id=app></div>", "Precio del dólar: 950 pesos")
    assert "950 pesos" in r


def test_descarga_bloqueada_usa_obscura(monkeypatch):
    def falla(url):
        raise OSError("403")
    assert "texto renderizado" in _leer(monkeypatch, falla, "texto renderizado")


def test_pagina_normal_no_llama_obscura(monkeypatch):
    monkeypatch.setattr(web, "_bajar", lambda url: "<p>" + "hola " * 100 + "</p>")
    monkeypatch.setattr(web, "_con_obscura", lambda url: (_ for _ in ()).throw(AssertionError("no debía usarse")))
    assert "hola" in web.leer_pagina("https://ejemplo.cl")
