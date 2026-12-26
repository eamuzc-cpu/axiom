import asyncio
import json
import time

from axiom import modelos
from axiom.centinela import Centinela


def test_modos_de_permisos():
    preguntas = []

    async def confirmar(detalle, _resumen):
        preguntas.append(detalle)
        return True

    c = Centinela({}, confirmar)
    autorizar = lambda nivel, origen="local": asyncio.run(c.autorizar(nivel, "borrar(x)", "borrar", origen))[0]  # noqa: E731
    assert autorizar("preguntar") and len(preguntas) == 1  # consulta: pregunta
    c.modo = "automatico"
    assert autorizar("preguntar") and autorizar("preguntar", "programado") and len(preguntas) == 1  # sin preguntar
    assert not autorizar("preguntar", "telegram")  # a distancia nunca
    assert not autorizar("bloquear")  # lo peligroso sigue bloqueado
    c.modo = "restringido"
    assert not autorizar("preguntar") and autorizar("vigilar") and autorizar("seguro") and len(preguntas) == 1


def test_modelos_de_gemini_para_cerebro_y_otros_usos():
    lista = [{"id": i, "metodos": m} for i, m in (
        ("gemini-3.1-flash-lite", ["generateContent", "createCachedContent"]),
        ("gemini-3-flash-preview", ["generateContent", "createCachedContent"]),
        ("gemini-3.1-pro-preview", ["generateContent", "createCachedContent"]),
        ("gemini-2.5-flash", ["generateContent", "createCachedContent"]),  # listado, pero 404 para cuentas nuevas
        ("gemini-3.1-flash-image", ["generateContent"]),
        ("gemini-robotics-er-2-preview", ["generateContent", "createCachedContent"]),
        ("veo-3.1-generate-preview", ["predictLongRunning"]),
    )]
    cerebros = sorted((m["id"] for m in lista if modelos.sirve_de_cerebro(m)), key=modelos.orden)
    assert cerebros == ["gemini-3.1-flash-lite", "gemini-3-flash-preview", "gemini-3.1-pro-preview"]  # estable y rápido primero
    otros = modelos.otros_por_uso(lista)
    assert "gemini-3.1-flash-image" in otros["Imágenes (Nano Banana): crear y editar fotos"]
    assert "veo-3.1-generate-preview" in otros["Video (Veo): generar clips de video"]
    assert not any("gemini-2.5-flash" in ids for ids in otros.values())
    assert "5 pedidos por minuto" in modelos.para_que("gemini-3-flash-preview")[1]


def test_uso_por_modelo(tmp_path):
    ahora = time.time()
    eventos = [{"tipo": "respuesta", "cerebro": "gemini", "modelo": "gemini-3.1-flash-lite", "hora": ahora},
               {"tipo": "respuesta", "cerebro": "gemini", "hora": ahora},
               {"tipo": "respuesta", "cerebro": "claude", "modelo": "sonnet", "hora": ahora},
               {"tipo": "costo", "cerebro": "claude", "usd": 0.25, "hora": ahora},
               {"tipo": "respuesta", "cerebro": "gemini", "modelo": "viejo", "hora": ahora - 40 * 86400}]
    registro = tmp_path / "axiom.jsonl"
    registro.write_text("\n".join(json.dumps(e) for e in eventos) + "\nbasura\n", encoding="utf-8")
    assert modelos.uso_por_modelo(registro, "gemini") == ({"gemini-3.1-flash-lite": 1, "sin dato de modelo": 1}, 0.0)
    assert modelos.uso_por_modelo(registro, "claude") == ({"sonnet": 1}, 0.25)
    assert modelos.uso_por_modelo(registro, None)[0] == {"gemini": 2, "claude": 1}
