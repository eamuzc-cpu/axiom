"""Puente entre los dos hilos del HUD: el núcleo (asyncio, otro hilo) y Qt (hilo principal).

núcleo -> HUD: los eventos del bus se re-emiten como señales Qt (son seguras entre hilos).
HUD -> núcleo: `en_nucleo` y `llamar` mandan funciones o corrutinas al bucle de asyncio."""
import asyncio
import threading

from PyQt6.QtCore import QObject, pyqtSignal


class Puente(QObject):
    evento = pyqtSignal(dict)
    terminado = pyqtSignal()
    atajo = pyqtSignal()
    mostrar = pyqtSignal()
    hablar = pyqtSignal()
    esc = pyqtSignal()  # Esc global mientras están los widgets de la bienvenida: los cierra todos
    leer = pyqtSignal()  # atajo de leer en voz alta lo seleccionado
    dictar = pyqtSignal()  # atajo de dictar al cursor
    datos = pyqtSignal(str, object)
    accion_lista = pyqtSignal(str, str)  # (botón, texto que devolvió la herramienta): vuelve al hilo de Qt


def llamar(app, corrutina) -> None:
    """Manda una corrutina al núcleo. Si todavía está arrancando, se descarta sin dejar avisos huérfanos."""
    if app.bucle:
        asyncio.run_coroutine_threadsafe(corrutina, app.bucle)
    else:
        corrutina.close()


def en_nucleo(app, funcion, *args) -> None:
    """Llama una función del núcleo en su hilo (sin esperar el resultado)."""
    if app.bucle:
        app.bucle.call_soon_threadsafe(funcion, *args)


def iniciar_nucleo(app, al_terminar) -> None:
    """Corre AXIOM en un hilo propio; al terminar, avisa al HUD con `al_terminar()`."""
    def correr():
        try:
            asyncio.run(app.correr(teclado=False))
        finally:
            al_terminar()

    threading.Thread(target=correr, daemon=True, name="nucleo").start()
