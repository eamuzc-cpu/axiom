"""Órdenes rápidas: un catálogo de frases que se resuelven al tiro, sin ningún LLM (~0,05 s en vez de 2-8 s).

Cada regla convierte la frase en una llamada a una herramienta que ya existe, y corre por el mismo Centinela
(via="rapido"). Si la herramienta no puede (no encontró la app, falta un plugin, error), el pedido sigue al cerebro
como siempre: el catálogo solo puede ahorrar tiempo, nunca dejarte sin respuesta.

Las frases se comparan sin tildes y en minúsculas, completas (de principio a fin, con «Axi,», «oye» o «por favor»
opcionales): «busca un video para aprender a abrir Excel» no es «abre Excel». Lo largo (más de MAX_PALABRAS) va al
cerebro. Música, ventanas, capturas y personalidad tienen sus propios atajos (musica.py, ventanas.py, adjuntos.py…)."""
import ast
import math
import operator
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

MAX_PALABRAS = 14
_TILDES = str.maketrans("áéíóúüñÁÉÍÓÚÜÑ", "aeiouunAEIOUUN")  # una letra por otra: las posiciones no se corren
_PREFIJO = r"\W*(?:(?:hola|oye|ey|eh|ok|okey|ya)\W+)?(?:(?:axi|aksi|axiom|axion)\W+)?(?:(?:por\s+favor|porfa)\W+)?"
_SUFIJO = r"(?:\W+(?:por\s+favor|porfa|gracias|ahora|ya|al\s+tiro|altiro|rapido|axi|axiom))*\W*"
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")
_NUMEROS = {"un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
            "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "veinte": 20,
            "veinticinco": 25, "treinta": 30, "cuarenta": 40, "cuarenta y cinco": 45, "cincuenta": 50, "sesenta": 60,
            "noventa": 90, "media": 0.5, "cien": 100}
_NUM = r"(?:\d+(?:[.,]\d+)?|" + "|".join(sorted(map(re.escape, _NUMEROS), key=len, reverse=True)) + ")"

SITIOS = {  # «abre youtube»: si no hay una app con ese nombre, la página
    "youtube": "https://www.youtube.com", "youtube music": "https://music.youtube.com", "gmail": "https://mail.google.com",
    "google": "https://www.google.com", "github": "https://github.com", "netflix": "https://www.netflix.com",
    "whatsapp": "https://web.whatsapp.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "gemini": "https://gemini.google.com", "drive": "https://drive.google.com", "google drive": "https://drive.google.com",
    "maps": "https://maps.google.com", "google maps": "https://maps.google.com", "instagram": "https://www.instagram.com",
    "twitter": "https://x.com", "x": "https://x.com", "linkedin": "https://www.linkedin.com", "reddit": "https://www.reddit.com",
    "mercado libre": "https://www.mercadolibre.cl", "mercadolibre": "https://www.mercadolibre.cl", "twitch": "https://www.twitch.tv",
    "traductor": "https://translate.google.com", "google translate": "https://translate.google.com",
    "calendario de google": "https://calendar.google.com", "facebook": "https://www.facebook.com",
}
CARPETAS = {"descargas": "~/Downloads", "documentos": "~/Documents", "escritorio": "~/Desktop", "imagenes": "~/Pictures",
            "fotos": "~/Pictures", "musica": "~/Music", "videos": "~/Videos"}
# Las de AXIOM (axiom/carpetas.py): «abre las capturas», «abre la carpeta de axiom», «abre lo que llegó de telegram».
CARPETAS_AXIOM = {"axiom": None, "capturas": "capturas", "telegram": "telegram_recibidos", "recibidos": "telegram_recibidos",
                  "enviados": "telegram_enviados", "reuniones": "reuniones", "respaldos": "respaldos"}


@dataclass(frozen=True)
class Llamada:
    """Una herramienta por el Centinela. respuesta=None: se dice lo que devuelve la herramienta."""
    herramienta: str
    args: dict = field(default_factory=dict)
    respuesta: str | None = None


@dataclass(frozen=True)
class Especial:
    """Algo que resuelve el núcleo mismo (leer lo seleccionado, dictar, abrir con respaldo web, RAM y CPU)."""
    nombre: str
    dato: str = ""


Accion = Llamada | Especial | str
_REGLAS: list[tuple[re.Pattern, object]] = []


def _regla(*cuerpos: str):
    def registrar(funcion):
        for cuerpo in cuerpos:
            _REGLAS.append((re.compile(_PREFIJO + "(?:" + cuerpo + ")" + _SUFIJO, re.I), funcion))
        return funcion
    return registrar


def plano(texto: str) -> str:
    return texto.lower().translate(_TILDES)


_CANCELAR = re.compile(_PREFIJO + r"(?:basta|cancela(?:lo)?|deten(?:te|lo)?|para(?:le)?|stop|silencio|callate|"
                       r"ya\s+esta\s+bien|olvidalo|no\s+importa|corta(?:lo)?|espera)" + _SUFIJO, re.I)


def es_cancelacion(texto: str) -> bool:
    """«Basta», «cancela», «para», «cállate»: cortar lo que AXIOM está haciendo o diciendo."""
    return len(texto.split()) <= 5 and bool(_CANCELAR.fullmatch(plano(texto)))


def orden_rapida(texto: str, ciudad: str = "Santiago", ahora: datetime | None = None) -> Accion | None:
    """La acción que corresponde a la frase, o None (va al cerebro)."""
    if not texto or len(texto.split()) > MAX_PALABRAS:
        return None
    base = plano(texto)
    for patron, funcion in _REGLAS:
        m = patron.fullmatch(base)
        if m:
            accion = funcion(_Coincidencia(m, texto), ciudad, ahora or datetime.now())
            if accion is not None:
                return accion
    return None


class _Coincidencia:
    """Los grupos con el texto original (tildes y mayúsculas como las dijiste)."""

    def __init__(self, m: re.Match, original: str):
        self.m, self.original = m, original

    def __getitem__(self, nombre: str) -> str:
        if self.m.groupdict().get(nombre) is None:  # una regla con varias frases: el grupo puede no existir en esta
            return ""
        return self.original[self.m.start(nombre):self.m.end(nombre)].strip(" .,;:!?¿¡")

    def plano(self, nombre: str) -> str:
        return (self.m.groupdict().get(nombre) or "").strip(" .,;:!?¿¡")


def _numero(texto: str) -> float:
    texto = texto.strip()
    return float(_NUMEROS[texto]) if texto in _NUMEROS else float(texto.replace(",", "."))


# ---------- hora y fecha ----------

@_regla(r"que\s+hora\s+es|me\s+(?:dices|das)\s+la\s+hora|la\s+hora|hora")
def _hora(m, ciudad, ahora):
    return f"Son las {ahora:%H:%M}."


@_regla(r"que\s+(?:dia|fecha)\s+es(?:\s+hoy)?|a\s+cuantos\s+estamos|que\s+dia\s+estamos|fecha\s+de\s+hoy")
def _fecha(m, ciudad, ahora):
    return f"Hoy es {_DIAS[ahora.weekday()]} {ahora.day} de {_MESES[ahora.month - 1]} de {ahora.year}."


# ---------- volumen y sonido ----------

@_regla(r"(?:sube(?:le)?|aumenta)\s+(?:el\s+)?(?:volumen|sonido)(?P<poco>\s+un\s+poco|\s+harto|\s+mas)?",
        r"mas\s+(?:volumen|fuerte)")
def _subir(m, ciudad, ahora):
    return Llamada("volumen", {"cambio": 20 if "harto" in m.plano("poco") else 10})


@_regla(r"(?:baja(?:le)?|disminuye)\s+(?:el\s+)?(?:volumen|sonido)(?P<poco>\s+un\s+poco|\s+harto|\s+mas)?",
        r"menos\s+(?:volumen|fuerte)|mas\s+bajo")
def _bajar(m, ciudad, ahora):
    return Llamada("volumen", {"cambio": -20 if "harto" in m.plano("poco") else -10})


@_regla(r"(?:pon|deja|sube|baja)\s+(?:el\s+)?(?:volumen|sonido)\s+(?:al|a|en)\s+(?P<n>\d{1,3})(?:\s*%|\s+por\s*ciento)?",
        r"volumen\s+(?:al|a|en)\s+(?P<n>\d{1,3})(?:\s*%|\s+por\s*ciento)?")
def _volumen_fijo(m, ciudad, ahora):
    return Llamada("volumen", {"porcentaje": int(m.plano("n"))})


@_regla(r"(?:que|cuanto)\s+volumen\s+(?:tengo|hay)|a\s+cuanto\s+esta\s+el\s+volumen")
def _volumen_actual(m, ciudad, ahora):
    return Llamada("volumen", {"porcentaje": -1})


@_regla(r"silencia(?:lo|r)?(?:\s+(?:el\s+)?(?:pc|computador|sonido|todo))?|mutea(?:lo)?|quita(?:le)?\s+el\s+sonido|sin\s+sonido")
def _silenciar(m, ciudad, ahora):
    return Llamada("volumen", {"silenciar": "si"})


@_regla(r"(?:activa|devuelve|pon|vuelve)\s+el\s+sonido|des(?:silencia|mutea)(?:lo)?|quita(?:le)?\s+el\s+silencio")
def _activar_sonido(m, ciudad, ahora):
    return Llamada("volumen", {"silenciar": "no"})


# ---------- abrir y cerrar ----------

@_regla(r"(?:abre(?:me)?|abrir)\s+(?:la\s+carpeta\s+(?:de\s+)?|mis\s+|las\s+|los\s+|el\s+|la\s+)?(?P<c>" +
        "|".join(CARPETAS) + r")")
def _carpeta(m, ciudad, ahora):
    return Llamada("abrir", {"objetivo": str(Path(CARPETAS[m.plano("c")]).expanduser())},
                   f"Abriendo {m['c'].lower()}.")


@_regla(r"(?:abre(?:me)?|abrir|muestra(?:me)?)\s+la\s+carpeta\s+(?:de\s+)?(?:axiom\s+)?(?P<c>" + "|".join(CARPETAS_AXIOM) + r")"
        r"(?:\s+de\s+(?:axiom|telegram))?",
        r"(?:abre(?:me)?|abrir|muestra(?:me)?)\s+(?:mis\s+|las\s+|los\s+)?(?P<c>capturas|recibidos|enviados|reuniones|respaldos)"
        r"(?:\s+de\s+(?:axiom|telegram))?",
        r"(?:abre(?:me)?|muestra(?:me)?)\s+lo\s+que\s+(?:me\s+)?(?:llego|mande)\s+(?:de|por)\s+(?P<c>telegram)")
def _carpeta_axiom(m, ciudad, ahora):
    from axiom import carpetas

    cual = CARPETAS_AXIOM[m.plano("c")]  # «abre telegram» a secas abre la app (lo ve _abrir)
    return Llamada("abrir", {"objetivo": str(carpetas.carpeta(cual) if cual else carpetas.raiz())},
                   f"Abriendo {'la carpeta de AXIOM' if cual is None else m['c'].lower()}.")


@_regla(r"(?:abre(?:me)?|abrir|muestra(?:me)?|pon(?:me)?|conecta(?:me)?(?:\s+(?:con|a))?)\s+(?:el\s+|mi\s+|la\s+app\s+(?:de\s+)?)?"
        r"(?:panel\s+(?:del|de\s+mi|de\s+el)\s+)?(?:celu(?:lar)?|telefono|movil|cel)",
        r"(?:abre(?:me)?|abrir|muestra(?:me)?)\s+(?:el\s+|la\s+app\s+(?:de\s+)?)?nectar\s*link|(?:abre(?:me)?|abrir)\s+nectar")
def _panel_celu(m, ciudad, ahora):
    """«abre el panel del celu»: la app NectarLink de Windows, que se conecta sola con el celular (axiom/telefono.py).
    Va antes de _panel: «abre el panel» a secas sigue siendo el de AXIOM."""
    from axiom import telefono

    exe = telefono.exe_panel()
    return Llamada("abrir", {"objetivo": str(exe)}, "Abriendo el panel del celu.") if exe else telefono.SIN_PANEL


@_regla(r"(?:abre(?:me)?|abrir|muestra(?:me)?|pon(?:me)?)\s+(?:el\s+|tu\s+|mi\s+)?panel(?:\s+(?:central|de\s+axiom|de\s+axi))?")
def _panel(m, ciudad, ahora):
    # «abre el panel» abría el Panel de control de Windows (29/10); ese se pide con su nombre completo.
    return Llamada("abrir_panel")


_NUMERO_CORTO = {"dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6}


@_regla(r"(?:muestra(?:me)?|abre(?:me)?|ensena(?:me)?|ver|quiero\s+ver|mira(?:r)?)\s+(?:la|las|el|los|mi|mis)\s+"
        r"(?:ultim[ao]s?\s+)?(?:(?P<n>\d{1,2}|dos|tres|cuatro|cinco|seis)\s+)?(?:ultim[ao]s?\s+)?"
        r"(?P<t>imagen(?:es)?|fotos?|videos?|audios?)(?:\s+que\s+(?:generaste|hiciste|creaste|salio|salieron))?"
        r"(?:\s+(?:de|con|en)\s+(?:comfy(?:ui)?|qwen|flux|z\s*image|ltx|minimax))?"
        r"(?:\s+(?:en\s+grande|grande|en\s+pantalla|en\s+la\s+pantalla|aqui|aca))*",
        r"(?P<una>muestramel[ao]|abremel[ao]|ensenamel[ao]|abrel[ao]|muestral[ao])(?P<varias>s)?"
        r"(?:\s+(?:en\s+grande|grande|en\s+pantalla|en\s+la\s+pantalla|aqui|aca))*")
def _mostrar_generado(m, ciudad, ahora):
    """«muéstrame la última imagen en grande», «ábremela»: lo que ya generó ComfyUI, nunca una imagen nueva (29/10:
    «muéstramela en pantalla, grande» lanzó otra generación)."""
    tipo = m.plano("t")
    numero = m.plano("n")
    cuantas = int(numero) if numero.isdigit() else _NUMERO_CORTO.get(numero, 0)
    if not cuantas:
        cuantas = 4 if tipo.endswith("s") or m.plano("varias") else 1
    clase = "imagen" if tipo.startswith(("imagen", "foto")) else "video" if tipo.startswith("video") else \
        "audio" if tipo.startswith("audio") else ""
    return Llamada("mostrar_en_pantalla", {"cuantas": cuantas, "tipo": clase})


@_regla(r"(?:abre(?:me)?|abrir|inicia|lanza|ejecuta|arranca)\s+(?:el\s+|la\s+|los\s+|las\s+)?(?:programa\s+|app\s+|"
        r"aplicacion\s+|pagina\s+(?:de\s+)?)?(?P<x>[\w .+#-]{2,40}?)")
def _abrir(m, ciudad, ahora):
    nombre = m["x"]
    if re.search(r"\b(?:archivo|correo|mail|ventana|pestana|calendario|clima|pomodoro|musica|cancion|video|imagen|"
                 r"imagenes|foto|fotos|audio)\b", m.plano("x")):
        return None  # «abre el correo de Juan», «abre una pestaña»: no es un programa
    if re.search(r"\s(?:y|e)\s", m.plano("x")):
        return None  # «abre YouTube Music y pon a Don Toliver»: dos órdenes, las ve otra regla o el cerebro
    return Especial("abrir", nombre)


@_regla(r"(?:cierra(?:me)?|quita(?:me)?|saca(?:me)?)\s+(?:la\s+|el\s+|esa\s+|ese\s+)?(?:imagen|foto|audio|video|visor)"
        r"(?:\s+que\s+(?:me\s+)?(?:mostraste|abriste|pusiste|escuchamos|acabas(?:te)?\s+de\s+abrir)(?:\s+hace\s+poco)?)?",
        r"cierra(?:me)?\s+lo\s+que\s+(?:me\s+)?(?:mostraste|escuchamos|abriste)(?:\W+(?:la\s+imagen|el\s+audio|el\s+video))?")
def _cerrar_visor(m, ciudad, ahora):
    # 29/10: «cierra la imagen» llegó a cerrar("AXIOM") y cerró Claude Code y ComfyUI. Si el visor está vacío, la
    # herramienta dice «No encontré…» y el pedido sigue al cerebro (quizás era otra ventana).
    return Llamada("mostrar_en_pantalla", {"cerrar": True})


@_regla(r"cierra(?:me)?\s+(?:esta|la)\s+pestana(?:\s+actual)?")
def _cerrar_pestana(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "cerrar"})


@_regla(r"cierra(?:me)?\s+(?:todo\s+)?(?:el\s+|la\s+)?(?P<x>chrome|edge|firefox|brave|spotify|steam|discord|word|excel|"
        r"(?:el\s+)?bloc\s+de\s+notas|explorador)(?:\s+(?:completo|entero|por\s+completo|todo))?")
def _cerrar_programa(m, ciudad, ahora):
    return Llamada("cerrar", {"texto": m["x"], "todo": True})


@_regla(r"cierra(?:me)?\s+(?:la\s+pestana\s+(?:de\s+|del\s+)?)(?P<x>[\w .-]{3,40})")
def _cerrar_pestana_de(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "cerrar", "destino": m["x"]})


@_regla(r"cierra(?:me)?\s+(?:el\s+|la\s+|los\s+|las\s+)?(?P<x>(?!sesion\b|todo\b)[\w .-]{3,30})")
def _cerrar(m, ciudad, ahora):
    return Llamada("cerrar", {"texto": m["x"]})  # una pestaña o una ventana por su título; si no hay, al cerebro


# ---------- pestañas del navegador ----------

@_regla(r"(?:siguiente\s+pestana|pestana\s+siguiente|pasa\s+a\s+la\s+siguiente\s+pestana)")
def _pestana_siguiente(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "siguiente"}, "Listo.")


@_regla(r"(?:pestana\s+anterior|vuelve\s+a\s+la\s+pestana\s+anterior)")
def _pestana_anterior(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "anterior"}, "Listo.")


@_regla(r"(?:abre\s+(?:una\s+)?)?(?:nueva\s+pestana|pestana\s+nueva)|abre\s+una\s+pestana")
def _pestana_nueva(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "nueva"}, "Listo, pestaña nueva.")


@_regla(r"(?:recarga|actualiza|refresca)(?:la|r)?(?:\s+la\s+(?:pagina|pestana))?")
def _recargar(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "recargar"}, "Listo.")


@_regla(r"(?:ve|anda|vamos|cambia(?:te)?|pasate|llevame)\s+a\s+la\s+pestana\s+(?:de\s+|del\s+|numero\s+)?(?P<x>[\w .-]{1,40})")
def _ir_pestana(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "ir", "destino": m["x"]})


@_regla(r"que\s+pestanas\s+(?:tengo|hay)(?:\s+abiertas)?|lista(?:me)?\s+(?:las\s+)?pestanas")
def _listar_pestanas(m, ciudad, ahora):
    return Llamada("pestana", {"accion": "listar"})


# ---------- ventanas ----------

@_regla(r"(?:minimiza(?:lo)?\s+todo|muestra(?:me)?\s+el\s+escritorio|ve\s+al\s+escritorio)")
def _escritorio(m, ciudad, ahora):
    return Llamada("presionar_teclas", {"combinacion": "win+d"}, "Listo, el escritorio.")


@_regla(r"(?P<a>maximiza|minimiza|restaura)\s+(?:la\s+ventana\s+(?:de\s+|del\s+)?)?(?:el\s+|la\s+)?(?P<x>[\w .-]{3,40})")
def _estado_ventana(m, ciudad, ahora):
    accion = {"maximiza": "maximizar", "minimiza": "minimizar", "restaura": "restaurar"}[m.plano("a")]
    return Llamada("estado_ventana", {"titulo": m["x"], "accion": accion})


@_regla(r"(?:pon|manda|mueve)\s+(?:la\s+ventana\s+(?:de\s+|del\s+)?)?(?:el\s+|la\s+)?(?P<x>[\w .-]{3,30}?)\s+(?:a\s+la\s+|al\s+)"
        r"(?P<p>izquierda|derecha|otro\s+monitor|pantalla\s+completa)")
def _ordenar(m, ciudad, ahora):
    posicion = {"otro monitor": "otro_monitor", "pantalla completa": "completa"}.get(re.sub(r"\s+", " ", m.plano("p")),
                                                                                       m.plano("p"))
    return Llamada("ordenar_ventana", {"titulo": m["x"], "posicion": posicion})


@_regla(r"(?:trae|cambia(?:te)?\s+a|ve\s+a)\s+(?:la\s+ventana\s+(?:de\s+|del\s+)?)(?P<x>[\w .-]{3,40})")
def _enfocar(m, ciudad, ahora):
    return Llamada("enfocar_ventana", {"titulo": m["x"]})


# ---------- energía ----------

@_regla(r"bloquea(?:r)?(?:\s+(?:el|la|mi))?\s+(?:pc|computador|equipo|pantalla|sesion)|bloquea(?:lo)?")
def _bloquear(m, ciudad, ahora):
    return Llamada("energia", {"accion": "bloquear"})


@_regla(r"suspende(?:r)?(?:\s+(?:el|mi))?(?:\s+(?:pc|computador|equipo))?")
def _suspender(m, ciudad, ahora):
    return Llamada("energia", {"accion": "suspender"})


@_regla(r"(?P<a>apaga|reinicia)(?:r)?\s+(?:el|mi)\s+(?:pc|computador|equipo)")
def _apagar(m, ciudad, ahora):
    return Llamada("energia", {"accion": "apagar" if m.plano("a") == "apaga" else "reiniciar"})


@_regla(r"cancela(?:r)?\s+el\s+(?:apagado|reinicio)|no\s+apagues\s+(?:el\s+)?(?:pc|computador)")
def _cancelar_apagado(m, ciudad, ahora):
    return Llamada("energia", {"accion": "cancelar"})


# ---------- estado del PC, red y disco ----------

@_regla(r"(?:cuanta|que)\s+(?:vram|memoria\s+de\s+video)(?:\s+(?:libre|tengo|queda|hay|ocupada|estoy\s+usando|uso))*|"
        r"como\s+esta\s+la\s+(?:gpu|tarjeta\s+de\s+video|vram)|(?:temperatura|uso)\s+de\s+la\s+(?:gpu|tarjeta\s+de\s+video)")
def _gpu(m, ciudad, ahora):
    return Llamada("estado_gpu")


@_regla(r"(?:cuanta|que)\s+(?:ram|memoria)(?:\s+(?:libre|tengo|queda|hay|ocupada|estoy\s+usando|uso))*|"
        r"(?:cuanto|como)\s+(?:esta|va)\s+(?:el\s+)?(?:cpu|procesador)|uso\s+de\s+(?:cpu|ram|memoria|procesador)")
def _ram_cpu(m, ciudad, ahora):
    return Especial("ram_cpu")


@_regla(r"(?:tengo|hay)\s+internet|(?:como\s+esta|anda)\s+(?:el\s+)?(?:internet|wifi|la\s+conexion)|cual\s+es\s+mi\s+ip|"
        r"estoy\s+conectado")
def _red(m, ciudad, ahora):
    return Llamada("red")


@_regla(r"cuanto\s+espacio\s+(?:libre\s+)?(?:tengo|hay|queda|me\s+queda)(?:\s+en\s+(?:el\s+|los\s+)?discos?)?")
def _disco(m, ciudad, ahora):
    return Llamada("disco")


# ---------- clima, noticias, dólar ----------

@_regla(r"(?:como\s+esta|que\s+tal)\s+el\s+(?:clima|tiempo)(?:\s+(?:hoy|ahora|afuera))?|"
        r"que\s+(?:clima|tiempo|temperatura)\s+hace(?:\s+(?:hoy|ahora|afuera))?|va\s+a\s+llover(?:\s+(?:hoy|manana))?|"
        r"(?:esta\s+)?llov(?:iendo|era)|hace\s+(?:frio|calor)(?:\s+afuera)?|el\s+clima")
def _clima(m, ciudad, ahora):
    return Llamada("clima", {"ciudad": ciudad})


@_regla(r"(?:dame\s+|cuentame\s+|lee(?:me)?\s+)?(?:las\s+)?noticias(?:\s+de\s+hoy)?|que\s+paso\s+hoy|titulares")
def _noticias(m, ciudad, ahora):
    return Llamada("noticias", {"cantidad": 5, "breve": True})  # tus portales; el detalle queda en su ventana


@_regla(r"(?:a\s+)?cuanto\s+esta\s+(?:el\s+|la\s+)?(?P<x>dolar|uf|euro)(?:\s+hoy)?|(?:valor|precio)\s+del?\s+(?:la\s+)?(?P<y>dolar|uf|euro)")
def _indicador(m, ciudad, ahora):
    return Especial("indicador", m.plano("x") or m.plano("y"))


# ---------- portapapeles, selección, dictado ----------

@_regla(r"que\s+tengo\s+(?:copiado|en\s+el\s+portapapeles)|(?:lee(?:me)?|dime)\s+(?:lo\s+que\s+tengo\s+copiado|el\s+portapapeles)")
def _portapapeles(m, ciudad, ahora):
    return Llamada("portapapeles_leer")


@_regla(r"(?:que\s+(?:he\s+)?copi(?:e|ado)(?:\s+(?:hoy|ultimamente|antes))?|historial\s+del\s+portapapeles|"
        r"mis\s+ultimas\s+copias)")
def _historial(m, ciudad, ahora):
    return Llamada("historial_portapapeles", {"cantidad": 10})


@_regla(r"(?:lee(?:me)?|dime)\s+(?:lo|el\s+texto)\s+(?:que\s+tengo\s+)?(?:seleccionado|marcado)|lee(?:me)?\s+la\s+seleccion|"
        r"leeme\s+esto")
def _leer(m, ciudad, ahora):
    return Especial("leer_seleccion")


@_regla(r"(?:modo\s+)?dictado|dicta(?:me)?|escribe\s+lo\s+que\s+(?:te\s+)?(?:digo|dicto|diga)|quiero\s+dictar")
def _dictar(m, ciudad, ahora):
    return Especial("dictar")


# ---------- pomodoro, recordatorios, temporizadores ----------

@_regla(r"pausa(?:r)?\s+(?:el\s+)?pomodoro")
def _pausar_pomodoro(m, ciudad, ahora):
    return Llamada("pausar_pomodoro")


@_regla(r"(?:sigue|reanuda|continua)\s+(?:con\s+)?(?:el\s+)?pomodoro")
def _seguir_pomodoro(m, ciudad, ahora):
    return Llamada("pausar_pomodoro", {"reanudar": True})


@_regla(r"(?:deten|para|termina|cancela|quita|apaga)\s+(?:el\s+)?pomodoro")
def _detener_pomodoro(m, ciudad, ahora):
    return Llamada("detener_pomodoro")


@_regla(r"cuanto\s+(?:le\s+)?(?:queda|falta)\s+(?:del|al|para\s+el)\s+pomodoro|como\s+va\s+el\s+pomodoro")
def _estado_pomodoro(m, ciudad, ahora):
    return Llamada("estado_pomodoro")


def _hhmm(cuando: datetime) -> str:
    if cuando.second or cuando.microsecond:  # el programador anda por minuto: nunca antes de lo pedido
        cuando = cuando.replace(second=0, microsecond=0) + timedelta(minutes=1)
    return f"{cuando:%H:%M}"


@_regla(r"(?:recuerdame|avisame)\s+en\s+(?P<n>" + _NUM + r")\s+(?P<u>minutos?|horas?|hora)(?:\s+(?:que\s+|de\s+|para\s+)?(?P<x>.+))?",
        r"(?:recuerdame|avisame)\s+en\s+(?P<media>media\s+hora|un\s+cuarto\s+de\s+hora)(?:\s+(?:que\s+|de\s+|para\s+)?(?P<x>.+))?")
def _recordar_en(m, ciudad, ahora):
    minutos = (30 if "media" in m.plano("media") else 15) if m.plano("media") else \
        _numero(m.plano("n")) * (60 if m.plano("u").startswith("hora") else 1)
    tarea = m["x"] or f"El aviso de {minutos:g} minutos que pidió el usuario."
    return Llamada("programar_tarea", {"hora": _hhmm(ahora + timedelta(minutes=minutos)), "tarea": tarea},
                   f"Listo, te aviso en {minutos:g} minutos.")


@_regla(r"pon(?:me)?\s+(?:un\s+)?(?:temporizador|timer|cronometro)\s+(?:de|por|para)\s+(?P<n>" + _NUM + r")\s+(?P<u>minutos?|horas?|hora)")
def _temporizador(m, ciudad, ahora):
    minutos = _numero(m.plano("n")) * (60 if m.plano("u").startswith("hora") else 1)
    return Llamada("programar_tarea", {"hora": _hhmm(ahora + timedelta(minutes=minutos)),
                                       "tarea": f"Se cumplió el temporizador de {minutos:g} minutos."},
                   f"Listo, temporizador de {minutos:g} minutos.")


@_regla(r"(?:recuerdame|avisame|pon(?:me)?\s+(?:una\s+)?alarma)\s+(?:a|para)\s+las\s+(?P<h>\d{1,2})(?:[:.](?P<mi>\d{2}))?"
        r"(?:\s+(?:de\s+la\s+|en\s+la\s+)?(?P<p>manana|tarde|noche))?(?:\s+(?:que\s+|de\s+|para\s+)?(?P<x>.+))?")
def _recordar_a_las(m, ciudad, ahora):
    hora, minuto = int(m.plano("h")), int(m.plano("mi") or 0)
    if hora > 23 or minuto > 59:
        return None
    if m.plano("p") in ("tarde", "noche") and hora < 12:
        hora += 12
    elif not m.plano("p") and hora < 12 and (hora, minuto) <= (ahora.hour, ahora.minute) and hora + 12 > ahora.hour \
            and "alarma" not in m.m.group(0):
        hora += 12  # «avísame a las 5» dicho a las 14:00 son las 17:00; una alarma «a las 7:30» es de mañana
    tarea = m["x"] or "La alarma que pidió el usuario."
    return Llamada("programar_tarea", {"hora": f"{hora:02d}:{minuto:02d}", "tarea": tarea},
                   f"Listo, te aviso a las {hora:02d}:{minuto:02d}.")


# ---------- notas, modos, multimedia ----------

@_regla(r"(?:anota|apunta|toma\s+nota)(?:\s+(?:que|de))?\s+(?P<x>.{3,})")
def _anotar(m, ciudad, ahora):
    if re.search(r"\bme\s+(?:gusta|encanta|carga|molesta)\b|\bprefiero\b", m.plano("x")):
        return None  # un gusto: lo anota personalidad.gusto_dicho y lo conversa el cerebro
    return Llamada("anotar", {"titulo": "Notas rápidas", "contenido": f"- {ahora:%Y-%m-%d %H:%M} · {m['x']}"}, "Anotado.")


_PERFILES = {"gamer": "gamer", "gaming": "gamer", "juego": "gamer", "juegos": "gamer", "videojuegos": "gamer",
             "silencioso": "silencioso", "silencio": "silencioso", "dormir": "silencioso", "maximo": "maximo",
             "maximo rendimiento": "maximo", "render": "maximo", "renderizar": "maximo", "equilibrado": "equilibrado",
             "normal": "equilibrado"}


@_regla(r"(?:activa|pon|cambia\s+a|entra\s+en|pasa\s+a)?\s*(?:el\s+)?(?:perfil|modo)\s+(?:de\s+|para\s+)?(?P<p>" +
        "|".join(sorted(_PERFILES, key=len, reverse=True)) + r")(?:\s+del\s+pc)?",
        r"(?P<jugar>voy\s+a\s+jugar|vamos\s+a\s+jugar|a\s+jugar)",
        r"(?P<fin>(?:ya\s+)?termine\s+de\s+jugar|deje\s+de\s+jugar|sal(?:ir|te)?\s+del\s+modo\s+(?:gamer|gaming|juego))",
        r"voy\s+a\s+(?P<render>renderizar|entrenar)(?:\s+.{1,30})?")
def _perfil(m, ciudad, ahora):
    perfil = ("gamer" if m.plano("jugar") else "equilibrado" if m.plano("fin") else "maximo" if m.plano("render")
              else _PERFILES[re.sub(r"\s+", " ", m.plano("p"))])
    return Llamada("perfil_rendimiento", {"perfil": perfil})


@_regla(r"(?:activa|pon|cambia\s+a|entra\s+en)\s+(?:el\s+)?modo\s+(?P<x>(?!local\b|gemini\b|claude\b|axi\b|axiom\b|dictado\b|centinela\b)[\w ]{3,25})")
def _modo(m, ciudad, ahora):
    return Llamada("modo", {"nombre": m["x"]})


@_regla(r"(?:abre(?:me)?\s+(?:la\s+app\s+de\s+)?youtube\s+music\s+y\s+)?(?:pon(?:e|me|le)?|ponga|reproduce|toca)\s+"
        r"(?:la\s+cancion\s+|el\s+tema\s+|el\s+album\s+|(?:un\s+poco\s+de\s+|un\s+tema\s+de\s+)?musica\s+de\s+|algo\s+de\s+|a\s+)(?P<x>.{2,60})",
        r"(?:abre(?:me)?\s+(?:la\s+app\s+de\s+)?youtube\s+music\s+y\s+)?reproduce\s+(?P<x>.{2,60})",
        r"abre(?:me)?\s+(?:la\s+app\s+de\s+)?youtube\s+music\s+y\s+pon(?:e|me|le)?\s+(?P<x>.{2,60})",
        r"pon(?:e|me)?\s+(?P<x>.{2,60}?)\s+en\s+youtube(?P<yt>\s+music)?")
def _reproducir(m, ciudad, ahora):
    if re.search(r"\s(?:a\s+la\s+cola|despues|al\s+final(?:\s+de\s+la\s+cola)?)$", m.plano("x")):
        return None  # «pon X a la cola»: lo ve _a_la_cola
    if re.search(r"en\s+youtube(?!\s+music)", m.m.group(0)):  # un video: el navegador
        return Llamada("reproducir", {"busqueda": m["x"], "donde": "youtube"})
    return Especial("ytm_reproducir", m["x"])  # la app de YouTube Music si está conectada; si no, el navegador


@_regla(r"(?:agrega|anade|mete|pon)(?:me)?\s+(?P<x>.{2,60}?)\s+(?:a\s+la\s+cola|(?:para\s+)?despues|al\s+final(?:\s+de\s+la\s+cola)?)")
def _a_la_cola(m, ciudad, ahora):
    # Como en la app: «a la cola» va al final; «después» suena a continuación de la actual.
    return Especial("ytm_siguiente" if m.m.group(0).rstrip().endswith("despues") else "ytm_al_final", m["x"])


@_regla(r"(?:dale|pon(?:le)?|marca(?:la)?\s+con)\s+(?:un\s+)?(?:like|me\s+gusta)(?:\s+a\s+esta\s+cancion)?|me\s+gusta\s+esta\s+cancion")
def _like(m, ciudad, ahora):
    return Especial("ytm_control", "me_gusta")


@_regla(r"(?:dale|pon(?:le)?)\s+(?:un\s+)?(?:dislike|no\s+me\s+gusta)(?:\s+a\s+esta\s+cancion)?|no\s+me\s+gusta\s+esta\s+cancion")
def _dislike(m, ciudad, ahora):
    return Especial("ytm_control", "no_me_gusta")


@_regla(r"(?:mezcla|revuelve)(?:\s+la\s+(?:cola|musica|lista))?|(?:pon\s+el\s+)?modo\s+aleatorio|aleatorio")
def _aleatorio(m, ciudad, ahora):
    return Especial("ytm_control", "aleatorio")


@_regla(r"repite\s+(?P<q>esta\s+cancion|la\s+cancion|todo|la\s+lista|la\s+cola)|(?P<no>no\s+repitas|deja\s+de\s+repetir|sin\s+repetir)")
def _repetir(m, ciudad, ahora):
    return Especial("ytm_repetir", "no" if m.plano("no") else "una" if "cancion" in m.plano("q") else "todo")


@_regla(r"(?P<a>adelanta|avanza|retrocede|devuelve)(?:la|lo)?\s+(?P<n>" + _NUM + r")\s+(?P<u>segundos?|minutos?)")
def _saltar(m, ciudad, ahora):
    segundos = _numero(m.plano("n")) * (60 if m.plano("u").startswith("minuto") else 1)
    return Especial("ytm_tiempo", f"{'adelantar' if m.plano('a') in ('adelanta', 'avanza') else 'retroceder'}:{segundos:g}")


@_regla(r"prepara\s+youtube\s+music|conecta(?:te\s+a|\s+con)?\s+youtube\s+music|activa\s+el\s+control\s+de\s+youtube\s+music")
def _preparar_ytm(m, ciudad, ahora):
    return Especial("ytm_preparar")


@_regla(r"(?:sube|aumenta)\s+la\s+velocidad(?:\s+del\s+video)?|(?:video\s+)?mas\s+rapido")
def _mas_rapido(m, ciudad, ahora):
    return Llamada("velocidad_video", {"sentido": "mas"})


@_regla(r"(?:baja|disminuye)\s+la\s+velocidad(?:\s+del\s+video)?|(?:video\s+)?mas\s+lento")
def _mas_lento(m, ciudad, ahora):
    return Llamada("velocidad_video", {"sentido": "menos"})


# ---------- cámara, texto en pantalla, audio, reuniones, telegram ----------

@_regla(r"que\s+(?:ves|tengo|hay)\s+en\s+(?:la\s+)?(?:camara|webcam)|mirame|mira(?:me)?\s+por\s+la\s+camara|"
        r"(?:mira|revisa|lee)\s+(?:esto|lo\s+que\s+tengo)\s+(?:en|por|con)\s+la\s+camara|que\s+tengo\s+en\s+la\s+mano")
def _camara(m, ciudad, ahora):
    return Llamada("camara_web", {"pregunta": m.original})


@_regla(r"(?P<v>lee|extrae|copia|saca)(?:me)?\s+el\s+texto\s+de\s+(?:la\s+|mi\s+|esta\s+)?pantalla|ocr(?:\s+de\s+la\s+pantalla)?")
def _ocr(m, ciudad, ahora):
    return Llamada("ocr_pantalla_o_pdf", {"ruta_o_region": "", "copiar": m.plano("v") in ("copia", "extrae", "saca")})


# «Deshaz eso» (axiom/deshacer.py): lo último que AXIOM cambió.
@_regla(r"(?:deshaz|deshacer|deshace)(?:\s+(?:eso|lo\s+ultimo|el\s+ultimo\s+cambio))?", r"vuelve\s+(?:eso\s+)?atras")
def _deshacer(m, ciudad, ahora):
    return Llamada("deshacer_ultimo")


# Huella de voz (axiom/voz/huella.py): «aprende mi voz», «olvida mi voz».
@_regla(r"(?:aprende|aprend[eé]te|memoriza|reconoce)\s+(?:mi|mi\s+propia)\s+voz")
def _aprender_mi_voz(m, ciudad, ahora):
    return Llamada("mi_voz", {"accion": "aprender"})


@_regla(r"(?:olvida|borra)\s+(?:mi\s+voz|mi\s+huella(?:\s+de\s+voz)?)")
def _olvidar_mi_voz(m, ciudad, ahora):
    return Llamada("mi_voz", {"accion": "olvidar"})


# «Muestra números» y «clic 3» (axiom/numeros.py, idea de opensky): por voz es lo más rápido para apretar un botón.
@_regla(r"(?:muestra(?:me)?|pon(?:me)?|ensena(?:me)?)\s+(?:los\s+)?numeros(?:\s+(?:en\s+(?:la\s+)?pantalla|de\s+los\s+botones))?")
def _mostrar_numeros(m, ciudad, ahora):
    return Llamada("mostrar_numeros")


@_regla(r"(?:haz\s+)?(?:clic|click|clik|aprieta|presiona|pulsa)\s+(?:en\s+)?(?:el\s+)?(?:numero\s+)?(?P<n>\d{1,2}|" +
        "|".join(sorted((k for k, v in _NUMEROS.items() if isinstance(v, int) and v <= 48), key=len, reverse=True)) + ")")
def _clic_numero(m, ciudad, ahora):
    n = m.plano("n").lower()
    return Llamada("clic_numero", {"numero": int(n) if n.isdigit() else _NUMEROS[n]})


@_regla(r"(?:manda(?:me)?|envia(?:me)?|pasa(?:me)?)\s+(?:la\s+(?:ultima\s+)?captura|el\s+(?:ultimo\s+)?pantallazo)\s+"
        r"(?:a|al|por)\s+(?:mi\s+)?telegram")
def _captura_a_telegram(m, ciudad, ahora):
    return Llamada("enviar_a_telegram", {"ruta": "ultima_captura"})


@_regla(r"(?:pasa|cambia|pon|manda)\s+(?:el\s+)?(?:audio|sonido)\s+a\s+(?:los\s+|las\s+|el\s+|la\s+)?(?P<x>[\w .()-]{3,40})")
def _salida_audio(m, ciudad, ahora):
    return Llamada("cambiar_dispositivo_audio", {"dispositivo": m["x"], "tipo": "salida"})


@_regla(r"(?:usa|cambia|pon)\s+el\s+microfono\s+(?:a|de|del)\s+(?:los\s+|las\s+|el\s+|la\s+)?(?P<x>[\w .()-]{3,40})")
def _entrada_audio(m, ciudad, ahora):
    return Llamada("cambiar_dispositivo_audio", {"dispositivo": m["x"], "tipo": "entrada"})


@_regla(r"(?:graba|empieza\s+a\s+grabar|inicia\s+la\s+grabacion\s+de)\s+(?:la\s+|esta\s+)?reunion(?:\s+(?:de|sobre)\s+(?P<x>.{3,40}))?")
def _grabar_reunion(m, ciudad, ahora):
    return Llamada("grabar_reunion", {"accion": "iniciar", "titulo": m["x"] or "Reunión"})


@_regla(r"(?:deten|para|termina|corta)\s+(?:la\s+grabacion(?:\s+de\s+la\s+reunion)?|(?:de\s+grabar\s+)?la\s+reunion)")
def _detener_reunion(m, ciudad, ahora):
    return Llamada("grabar_reunion", {"accion": "detener"})


# ---------- modo centinela (axiom/vigia.py) ----------

@_regla(r"(?:activa|enciende|pon|prende|entra\s+en)\s+(?:el\s+)?modo\s+centinela|modo\s+centinela(?:\s+activado)?|"
        r"me\s+voy|(?:quedate|queda\s+te)\s+vigilando|vigila(?:me)?\s+(?:el\s+pc|todo)(?:\s+mientras\s+no\s+estoy)?")
def _centinela_on(m, ciudad, ahora):
    return Llamada("modo_centinela", {"activar": True})


@_regla(r"(?:desactiva|apaga|quita|saca|sal\s+del)\s+(?:el\s+)?modo\s+centinela|ya\s+volvi|volvi|ya\s+llegue|"
        r"ya\s+estoy\s+(?:aca|aqui|de\s+vuelta)")
def _centinela_off(m, ciudad, ahora):
    return Llamada("modo_centinela", {"activar": False})


@_regla(r"como\s+va\s+todo|(?:estado|panel)\s+del\s+(?:modo\s+)?centinela|que\s+(?:esta\s+)?vigilando")
def _centinela_estado(m, ciudad, ahora):
    return Llamada("estado_centinela")


# ---------- calculadora ----------

_OPERACIONES = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
                ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _evaluar(nodo):
    if isinstance(nodo, ast.Expression):
        return _evaluar(nodo.body)
    if isinstance(nodo, ast.Constant) and isinstance(nodo.value, (int, float)):
        return nodo.value
    if isinstance(nodo, ast.BinOp) and type(nodo.op) in _OPERACIONES:
        izq, der = _evaluar(nodo.left), _evaluar(nodo.right)
        if isinstance(nodo.op, ast.Pow) and abs(der) > 100:
            raise ValueError("potencia muy grande")
        return _OPERACIONES[type(nodo.op)](izq, der)
    if isinstance(nodo, ast.UnaryOp) and type(nodo.op) in _OPERACIONES:
        return _OPERACIONES[type(nodo.op)](_evaluar(nodo.operand))
    if isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and nodo.func.id == "sqrt" and len(nodo.args) == 1:
        return math.sqrt(_evaluar(nodo.args[0]))
    raise ValueError("no es una cuenta")


def calcular(expresion: str) -> float:
    """«25 por 4 más 3», «el 15 por ciento de 200», «raíz de 81», «2,5 x 4» -> número. ValueError si no es una cuenta."""
    e = plano(expresion)
    e = re.sub(r"\b(\d{1,3}(?:\.\d{3})+)(?!\d)", lambda m: m.group(1).replace(".", ""), e)  # 1.000.000 (miles)
    e = re.sub(r"(\d),(\d)", r"\1.\2", e)  # decimal con coma
    for palabra, simbolo in ((r"(\d+(?:\.\d+)?)\s*(?:%|por\s*ciento)\s+de\b", r"(\1/100)*"), (r"\bel\b", ""),
                             (r"\braiz(?:\s+cuadrada)?\s+de\s+(\d+(?:\.\d+)?)", r"sqrt(\1)"), (r"\bmas\b", "+"),
                             (r"\bmenos\b", "-"), (r"\bmultiplicado\s+por\b|\bpor\b|\bx\b|×", "*"),
                             (r"\bdividido\s+(?:en|por|entre)\b|\bentre\b|÷", "/"), (r"\belevado\s+a\b|\^", "**"),
                             (r"\bal\s+cuadrado\b", "**2"), (r"\bal\s+cubo\b", "**3")):
        e = re.sub(palabra, simbolo, e)
    if not re.fullmatch(r"[\d\s.+\-*/()%sqrt]+", e) or not re.search(r"\d", e):
        raise ValueError("no es una cuenta")
    return float(_evaluar(ast.parse(e.strip(), mode="eval")))


def en_palabras(numero: float) -> str:
    """12.345,6 al estilo chileno; los enteros sin decimales."""
    if abs(numero - round(numero)) < 1e-9:
        return f"{round(numero):,}".replace(",", ".")
    return f"{numero:,.4f}".rstrip("0").rstrip(".").replace(",", "X").replace(".", ",").replace("X", ".")


@_regla(r"(?:cuanto\s+(?:es|son|da)|calcula(?:me)?|cuanto\s+seria)\s+(?P<x>.{1,60})")
def _calcular(m, ciudad, ahora):
    try:
        return f"Son {en_palabras(calcular(m.plano('x')))}."
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
        return None  # «cuánto es el pasaje a Valparaíso»: para el cerebro
