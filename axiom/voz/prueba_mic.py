"""Pruebas de micrófono en un proceso aparte (las usa la ventana Configuración).
Aparte porque PortAudio no ve los equipos que conectas después de abrirse (ej.
audífonos Bluetooth) y para no tocar el micrófono que AXIOM tiene abierto.

  python -m axiom.voz.prueba_mic lista                         -> JSON con los nombres
  python -m axiom.voz.prueba_mic nivel "<nombre>" [segundos]     -> líneas "nivel 0.0123"
  python -m axiom.voz.prueba_mic calibrar "<nombre>" [segundos]  -> "nivel ..." y al final "pico_min 0.21" (o "pico_min -")
Nombre vacío = el micrófono de Windows."""
import json
import sys

import numpy as np
import sounddevice as sd

from axiom.voz.microfono import microfonos, resolver
from axiom.voz.palmadas import SAMPLE_RATE, calibrar


def main(argv: list[str]) -> None:
    orden = argv[0]
    if orden == "lista":
        print(json.dumps(microfonos()))  # ASCII escapado: la tubería no siempre es UTF-8
        return
    nombre = argv[1] if len(argv) > 1 and argv[1] else None
    segundos = float(argv[2]) if len(argv) > 2 else 3
    trozo = SAMPLE_RATE // 10
    audio = []
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=trozo, device=resolver(nombre)) as s:
        for _ in range(int(segundos * 10)):
            x, _ = s.read(trozo)
            audio.append(x[:, 0].copy())
            print(f"nivel {np.sqrt(np.mean((x / 32768.0) ** 2)):.4f}", flush=True)
    if orden == "calibrar":
        sugerido, _ = calibrar(np.concatenate(audio))
        print(f"pico_min {sugerido or '-'}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
