import threading

# PortAudio es uno solo para todo el proceso: reiniciarlo (para ver micrófonos recién conectados)
# mientras la voz suena hizo caer AXIOM (0xc0000409, visto 2026-10-15). Quien lo reinicie o
# reproduzca audio toma este candado.
PORTAUDIO = threading.Lock()
