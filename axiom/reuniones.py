"""Grabar una reunión (Zoom, Meet, Teams, Discord…) y dejar la minuta en la bóveda.

Graba a la vez lo que suena en el PC (loopback de WASAPI, con soundcard) y tu micrófono, los dos a 16 kHz mono en
Documentos/AXIOM/Reuniones. Al detener, en segundo plano: Whisper transcribe en tu GPU (con marcas de tiempo), Gemini escribe la
minuta (resumen, acuerdos, tareas) y todo queda en la bóveda como AXIOM/notas/Reunión <fecha> <título>.md. Cuando está,
AXIOM avisa por voz. Sin clave de Gemini queda la transcripción sola."""
import os
import re
import threading
import time
import wave
from datetime import datetime
from pathlib import Path
from typing import Annotated

import numpy as np

from axiom import carpetas
from axiom.herramientas import herramienta

TASA = 16000
BLOQUE = TASA // 2  # medio segundo por lectura
INSTRUCCION_MINUTA = (
    "Eres quien toma la minuta de esta reunión. Escribe en español de Chile, en Markdown, con estas secciones: "
    "## Resumen (3-6 líneas), ## Acuerdos, ## Tareas (cada una con responsable y fecha si se dijeron), "
    "## Pendientes o dudas. No inventes nada que no esté en la transcripción. Título de la reunión: {titulo}.\n\n"
    "Transcripción (con minutos):\n{texto}")


class _Pista:
    """Una fuente de audio grabándose a un WAV en su propio hilo."""

    def __init__(self, nombre: str, abrir, ruta: Path):
        self.nombre, self._abrir, self.ruta = nombre, abrir, ruta
        self._parar = threading.Event()
        self.error: Exception | None = None
        self._hilo = threading.Thread(target=self._grabar, daemon=True, name=f"reunion-{nombre}")

    def iniciar(self) -> None:
        self._hilo.start()

    def detener(self) -> None:
        self._parar.set()
        self._hilo.join(5)

    def _grabar(self) -> None:
        from axiom.com import com_inicializado

        try:
            with com_inicializado(), wave.open(str(self.ruta), "wb") as salida:
                salida.setnchannels(1)
                salida.setsampwidth(2)
                salida.setframerate(TASA)
                with self._abrir().recorder(samplerate=TASA, channels=1, blocksize=1024) as grabadora:
                    while not self._parar.is_set():
                        datos = grabadora.record(numframes=BLOQUE)[:, 0]
                        salida.writeframes((np.clip(datos, -1, 1) * 32767).astype(np.int16).tobytes())
        except Exception as e:  # sin micrófono o sin parlante: la otra pista sigue
            self.error = e


def mezclar(rutas: list[Path]) -> np.ndarray:
    """Las pistas sumadas (alineadas al inicio) y normalizadas, en float32 a 16 kHz."""
    pistas = []
    for ruta in rutas:
        try:
            with wave.open(str(ruta), "rb") as w:
                pistas.append(np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768)
        except (OSError, wave.Error, EOFError):
            continue
    if not pistas:
        return np.zeros(0, np.float32)
    largo = max(len(p) for p in pistas)
    mezcla = sum(np.pad(p, (0, largo - len(p))) for p in pistas)
    pico = float(np.max(np.abs(mezcla))) if largo else 0.0
    return (mezcla / pico * 0.9).astype(np.float32) if pico > 1e-4 else mezcla.astype(np.float32)


def minutos(segundos: float) -> str:
    return f"{int(segundos // 60):02d}:{int(segundos % 60):02d}"


def _minuta_con_gemini(titulo: str, texto: str) -> str:
    from openai import OpenAI

    clave = os.environ.get("GEMINI_API_KEY", "")
    if not clave:
        return ""
    cliente = OpenAI(base_url="https://generativelanguage.googleapis.com/v1beta/openai/", api_key=clave, timeout=180)
    r = cliente.chat.completions.create(model=os.environ.get("AXIOM_MINUTA_MODELO", "gemini-3.1-flash-lite"),
                                        messages=[{"role": "user", "content": INSTRUCCION_MINUTA.format(titulo=titulo, texto=texto[:400_000])}])
    return (r.choices[0].message.content or "").strip()


class Reuniones:
    def __init__(self, bus, boveda, transcriptor, avisar=None, carpeta: Path | None = None):
        self._bus = bus
        self._boveda = boveda
        self._transcriptor = transcriptor  # () -> Transcriptor (el de AXIOM, o uno nuevo si el micrófono está apagado)
        self.avisar = avisar or (lambda texto: None)  # dice en voz alta que la minuta está lista
        self._propia = carpeta  # None = Documentos/AXIOM/Reuniones (axiom/carpetas.py)

    @property
    def _carpeta(self) -> Path:
        return self._propia or carpetas.carpeta("reuniones")
        self._pistas: list[_Pista] = []
        self._titulo = ""
        self._inicio = 0.0

    @property
    def grabando(self) -> bool:
        return bool(self._pistas)

    @herramienta(riesgo="vigilar")
    def grabar_reunion(self, accion: Annotated[str, "iniciar, detener o estado"],
                       titulo: Annotated[str, "De qué es la reunión (va en el nombre de la nota)"] = "Reunión") -> str:
        """Graba una reunión (lo que suena en el PC: Zoom, Meet, Teams, Discord; y el micrófono del usuario). Al
        detener, la transcribe en local y deja la minuta (resumen, acuerdos, tareas) en la bóveda de Obsidian; avisa
        por voz cuando está lista."""
        if accion == "iniciar":
            return self._iniciar(titulo)
        if accion == "detener":
            return self._detener()
        if accion == "estado":
            return (f"Grabando «{self._titulo}» hace {minutos(time.time() - self._inicio)} minutos." if self.grabando
                    else "No estoy grabando ninguna reunión.")
        raise ValueError("accion: iniciar, detener o estado")

    def _iniciar(self, titulo: str) -> str:
        import soundcard as sc

        if self.grabando:
            return f"Ya estoy grabando «{self._titulo}» (hace {minutos(time.time() - self._inicio)})."
        self._titulo = (titulo or "Reunión").strip()
        self._inicio = time.time()
        carpeta = self._carpeta / f"{datetime.now():%Y%m%d-%H%M}-{re.sub(r'[^\w-]+', '-', self._titulo)[:40]}"
        carpeta.mkdir(parents=True, exist_ok=True)
        parlante = sc.default_speaker().name
        self._pistas = [_Pista("sistema", lambda: sc.get_microphone(id=str(parlante), include_loopback=True),
                               carpeta / "sistema.wav"),
                        _Pista("microfono", sc.default_microphone, carpeta / "microfono.wav")]
        for pista in self._pistas:
            pista.iniciar()
        self._bus.emitir("estado", valor=f"grabando la reunión «{self._titulo}»")
        return (f"Grabando la reunión «{self._titulo}»: lo que suena en el PC ({parlante}) y tu micrófono. "
                "Dime «detén la reunión» al terminar.")

    def _detener(self) -> str:
        if not self.grabando:
            return "No estoy grabando ninguna reunión."
        pistas, self._pistas = self._pistas, []
        for pista in pistas:
            pista.detener()
        fallas = [f"{p.nombre}: {p.error}" for p in pistas if p.error]
        duracion = minutos(time.time() - self._inicio)
        threading.Thread(target=self._minuta, args=(self._titulo, [p.ruta for p in pistas], datetime.now()),
                         daemon=True, name="reunion-minuta").start()
        return (f"Listo, grabé {duracion} minutos de «{self._titulo}». La estoy transcribiendo y te aviso cuando esté "
                f"la minuta en la bóveda." + (f" (No pude grabar {'; '.join(fallas)}.)" if fallas else ""))

    def _minuta(self, titulo: str, rutas: list[Path], cuando: datetime) -> None:
        try:
            audio = mezclar(rutas)
            if len(audio) < TASA:
                self.avisar(f"La reunión «{titulo}» quedó sin audio: no hay nada que transcribir.")
                return
            modelo = self._transcriptor()._cargar()
            segmentos, _ = modelo.transcribe(audio, language="es", vad_filter=True, condition_on_previous_text=False)
            lineas = [f"[{minutos(s.start)}] {s.text.strip()}" for s in segmentos if s.text.strip()]
            texto = "\n".join(lineas)
            try:
                minuta = _minuta_con_gemini(titulo, texto) if lineas else ""
            except Exception as e:  # sin internet o sin cuota: queda la transcripción
                minuta = f"(No pude escribir la minuta: {e})"
            nota = f"Reunión {cuando:%Y-%m-%d %H%M} {titulo}"
            self._boveda.anotar(nota, f"{minuta or '(Sin minuta: falta la clave de Gemini.)'}\n\n## Transcripción\n\n"
                                      f"{texto or '(no se entendió nada)'}\n\nAudio: {rutas[0].parent}")
            self.avisar(f"La minuta de «{titulo}» está lista en la bóveda: {nota}.")
        except Exception as e:  # la grabación queda en Documentos/AXIOM/Reuniones aunque falle la transcripción
            self._bus.emitir("error", texto=f"no pude transcribir la reunión «{titulo}»: {e}. El audio quedó en {rutas[0].parent}")

    def detener(self) -> None:
        """Al cerrar AXIOM: corta la grabación (lo grabado queda en disco)."""
        for pista in self._pistas:
            pista.detener()
        self._pistas = []
