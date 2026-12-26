"""Registro para depurar: logs/registro.log, legible por personas (y por Claude cuando algo falla).
Lo muestra la pestaña Registro de la ventana Configuración.

- Una línea por evento del bus (pedido, transcripción, herramienta, respuesta, estado, error).
- Excepciones sin atrapar de cualquier hilo, con el traceback completo. Con un sys.excepthook
  propio, PyQt6 deja de abortar el proceso ante un error en un slot (por defecto llama a qFatal).
- Caídas nativas (faulthandler): dónde estaba cada hilo en el momento de morir."""
import faulthandler
import re
import sys
import threading
import traceback
from datetime import datetime
from pathlib import Path

MAX_BYTES = 2_000_000  # al pasarlo, el anterior queda en registro.log.1
INICIO = re.compile(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ")
_CAIDA = ("Fatal Python error", "Windows fatal exception", "Current thread", "Thread 0x")
_NIVEL = {"pedido": "PEDIDO", "transcripcion": "OÍDO", "herramienta": "HERRAMIENTA", "respuesta": "RESPUESTA",
          "estado": "ESTADO", "error": "ERROR", "cerebro": "CEREBRO", "confirmar": "CONFIRMAR",
          "microfono": "MICRÓFONO", "palmadas": "PALMADAS", "permisos": "PERMISOS"}


class Bitacora:
    def __init__(self, ruta: Path, capturar_excepciones: bool = True):
        ruta.parent.mkdir(parents=True, exist_ok=True)
        if ruta.exists() and ruta.stat().st_size > MAX_BYTES:
            ruta.replace(ruta.with_name(ruta.name + ".1"))
        self.ruta = ruta
        self._archivo = open(ruta, "a", encoding="utf-8", buffering=1)
        self._candado = threading.Lock()
        if capturar_excepciones:
            faulthandler.enable(self._archivo, all_threads=True)
            sys.excepthook = lambda t, v, tb: self.excepcion("error sin atrapar", t, v, tb)
            threading.excepthook = lambda a: self.excepcion(
                f"error en el hilo «{a.thread.name if a.thread else '?'}»", a.exc_type, a.exc_value, a.exc_traceback)

    def escribir(self, nivel: str, texto: str) -> None:
        with self._candado:
            self._archivo.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {nivel:<11} {texto}\n")

    def excepcion(self, donde: str, tipo, valor, tb) -> None:
        detalle = "".join(traceback.format_exception(tipo, valor, tb)).rstrip()
        self.escribir("ERROR", f"{donde}: {tipo.__name__}: {valor}\n{detalle}")

    def __call__(self, e: dict) -> None:
        """Oyente del bus."""
        nivel = _NIVEL.get(e["tipo"])
        if nivel is None:
            return  # fase, costo, uso: ruido para depurar
        t = e["tipo"]
        if t == "herramienta":
            marca = " (botón)" if e.get("via") == "boton" else ""
            traza = f" #{e['id']} {e['ms']} ms" if "id" in e and "ms" in e else ""
            texto = (f"{e['nombre']}{marca} [{e.get('nivel', '')}]{traza} {e.get('args', '')} → "
                     f"{str(e.get('resultado', ''))[:300]}")
        elif t == "pedido":
            texto = f"[{e.get('origen', 'local')}] {e['texto']}"
        elif t == "respuesta":
            texto = f"({e.get('cerebro', '?')}) {e['texto'][:400]}"
        elif t == "transcripcion":
            texto = f"«{e['texto']}»" if e["texto"] else "(no entendí nada)"
        elif t == "cerebro":
            texto = e["nombre"]
        elif t == "microfono":
            texto = "en pausa" if e["pausado"] else "activo"
        elif t == "palmadas":
            texto = "palabra «AXIOM»" if e.get("por") == "palabra" else "doble palmada"
        elif t == "permisos":
            texto = f"modo {e['modo']}"
        else:
            texto = e.get("texto") or e.get("valor") or ""
        self.escribir(nivel, texto.replace("\n", " ⏎ ") if t != "error" else texto)


def entradas(texto: str) -> list[tuple[bool, str]]:
    """Separa el registro en entradas (línea con hora + sus líneas de traceback). (es_error, texto)."""
    salida: list[tuple[bool, str]] = []
    for linea in texto.splitlines():
        if INICIO.match(linea):
            salida.append((linea[20:].startswith("ERROR"), linea))
        elif linea.startswith(_CAIDA) and not (salida and salida[-1][1].startswith("CAÍDA")):
            salida.append((True, "CAÍDA DEL PROCESO\n" + linea))  # faulthandler escribe sin hora
        elif salida:
            salida[-1] = (salida[-1][0], salida[-1][1] + "\n" + linea)
        elif linea.strip():
            salida.append((False, linea))
    return salida
