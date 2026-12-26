"""Datos de los widgets de información. Todas las fuentes corren en un solo hilo con una agenda y
publican con un callback (el HUD lo convierte en señal Qt). Las funciones de leer/convertir son puras
y se prueban sin red. Ritmos: PC cada 3 s, internet 20 s y música 3 s (solo con las tarjetas a la
vista), clima 15 min, noticias 30 min, dólar/UF 1 h (guardados en disco)."""
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from axiom.rendimiento import COSTOS, pausado

_UA = {"User-Agent": "Mozilla/5.0"}


def _pedir(url: str, segundos: int = 10) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=_UA), timeout=segundos) as r:
        return r.read()


# ---------- lectura y conversión (puras) ----------

def leer_clima(texto_json: str) -> dict:
    d = json.loads(texto_json)
    ahora, hoy, manana = d["current_condition"][0], d["weather"][0], d["weather"][1]
    desc = (ahora.get("lang_es") or ahora["weatherDesc"])[0]["value"]
    lluvia = max(int(h["chanceofrain"]) for h in hoy["hourly"])
    return {"temp": int(ahora["temp_C"]), "desc": desc, "min": int(hoy["mintempC"]), "max": int(hoy["maxtempC"]),
            "lluvia": lluvia, "manana": f"{manana['mintempC']}-{manana['maxtempC']} °C"}


def leer_indicadores(texto_json: str) -> dict:
    d = json.loads(texto_json)
    return {k: float(d[k]["valor"]) for k in ("dolar", "uf", "euro") if k in d}


def leer_noticias(xml: bytes, cantidad: int = 8) -> list[str]:
    titulos = [i.findtext("title") or "" for i in ET.fromstring(xml).iter("item")]
    return [re.sub(r"\s+-\s+[^-]+$", "", t) for t in titulos[:cantidad]]  # sin " - La Tercera" al final


def musica_desde_ventanas(titulos: list[str]) -> str | None:
    """«Artista - Canción» de Spotify o «Canción - YouTube Music / YouTube» del navegador."""
    for t in titulos:
        limpio = t.replace("​", "")
        if limpio.startswith("Spotify") or limpio == "Spotify Free":
            continue  # Spotify en pausa muestra solo su nombre
        m = re.match(r"^(.+?) - (?:YouTube Music|YouTube)(?: - (?:Google Chrome|Microsoft Edge|Brave|Opera))?$", limpio)
        if m and m.group(1) not in ("YouTube", "YouTube Music", "Inicio"):
            return m.group(1)
    return next((t for t in titulos if " - " in t and "spotify" in t.lower()), None)


# ---------- qué widget corresponde a lo que preguntas ----------

_PALABRAS = {
    "clima": r"\b(clima|temperatura|llover|lluvia|llueve|pron[oó]stico|hace (calor|fr[ií]o)|paraguas)\b",
    "hora": r"\b(qu[eé] hora|la hora|qu[eé] d[ií]a|la fecha|fecha de hoy|a cu[aá]ntos estamos)\b",
    "pc": r"\b(cpu|ram|vram|gpu|procesador|memoria|tarjeta de video|rendimiento|consumiendo|lento)\b",
    "internet": r"\b(internet|wifi|wi-fi|conexi[oó]n|ping|velocidad)\b",
    "indicadores": r"\b(d[oó]lar|uf|euro|cu[aá]nto (est[aá]|vale) el)\b",
    "musica": r"\b(m[uú]sica|canci[oó]n|suena|escuchando|spotify|youtube music|qu[eé] est[aá] sonando)\b",
    "noticias": r"\b(noticias?|titulares?|qu[eé] pas[oó] hoy)\b",
}
# Herramientas que responden a cada tema (por si lo pides con otras palabras).
TEMA_DE_HERRAMIENTA = {"clima": "clima", "fecha_hora": "hora", "estado_gpu": "pc", "procesos": "pc", "red": "internet",
                       "noticias": "noticias", "multimedia": "musica", "reproducir": "musica", "video_resultado": "musica"}


def temas_de(texto: str) -> set[str]:
    bajo = texto.lower()
    return {tema for tema, patron in _PALABRAS.items() if re.search(patron, bajo)}


# ---------- fuentes ----------

def pc() -> dict:
    import psutil

    mem = psutil.virtual_memory()
    datos = {"cpu": psutil.cpu_percent(), "ram": mem.percent, "vram": None, "gpu": None}
    try:
        s = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,utilization.gpu", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=4, creationflags=0x08000000).stdout
        usada, total, uso = (float(x) for x in s.strip().split(","))
        datos.update(vram=usada / total * 100, vram_gb=(usada / 1024, total / 1024), gpu=uso)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return datos


def internet() -> dict:
    try:
        t = time.perf_counter()
        socket.create_connection(("1.1.1.1", 443), timeout=3).close()
        ms = (time.perf_counter() - t) * 1000
    except OSError:
        return {"ok": False, "ms": None, "wifi": None}
    wifi = None
    try:
        s = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=4,
                           creationflags=0x08000000, errors="replace").stdout
        m = re.search(r"^\s*SSID\s*:\s*(.+)$", s, re.M)
        wifi = m.group(1).strip() if m else None
    except (OSError, subprocess.SubprocessError):
        pass
    return {"ok": True, "ms": ms, "wifi": wifi}


def musica() -> str | None:
    import win32gui

    titulos = []
    win32gui.EnumWindows(lambda h, _: titulos.append(win32gui.GetWindowText(h)) if win32gui.IsWindowVisible(h) else None, None)
    return musica_desde_ventanas([t for t in titulos if t])


RAPIDAS = ("pc", "internet", "musica")  # solo con las tarjetas a la vista o cuando el pedido las toca
CON_CACHE = ("clima", "noticias", "indicadores")  # quedan en disco: al arrancar sin red igual hay datos
CACHE_MAX_S = 12 * 3600  # un clima de ayer confunde más de lo que ayuda


class Fuentes:
    """Un solo hilo para todas las fuentes, con una agenda de la próxima lectura de cada una. Las rápidas se leen
    solo con las tarjetas a la vista o al preguntar; en modo ahorro de Windows nada se lee solo, solo lo que
    preguntas. publicar(nombre, valor) se llama desde ese hilo."""

    def __init__(self, publicar, ciudad: str = "Santiago", cache: Path | None = None, apagadas=(),
                 ahorro=pausado, reloj=time.time, costos=COSTOS):
        self._publicar = publicar
        self._cache = cache
        self.apagadas = set(apagadas)
        self._ahorro = ahorro
        self._reloj = reloj
        self._costos = costos
        self.visibles = False  # tarjetas a la vista: lo pone el HUD
        self._pedidas: set[str] = set()
        self._guardado: dict = {}
        self._lock = threading.Lock()
        self._parar = threading.Event()
        self._despertar = threading.Event()
        lugar = urllib.parse.quote(ciudad)
        self.fuentes = {  # nombre -> (leer, cada cuántos segundos)
            "pc": (pc, 3), "internet": (internet, 20), "musica": (musica, 3),
            "clima": (lambda: leer_clima(_pedir(f"https://wttr.in/{lugar}?format=j1&lang=es").decode()), 900),
            "noticias": (lambda: leer_noticias(_pedir("https://news.google.com/rss?hl=es-419&gl=CL&ceid=CL:es-419")), 1800),
            "indicadores": (lambda: leer_indicadores(_pedir("https://mindicador.cl/api").decode()), 3600),
        }
        self._proxima = dict.fromkeys(self.fuentes, 0.0)

    def iniciar(self) -> None:
        self.desde_cache()
        threading.Thread(target=self._bucle, daemon=True, name="datos").start()

    def detener(self) -> None:
        self._parar.set()
        self._despertar.set()

    def refrescar(self, nombres) -> None:
        """Lee ya las fuentes que toca el pedido: la tarjeta sale con datos frescos junto con la respuesta."""
        with self._lock:
            self._pedidas |= set(nombres) & set(self.fuentes)
        self._despertar.set()

    def poner_visibles(self, visibles: bool) -> None:
        self.visibles = visibles
        self._despertar.set()

    def desde_cache(self) -> None:
        """Publica lo guardado en disco y agenda la próxima lectura según su edad (si es reciente, no pide nada)."""
        try:
            self._guardado = json.loads(self._cache.read_text(encoding="utf-8")) if self._cache else {}
        except (OSError, ValueError):
            self._guardado = {}
        ahora = self._reloj()
        for nombre in CON_CACHE:
            guardado = self._guardado.get(nombre)
            try:
                if ahora - float(guardado["t"]) > CACHE_MAX_S:
                    continue
                self._publicar(nombre, guardado["valor"])
                self._proxima[nombre] = float(guardado["t"]) + self.fuentes[nombre][1]
            except (KeyError, TypeError, ValueError):
                continue

    def paso(self) -> float:
        """Lee lo que toca ahora; devuelve cuántos segundos dormir hasta la próxima lectura."""
        with self._lock:
            pedidas, self._pedidas = self._pedidas, set()
        en_pausa = self._ahorro()
        for nombre, (funcion, cada) in self.fuentes.items():
            vencida = self._reloj() >= self._proxima[nombre]
            pedida = nombre in pedidas and (nombre in RAPIDAS or vencida)  # el clima de hace 5 min sirve igual
            sola = vencida and not en_pausa and (self.visibles or nombre not in RAPIDAS)
            if nombre not in self.apagadas and (pedida or sola):
                self._leer(nombre, funcion, cada)
        activas = [n for n in self.fuentes if n not in self.apagadas and (self.visibles or n not in RAPIDAS)]
        if en_pausa or not activas:
            return 60.0  # vuelve a mirar si se salió del modo ahorro
        return max(0.5, min(60.0, min(self._proxima[n] for n in activas) - self._reloj()))

    def _leer(self, nombre: str, funcion, cada: float) -> None:
        inicio = self._reloj()
        try:
            valor = self._costos.medir(nombre, funcion)
        except Exception:
            self._proxima[nombre] = inicio + min(cada, 60)  # sin internet o sin dato: reintenta pronto
            return
        self._proxima[nombre] = inicio + cada
        self._publicar(nombre, valor)
        if nombre in CON_CACHE and self._cache:
            self._guardado[nombre] = {"valor": valor, "t": inicio}
            try:
                self._cache.parent.mkdir(parents=True, exist_ok=True)
                temporal = self._cache.with_suffix(".tmp")
                temporal.write_text(json.dumps(self._guardado, ensure_ascii=False), encoding="utf-8")
                os.replace(temporal, self._cache)  # nunca queda un archivo a medio escribir
            except OSError:
                pass

    def _bucle(self) -> None:
        while not self._parar.is_set():
            espera = self.paso()
            self._despertar.wait(espera)
            self._despertar.clear()
