"""Botones rápidos del chat. Cada uno llama UNA herramienta que ya existe, por el mismo Centinela que
si se lo pidieras por voz, pero sin gastar una llamada al cerebro (más rápido, y anda aunque Google esté
saturado). Sin Qt: se prueba contra las herramientas reales (tests/test_acciones.py).

Se eligen en Configuración > General > Botones rápidos (hud.acciones)."""
from dataclasses import dataclass, field

from axiom.herramientas import NO_EJECUTADA


@dataclass(frozen=True)
class Accion:
    glifo: str  # Segoe MDL2 Assets
    titulo: str  # nombre corto (Configuración)
    ayuda: str  # globito del botón
    herramienta: str | None  # None = abre un menú (los modos)
    args: dict = field(default_factory=dict)
    sin_ventanas: bool = False  # esconde AXIOM un instante: la captura no debe salir con el chat encima


ACCIONES = {
    "captura": Accion("", "Captura", "Captura de pantalla (se guarda en Documentos/AXIOM/Capturas y se abre)", "captura",
                      sin_ventanas=True),
    "silenciar": Accion("", "Silenciar", "Silenciar o activar el sonido del PC", "multimedia", {"accion": "silenciar"}),
    "musica": Accion("", "Pausa / seguir", "Pausar o seguir la música o el video", "multimedia", {"accion": "pausa"}),
    "anterior": Accion("", "Anterior", "Canción anterior", "multimedia", {"accion": "anterior"}),
    "siguiente": Accion("", "Siguiente", "Canción siguiente", "multimedia", {"accion": "siguiente"}),
    "modos": Accion("", "Modos", "Modos: abre de una vez tus apps de trabajo, descanso…", None),
    "bloquear": Accion("", "Bloquear PC", "Bloquear el PC", "energia", {"accion": "bloquear"}),
    "respaldar": Accion("", "Respaldar", "Respaldar AXIOM (código, claves y ajustes)", "respaldar"),
}
POR_DEFECTO = ["captura", "silenciar", "musica", "modos", "bloquear"]
MENSAJES_DE_ERROR = ("Error", NO_EJECUTADA, "Herramienta desconocida", "Argumentos", "No pude", "No hay", "No existe",
                     "Aún no tienes")


def es_error(texto: str) -> bool:
    return texto.startswith(MENSAJES_DE_ERROR)
