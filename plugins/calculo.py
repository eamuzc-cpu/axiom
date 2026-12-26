"""Cuentas exactas para el cerebro. Los modelos se equivocan con porcentajes, sumas largas y conversiones, y lo dicen
muy seguros (idea de ultron-assistant: electron/calculator.ts y sandbox.ts, MIT). Usa la misma calculadora segura de
las órdenes rápidas (axiom/rapido.py): un árbol de Python con solo números y operaciones, nunca eval."""
from typing import Annotated

from axiom.herramientas import herramienta
from axiom.rapido import calcular as _calcular


@herramienta(riesgo="seguro")
def calcular(expresion: Annotated[str, "La cuenta con números y + - * / ** ( ) % y sqrt(), decimales con punto y sin separador de miles, ej. (1250*0.19)+1250"]) -> str:
    """Hace una cuenta exacta. Úsala SIEMPRE para porcentajes, sumas de varios números, divisiones, IVA o conversiones
    en vez de calcular de memoria."""
    try:
        resultado = _calcular(expresion)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError) as e:
        return f"No pude calcular «{expresion}»: {e}"
    texto = f"{resultado:.10f}".rstrip("0").rstrip(".") if resultado != int(resultado) else str(int(resultado))
    return f"{expresion} = {texto}"
