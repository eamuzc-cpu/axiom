from axiom.bitacora import Bitacora, entradas


def test_registro_legible_con_errores_y_tracebacks(tmp_path):
    b = Bitacora(tmp_path / "registro.log", capturar_excepciones=False)
    b({"tipo": "pedido", "texto": "pon música", "origen": "local"})
    b({"tipo": "fase", "valor": "pensando"})  # ruido: no se registra
    b({"tipo": "herramienta", "nombre": "reproducir", "nivel": "vigilar", "args": {"busqueda": "x"}, "resultado": "Abrí x"})
    try:
        raise ValueError("explota")
    except ValueError as e:
        b.excepcion("la voz falló", type(e), e, e.__traceback__)
    b({"tipo": "respuesta", "texto": "listo", "cerebro": "local"})
    texto = (tmp_path / "registro.log").read_text(encoding="utf-8")
    # faulthandler escribe sin hora: se reconoce como caída
    texto += "Windows fatal exception: code 0xc0000409\n\nThread 0x0001 (most recent call first):\n  File \"x.py\", line 1 in f\n"
    lista = entradas(texto)
    assert [e for e, _t in lista] == [False, False, True, False, True]
    assert "PEDIDO" in lista[0][1] and "pensando" not in texto
    assert "Traceback" in lista[2][1] and "ValueError: explota" in lista[2][1]  # el traceback queda en su entrada
    assert lista[4][1].startswith("CAÍDA DEL PROCESO") and "x.py" in lista[4][1]
