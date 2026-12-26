"""Voz local en la GPU (Kokoro-82M o Qwen3-TTS 0.6B con faster-qwen3-tts), en su propio proceso y su propio venv
(.venv-voz): el código de Qwen choca con el transformers de AXIOM (desde 5.21 MimiModel.upsample es una propiedad; aquí
va fijo 5.15.1). Lo arranca y le habla axiom/voz/habla.py (MotorGPU); no importa nada de AXIOM.

Protocolo: una línea JSON por pedido en stdin, una línea JSON por respuesta en stdout.
  {"preparar": "kokoro" | ["qwen", "kokoro"], ...}      -> {"listo": true}
  {"motor": "kokoro", "texto", "voz", "velocidad"}      -> {"sr": 24000, "pcm": base64 de float32}
  {"motor": "qwen", "texto", "referencia", "referencia_texto"}
  cualquier error                                        -> {"error": "..."}

Medido 2026-10-30 (RTX 5060 Ti): Kokoro 0,15-0,23 s por frase y 0,67 GB; Qwen con faster-qwen3-tts RTF 0,35-0,38
(1,2 s por frase típica; carga 11 s + 19 s capturando los CUDA graphs) y 2,8 GB. El qwen-tts oficial daba RTF 2,6-3,5.

Recrear el venv (desde axiom2):
  uv venv .venv-voz --python 3.12
  uv pip install --python .venv-voz\\Scripts\\python.exe torch==2.11.0 torchaudio==2.11.0 --index-url https://download.pytorch.org/whl/cu128
  uv pip install --python .venv-voz\\Scripts\\python.exe faster-qwen3-tts kokoro "transformers==5.15.1"
(no instalar también qwen-tts: escribe en la misma carpeta qwen_tts que qwen-tts-hf y rompe a faster)"""
import base64
import json
import os
import sys
from pathlib import Path

# El canal es el stdout original; todo lo que impriman las librerías (también desde C) va a stderr (logs/voz_gpu.log).
_CANAL = os.fdopen(os.dup(1), "w", encoding="utf-8")
os.dup2(2, 1)
sys.stdout = sys.stderr

KOKORO, QWEN = "hexgrad/Kokoro-82M", "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
_CACHE_HF = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"

import numpy as np  # noqa: E402
import torch  # noqa: E402

_modelos: dict = {}


def kokoro(voz: str = "em_alex", velocidad: float = 1.0, texto: str = "", **_):
    if "kokoro" not in _modelos:
        if (_CACHE_HF / f"models--{KOKORO.replace('/', '--')}").is_dir():
            os.environ["HF_HUB_OFFLINE"] = "1"  # ya descargado: sin internet no espera a Hugging Face (antes de importarlo)
        from kokoro import KPipeline

        _modelos["kokoro"] = KPipeline(lang_code="e", repo_id=KOKORO, device="cuda")
    if not texto:
        return None
    partes = [r.audio for r in _modelos["kokoro"](texto, voice=voz, speed=velocidad) if r.audio is not None]
    return torch.cat(partes).numpy(), 24000


def qwen(referencia: str = "", referencia_texto: str = "", texto: str = "", **_):
    """Qwen3-TTS con faster-qwen3-tts (CUDA graphs; guarda la referencia ya procesada). El qwen-tts oficial (RTF
    2,6-3,5) se sacó el 2026-10-30 a pedido del usuario: fallaba y tardaba mucho."""
    if "qwen" not in _modelos:
        from faster_qwen3_tts import FasterQwen3TTS
        from huggingface_hub import snapshot_download

        try:  # la carpeta ya bajada: con el nombre del repo consulta la API de Hugging Face (falla sin red)
            carpeta = snapshot_download(QWEN, local_files_only=True)
        except Exception:
            carpeta = snapshot_download(QWEN)  # la primera vez, ~2 GB
        _modelos["qwen"] = FasterQwen3TTS.from_pretrained(carpeta)
    if not texto:
        return None
    wavs, sr = _modelos["qwen"].generate_voice_clone(texto, "Spanish", ref_audio=referencia, ref_text=referencia_texto)
    return np.asarray(wavs[0], dtype=np.float32), sr


MOTORES = {"kokoro": kokoro, "qwen": qwen}


def atender(pedido: dict) -> dict:
    if "preparar" in pedido:  # uno ("kokoro") o varios (["qwen", "kokoro"]: Kokoro es el respaldo de Qwen)
        # Cargar y decir una frase en frío: la primera síntesis en la GPU tardó 18,8 s (medido); las siguientes, 0,1 s.
        nombres = pedido.pop("preparar")
        for nombre in [nombres] if isinstance(nombres, str) else nombres:
            MOTORES[nombre](**pedido, texto="Hola, ya estoy lista.")
        return {"listo": True}
    pcm, sr = MOTORES[pedido["motor"]](**pedido)
    return {"sr": int(sr), "pcm": base64.b64encode(np.ascontiguousarray(pcm, dtype=np.float32).tobytes()).decode()}


for linea in sys.stdin:
    try:
        respuesta = atender(json.loads(linea))
    except Exception as e:  # el pedido falla, el proceso sigue
        respuesta = {"error": f"{type(e).__name__}: {e}"[:500]}
    _CANAL.write(json.dumps(respuesta) + "\n")
    _CANAL.flush()
