"""Ventanas de la HUD que aparecen según lo que le pides a AXIOM. El núcleo emite el evento «ventana» y la HUD la abre.

Tres caminos:
  - pedido directo (determinista, sin esperar al cerebro): «Axi, ponme el calendario», «muéstrame mis correos no
    leídos», «pon el clima», «cierra el correo»;
  - por contexto: si preguntas algo de un tema («¿va a llover?», «¿qué tengo mañana?») o el cerebro usa una
    herramienta de ese tema, la ventana aparece junto con la respuesta (la HUD usa ventanas_de y VENTANA_DE_HERRAMIENTA);
  - herramientas (mostrar_calendario, mostrar_correos, mostrar_ventana) para lo que el cerebro entiende de otra forma."""
import re
from datetime import date
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta

_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre")
NOMBRES = {"calendario": "el calendario", "correo": "el correo", "clima": "el clima", "pc": "el estado del PC",
           "discos": "los discos", "procesos": "los procesos", "modelo": "el modelo local", "pomodoro": "el pomodoro",
           "camara": "la cámara", "noticias": "las noticias", "mercado": "el gráfico del mercado",
           "todas": "todas las ventanas"}  # mercado y todas: solo para cerrar (el mercado lo abre la bienvenida)
SOLO_CERRAR = ("mercado", "todas")
_LLAMADO = r"^\W*(?:(?:hola|oye|ey|eh|ok)\W+)?(?:(?:axi|axiom|axi[oó]n)\W+)?(?:me\s+)?"
_VER = r"(?:mu[eé]stra(?:me)?|pon(?:me|e)?|abre(?:me)?|ens[eé][ñn]a(?:me)?|despliega|ver)\s+"
_CERRAR = r"(?:cierra|quita|oculta|saca|esconde)\s+"
# Qué se nombra justo después del verbo, y qué puede venir después (si sigue otra cosa, es un pedido para el cerebro:
# «pon una reunión en el calendario» o «abre el correo de Juan» no abren ventanas).
_OBJETOS = {
    "calendario": (r"(?:el\s+|mi\s+)?(?:calendario|agenda)\b", r""),
    "correo": (r"(?:el\s+|mi\s+|mis\s+|los\s+|la\s+)?(?:correos?|mails?|e-?mails?|gmail|bandeja(?:\s+de\s+entrada)?)",
               r"(?:\s+(?:no\s+le[ií]dos|sin\s+leer|nuevos|le[ií]dos|todos|en\s+pantalla|por\s+favor))*\W*$"),
    "clima": (r"(?:el\s+)?(?:clima|tiempo|pron[oó]stico(?:\s+del\s+tiempo)?)",
              r"(?:\s+(?:de\s+hoy|de\s+mañana|de\s+la\s+semana|en\s+pantalla|por\s+favor))*\W*$"),
    "pc": (r"(?:el\s+|la\s+|las\s+)?(?:estado\s+del\s+(?:pc|computador|equipo)|monitor\s+del\s+(?:pc|sistema)|temperaturas?)",
           r"(?:\s+(?:del\s+(?:pc|computador|equipo|cpu|procesador)|de\s+la\s+gpu|en\s+pantalla|por\s+favor))*\W*$"),
    "discos": (r"(?:los\s+|el\s+|mis\s+)?(?:discos?|espacio(?:\s+(?:en|de)\s+(?:los\s+)?discos?)?|almacenamiento)",
               r"(?:\s+(?:libre|en\s+pantalla|por\s+favor))*\W*$"),
    "procesos": (r"(?:los\s+)?procesos", r"(?:\s+(?:que\s+m[aá]s\s+consumen|en\s+pantalla|por\s+favor))*\W*$"),
    "modelo": (r"(?:el\s+)?(?:estado\s+del\s+)?modelo\s+local", r"(?:\s+(?:en\s+pantalla|por\s+favor))*\W*$"),
    "pomodoro": (r"(?:el\s+|un\s+)?pomodoro", r"(?:\s+(?:en\s+pantalla|por\s+favor))*\W*$"),
    # Nunca por contexto (no está en _TEMAS): la cámara se enciende solo si la pides.
    "camara": (r"(?:la\s+|mi\s+)?(?:c[aá]mara(?:\s+web)?|webcam)", r"(?:\s+(?:en\s+pantalla|en\s+vivo|por\s+favor))*\W*$"),
    # «cierra las ventanas» a secas va al cerebro: pueden ser tus programas.
    "todas": (r"(?:(?:todos\s+)?(?:los\s+)?widgets?|(?:todas\s+)?(?:las\s+)?ventanas\s+de\s+axiom)",
              r"(?:\s+(?:de\s+(?:la\s+)?pantalla|en\s+pantalla|abiert[ao]s|por\s+favor))*\W*$"),
}
_PROXIMO = re.compile(r"\b(?:pr[oó]ximo\s+mes|mes\s+que\s+viene|siguiente\s+mes)\b", re.I)
MAX_PALABRAS = 10

# Por contexto: de qué habla el pedido (una ventana por tema). «temperatura» sola es del PC, el clima pide afuera.
_TEMAS = {
    "calendario": r"\b(?:agenda|calendario|qu[eé]\s+tengo\s+(?:hoy|mañana|el|esta|este|para)|mis\s+eventos)\b",
    "correo": r"\b(?:correos?|mails?|e-?mails?|gmail|bandeja\s+de\s+entrada)\b",
    "clima": r"\b(?:clima|pron[oó]stico|llover|lluvia|llueve|hace\s+(?:calor|fr[ií]o)|paraguas|temperatura\s+afuera)\b",
    "pc": r"\b(?:cpu|gpu|procesador|tarjeta\s+de\s+video|temperaturas?\s+(?:del|de\s+la)\s+(?:pc|cpu|gpu|computador|equipo|procesador)|rendimiento\s+del\s+(?:pc|equipo))\b",
    "discos": r"\b(?:discos?|espacio\s+libre|espacio\s+en\s+(?:el\s+)?disco|almacenamiento|cu[aá]nto\s+espacio)\b",
    "procesos": r"\b(?:procesos?|qu[eé]\s+(?:me\s+)?est[aá]\s+consumiendo|qu[eé]\s+consume|programas\s+abiertos)\b",
    "modelo": r"\b(?:modelo\s+local|llama|tokens?\s+por\s+segundo|tok/s|servidor\s+local)\b",
    "pomodoro": r"\bpomodoro\b",
}
# Si el cerebro usa una de estas herramientas, la ventana de su tema aparece con la respuesta.
VENTANA_DE_HERRAMIENTA = {
    "agenda": "calendario", "buscar_eventos": "calendario", "crear_evento": "calendario", "editar_evento": "calendario",
    "borrar_evento": "calendario", "buscar_gmail": "correo", "leer_gmail": "correo", "no_leidos_gmail": "correo",
    "clima": "clima", "estado_gpu": "pc", "procesos": "procesos", "noticias": "noticias",
}


def mes_nombrado(texto: str, hoy: date | None = None) -> str:
    """«…de diciembre» -> «2026-12». Un mes que ya pasó este año es el del año que viene. Nada -> «»."""
    hoy = hoy or date.today()
    if _PROXIMO.search(texto):
        return f"{hoy.year + hoy.month // 12}-{hoy.month % 12 + 1:02d}"
    for numero, nombre in enumerate(_MESES, 1):
        if re.search(rf"\b{nombre}\b", texto, re.I):
            return f"{hoy.year + (numero < hoy.month)}-{numero:02d}"
    return ""


def _dato(nombre: str, texto: str, hoy: date | None) -> str:
    if nombre == "calendario":
        return mes_nombrado(texto, hoy)
    if nombre == "correo":
        if re.search(r"no\s+le[ií]dos|sin\s+leer|nuevos", texto, re.I):
            return "no_leidos"
        return "todos" if re.search(r"\b(?:le[ií]dos|todos)\b", texto, re.I) else ""
    return ""


def pedido_de_ventana(texto: str, hoy: date | None = None) -> tuple[str, str, str] | None:
    """(ventana, «mostrar» o «cerrar», dato) si es un pedido directo de una ventana; si no, None (va al cerebro).
    dato: el mes del calendario («AAAA-MM»), el filtro del correo («no_leidos» o «todos»), o «»."""
    if len(texto.split()) > MAX_PALABRAS:
        return None
    for nombre, (objeto, cola) in _OBJETOS.items():
        if re.search(_LLAMADO + _CERRAR + objeto + cola, texto, re.I):
            return nombre, "cerrar", ""
        if nombre not in SOLO_CERRAR and re.search(_LLAMADO + _VER + objeto + cola, texto, re.I):
            return nombre, "mostrar", _dato(nombre, texto, hoy)
    return None


def ventanas_de(texto: str) -> set[str]:
    """Las ventanas cuyo tema toca el pedido (aparecen junto con la respuesta)."""
    return {nombre for nombre, patron in _TEMAS.items() if re.search(patron, texto or "", re.I)}


class Ventanas:
    def __init__(self, bus):
        self._bus = bus

    def _emitir(self, nombre: str, cerrar: bool, **datos) -> str:
        self._bus.emitir("ventana", nombre=nombre, accion="cerrar" if cerrar else "mostrar", **datos)
        return f"Cerré {NOMBRES[nombre]}." if cerrar else f"Listo: {NOMBRES[nombre]} está en pantalla."

    @herramienta(riesgo="seguro")
    def mostrar_calendario(self, fecha: Annotated[str, "Mes AAAA-MM o día AAAA-MM-DD que mostrar; vacío = hoy"] = "",
                           cerrar: Annotated[bool, "true = cerrar el calendario de la pantalla"] = False) -> str:
        """Pone en pantalla el calendario mensual del usuario con sus eventos de Google Calendar (o lo cierra).
        Úsala cuando pida ver su calendario o su agenda del mes."""
        if fecha and not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", fecha.strip()):
            raise ValueError(f"Fecha «{fecha}» inválida: usa AAAA-MM o AAAA-MM-DD.")
        return self._emitir("calendario", cerrar, fecha=fecha.strip())

    @herramienta(riesgo="seguro")
    def mostrar_correos(self, filtro: Annotated[str, "no_leidos o todos"] = "no_leidos",
                        cerrar: Annotated[bool, "true = cerrar la ventana de correo"] = False) -> str:
        """Pone en pantalla la ventana de correo (Gmail) con la lista de correos no leídos o todos (o la cierra).
        Úsala cuando pida ver sus correos o su bandeja."""
        if filtro not in ("no_leidos", "todos"):
            raise ValueError("filtro debe ser no_leidos o todos.")
        return self._emitir("correo", cerrar, filtro=filtro)

    @herramienta(riesgo=lambda a, _c: "preguntar" if a.get("ventana") == "camara" and not a.get("cerrar") else "seguro")
    def mostrar_ventana(self, ventana: Annotated[str, "clima, pc (uso y temperatura de CPU y GPU), discos, procesos, "
                                                      "modelo (el modelo local), pomodoro, camara (video en vivo), "
                                                      "noticias (tus portales); para cerrar también calendario, correo, "
                                                      "mercado (el gráfico de la bienvenida) o todas"],
                        cerrar: Annotated[bool, "true = cerrarla"] = False) -> str:
        """Pone en pantalla una ventana de información (o la cierra): el clima, el estado del PC, el espacio en
        discos, los procesos que más consumen, el estado del modelo local, el pomodoro, la cámara en vivo o las
        noticias de tus portales. Cierra cualquier ventana o widget de AXIOM; ventana=todas + cerrar=true las cierra
        todas de una vez («cierra los widgets»)."""
        if ventana not in NOMBRES:
            raise ValueError("ventana debe ser clima, pc, discos, procesos, modelo, pomodoro, camara o noticias "
                             "(para cerrar también calendario, correo, mercado o todas).")
        if not cerrar and ventana in ("calendario", "correo", *SOLO_CERRAR):
            raise ValueError(f"Para mostrar {NOMBRES[ventana]} usa " + {"calendario": "mostrar_calendario.",
                             "correo": "mostrar_correos."}.get(ventana, "otra herramienta: aquí solo se puede cerrar."))
        return self._emitir(ventana, cerrar)

    @herramienta(riesgo="seguro")
    def mostrar_en_pantalla(self, archivos: Annotated[str, "Rutas separadas por «;»; vacío = lo último que generó ComfyUI"] = "",
                            cuantas: Annotated[int, "Con archivos vacío: cuántas de las últimas (1 = la última)"] = 1,
                            tipo: Annotated[str, "Con archivos vacío: imagen, video, audio o vacío (cualquiera)"] = "",
                            cerrar: Annotated[bool, "true = cerrar el visor y parar lo que suene en él y en el chat"] = False) -> str:
        """Muestra en GRANDE en la pantalla del PC (el visor de AXIOM, y queda en el chat) imágenes, videos o audios:
        lo último que generó ComfyUI o los archivos que digas; los videos y audios se pueden reproducir ahí. Úsala con
        «muéstramela», «ábrela», «en pantalla», «en grande», «quiero verla». Nunca generes otra imagen para mostrar una
        que ya existe. Con cerrar=true cierra lo que mostró («cierra la imagen», «cierra el audio que escuchamos»):
        nunca uses la herramienta cerrar para eso (cierra ventanas de otros programas)."""
        from axiom import vigia

        if cerrar:
            if not getattr(self, "_mostrado", None):
                return "No encontré nada abierto en el visor de AXIOM."  # al cerebro: quizás era otra ventana
            self._mostrado = []
            self._bus.emitir("mostrar", archivos=[], cerrar=True)
            return "Cerré lo que te estaba mostrando."
        if archivos.strip():
            rutas = [Path(p.strip().strip('"')).expanduser() for p in archivos.split(";") if p.strip()]
            faltan = [str(r) for r in rutas if not r.is_file()]
            if faltan:
                raise ValueError(f"No encontré: {', '.join(faltan)}. Revisa la ruta con listar_carpeta.")
            otros = [r.name for r in rutas if r.suffix.lower() not in vigia.MEDIOS]
            if otros:
                raise ValueError(f"Solo muestro imágenes, videos o audios; esto no: {', '.join(otros)}.")
            elegidos = [str(r) for r in rutas]
        else:
            if tipo not in ("", "imagen", "video", "audio"):
                raise ValueError("tipo debe ser imagen, video, audio o vacío.")
            elegidos = vigia.ultimos_generados(max(1, min(int(cuantas), 12)), tipo)
            if not elegidos:
                raise ValueError(f"No encontré {tipo or 'nada'} generado con ComfyUI en {vigia.COMFY_SALIDA}.")
        self._mostrado = elegidos
        self._bus.emitir("mostrar", archivos=elegidos, grande=True)
        return "Te lo muestro en pantalla: " + ", ".join(Path(r).name for r in elegidos) + "."
