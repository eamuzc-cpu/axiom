"""Calibra el detector de palmadas con TU micrófono y TU pieza.
(Lo mismo, con un botón: HUD > Configuración > Voz > Calibrar palmadas.)

    .venv\\Scripts\\python tools\\calibrar_palmadas.py [segundos]

Durante la grabación: aplaude dos veces, espera, repite 3-4 veces. Habla un
poco también, y si quieres teclea. Al final ves cada golpe evaluado y un
pico_min sugerido (voz.palmadas.pico_min)."""
import sys
from pathlib import Path

import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from axiom import config  # noqa: E402
from axiom.voz.microfono import resolver  # noqa: E402
from axiom.voz.palmadas import FRAME, SAMPLE_RATE, AjustesPalmadas, DetectorPalmadas, calibrar  # noqa: E402


def main() -> None:
    segundos = int(sys.argv[1]) if len(sys.argv) > 1 else 15
    voz = config.cargar(Path(__file__).resolve().parents[1]).get("voz", {})
    dispositivo = resolver(voz.get("microfono"))
    print(f"Micrófono: {sd.query_devices(dispositivo, 'input')['name']}")
    print(f"Grabando {segundos} s: aplaude dos veces, espera 2 s, repite. Habla un poco también.")
    audio = sd.rec(segundos * SAMPLE_RATE, samplerate=SAMPLE_RATE, channels=1, dtype="int16", device=dispositivo)
    sd.wait()

    sugerido, golpes = calibrar(audio[:, 0])
    real = DetectorPalmadas(AjustesPalmadas(**voz.get("palmadas", {})))
    disparos = [n * FRAME / SAMPLE_RATE for n in range(audio.shape[0] // FRAME)
                if real.procesar(audio[n * FRAME:(n + 1) * FRAME, 0])]

    print(f"\nRuido de fondo RMS: {np.sqrt(np.mean((audio / 32768.0) ** 2)):.4f}")
    print(f"{'t (s)':>7} {'pico':>6} {'x ruido':>8} {'agudos':>7}  ¿palmada?")
    for d in golpes:
        print(f"{d['t']:7.2f} {d['pico']:6.3f} {d['sobre_ruido']:8.1f} {d['agudos']:7.2f}  {'sí' if d['palmada'] else 'no (sostenido)'}")
    print(f"\nCon tu config actual, dobles palmadas detectadas: {len(disparos)} en {[round(t, 1) for t in disparos]}")
    if sugerido:
        print(f"Sugerencia: voz.palmadas.pico_min: {sugerido}  (mitad de la mediana de tus palmadas)")
    else:
        print("No vi palmadas claras. Acércate al micrófono o revisa que sea el dispositivo correcto.")


if __name__ == "__main__":
    main()
