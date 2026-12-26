"""Qué procesos lanzó AXIOM para trabajar: así «Salir» cierra lo suyo y no toca lo que abriste tú."""

_PROCESOS_DE_AXIOM = {"claude.exe", "node.exe", "llama-server.exe", "basalt.exe", "ffmpeg.exe", "powershell.exe", "cmd.exe",
                      "nvidia-smi.exe", "python.exe", "pythonw.exe", "conhost.exe"}


def es_de_axiom(proceso) -> bool:
    """Lo que AXIOM lanza para trabajar. El Chrome de «navegar» se reconoce por su perfil propio (data/navegador);
    el Chrome y los programas que abriste tú no se tocan."""
    nombre = proceso.name().lower()
    if nombre in _PROCESOS_DE_AXIOM or nombre.startswith("ffmpeg"):  # el de imageio: ffmpeg-win-x86_64-v7.1.exe
        return True
    if nombre == "chrome.exe":
        return any("navegador" in parte for parte in proceso.cmdline())
    return False
