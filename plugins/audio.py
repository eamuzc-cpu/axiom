"""Cambiar el parlante o el micrófono predeterminado de Windows por voz («pasa el sonido a los audífonos»)."""
from typing import Annotated

from axiom.apps import plano
from axiom.com import com_inicializado
from axiom.herramientas import herramienta

# Cómo se dice y cómo suele llamarlo Windows (en español o en inglés, según el controlador): una palabra del grupo en
# lo pedido elige el dispositivo que tenga otra del mismo grupo.
_GRUPOS = (("auricular", "audifono", "headphone", "headset", "casco"),
           ("altavoc", "parlante", "speaker", "bocina"),
           ("hdmi", "nvidia output", "display", "tele", "tv", "monitor"),
           ("webcam", "camera", "camara"))


def elegir_dispositivo(nombres: list[str], buscado: str) -> str | None:
    """El nombre que calza con lo pedido: por parte del nombre («sleve») o por cómo se dice («audífonos»)."""
    q = plano(buscado).removeprefix("los ").removeprefix("las ").removeprefix("el ").removeprefix("la ").strip()
    for nombre in nombres:
        if q and q in plano(nombre):
            return nombre
    claves = next((g for g in _GRUPOS if any(p in q for p in g)), ())
    return next((n for n in nombres if any(c in plano(n) for c in claves)), None)


@herramienta(riesgo="seguro")
def cambiar_dispositivo_audio(dispositivo: Annotated[str, "Parte del nombre o «audífonos», «parlantes», «tele»; "
                                                         "vacío = listar los que hay"] = "",
                              tipo: Annotated[str, "salida (parlante/audífonos) o entrada (micrófono)"] = "salida") -> str:
    """Cambia el dispositivo de sonido predeterminado de Windows (por dónde suena o qué micrófono usa) o lista los
    conectados."""
    import warnings

    from pycaw.constants import AudioDeviceState, ERole
    from pycaw.utils import AudioUtilities

    if tipo not in ("salida", "entrada"):
        return "tipo debe ser salida o entrada."
    flujo = "Render" if tipo == "salida" else "Capture"

    def trabajo() -> str:  # aparte: sus objetos COM se sueltan antes de cerrar COM
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            conectados = {d.FriendlyName: d.id for d in AudioUtilities.GetAllDevices()
                          if d.state == AudioDeviceState.Active and flujo in str(AudioUtilities.GetEndpointDataFlow(d.id))}
        if not conectados:
            return f"No hay dispositivos de {tipo} conectados."
        if not dispositivo.strip():
            return f"De {tipo} hay: " + "; ".join(conectados) + "."
        nombre = elegir_dispositivo(list(conectados), dispositivo)
        if nombre is None:
            return f"No encontré «{dispositivo}». De {tipo} hay: " + "; ".join(conectados) + "."
        AudioUtilities.SetDefaultDevice(conectados[nombre], roles=[ERole.eConsole, ERole.eMultimedia, ERole.eCommunications])
        return f"Listo: {'el sonido sale por' if tipo == 'salida' else 'el micrófono ahora es'} {nombre}."

    with com_inicializado():
        return trabajo()
