"""Flujo de eventos: el núcleo emite, los clientes (consola, log, memoria,
HUD, Telegram) escuchan. Ningún cliente conoce a otro.

Tipos de evento: estado, palmadas, transcripcion, pedido, herramienta,
confirmar, respuesta, cerebro, error."""
import json
import time
from pathlib import Path


class Bus:
    def __init__(self):
        self._oyentes = []

    def suscribir(self, oyente) -> None:
        self._oyentes.append(oyente)

    def emitir(self, tipo: str, **datos) -> None:
        evento = {"tipo": tipo, "hora": time.time(), **datos}
        for oyente in self._oyentes:
            try:
                oyente(evento)
            except Exception as e:  # un cliente roto no debe tumbar al asistente
                print(f"[bus] oyente falló con {tipo}: {e}")


def log_jsonl(ruta: Path):
    """Oyente que guarda cada evento como una línea JSON (observable desde el día 1)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)

    def oyente(evento: dict) -> None:
        if evento["tipo"] == "delta":  # la respuesta en vivo, trozo a trozo: ya queda entera en «respuesta»
            return
        with open(ruta, "a", encoding="utf-8") as f:
            f.write(json.dumps(evento, ensure_ascii=False, default=str) + "\n")

    return oyente
