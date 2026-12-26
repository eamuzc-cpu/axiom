"""¿Tomaste el ratón mientras AXIOM manejaba el PC? Entonces AXIOM para.

Idea de opensky (app/input-guard.js, MIT) y del modo Pilot de OpenUltron («mueve el ratón y para»): AXIOM anota
dónde dejó el puntero en cada clic. Si al paso siguiente el puntero está lejos de ahí (lo moviste tú), no sigue con
clics ni teclas y le dice al cerebro que te pregunte. Pasado un rato sin pasos, el ratón vuelve a ser solo tuyo."""
import math
import time

MARGEN_PX = 16  # lo que se tolera (una mano que tiembla en el escritorio)
VIGENCIA_S = 90  # pasos más separados que esto son pedidos distintos

_ultimo: dict = {"punto": None, "hora": 0.0}
AVISO = ("El usuario movió el ratón mientras yo manejaba el PC: tomó el control. No sigas con clics ni teclas; "
         "pregúntale si quiere que continúes.")


def _cursor() -> tuple[int, int]:
    import win32api

    return win32api.GetCursorPos()


def marcar(punto: tuple[int, int], ahora: float | None = None) -> None:
    """AXIOM dejó el puntero en este punto (después de un clic con el ratón)."""
    _ultimo["punto"], _ultimo["hora"] = tuple(punto), time.monotonic() if ahora is None else ahora


def tomado(ahora: float | None = None, cursor=None) -> bool:
    """True una sola vez cuando lo tomaste: después se olvida, para que tu siguiente pedido no quede trabado."""
    punto = _ultimo["punto"]
    ahora = time.monotonic() if ahora is None else ahora
    if punto is None or ahora - _ultimo["hora"] > VIGENCIA_S:
        return False
    try:
        actual = cursor() if cursor else _cursor()
    except Exception:  # noqa: BLE001 - sin escritorio (pruebas, sesión bloqueada): no se sabe, se sigue
        return False
    if math.dist(actual, punto) <= MARGEN_PX:
        return False
    _ultimo["punto"] = None
    return True


def olvidar() -> None:
    """Le respondiste a una confirmación (quizá con el ratón): ese movimiento no cuenta como tomar el control."""
    _ultimo["punto"] = None
