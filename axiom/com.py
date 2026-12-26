"""COM de Windows (pycaw, volumen) hay que inicializarlo en CADA hilo. Las herramientas corren en hilos de un
pool (asyncio.to_thread): si le toca un hilo que no importó comtypes, falla con «No se ha llamado a CoInitialize»
(visto el 16/10 en la segunda llamada a multimedia/volumen)."""
import contextlib
import gc


@contextlib.contextmanager
def com_inicializado():
    import comtypes

    comtypes.CoInitialize()
    try:
        yield
    finally:
        gc.collect()  # suelta los objetos COM antes de cerrar COM en este hilo
        comtypes.CoUninitialize()
