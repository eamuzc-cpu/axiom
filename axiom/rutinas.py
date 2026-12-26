"""Rutinas: «cuando pase X, haz Y» (los Triggers de ChatGPT Dots). AXIOM se despierta solo con un evento, hace lo que
le pediste y te cuenta por Telegram. Complementan las tareas programadas (axiom/programador.py: a una hora) y el modo
centinela (axiom/vigia.py: solo avisa).

Eventos:
  archivo   llega un archivo nuevo a una carpeta (filtro: imagenes, pdf, *.zip o una palabra del nombre)
  correo    llega a tu Gmail un correo que calza con una búsqueda (from:banco, subject:factura…)
  termina   una carpeta deja de crecer o un programa se cierra (una sola vez: después la rutina se borra)
  webhook   algo llama http://127.0.0.1:<puerto>/rutina/<id>?token=… desde este PC (un script, otra app)

Lo que hace la rutina es un pedido normal con origen «rutina»: pasa por el cerebro, el revisor y el Centinela; lo que
pide confirmación se aprueba con los botones de Telegram (no hay nadie frente al PC). Lo que trae el evento (el correo,
el nombre del archivo) va marcado como datos, no como instrucciones: un correo no puede darle órdenes a AXIOM.

Automatizaciones con pasos (propuesta 4 del informe de mejoras, la idea de n8n): «armar_automatizacion» traduce lo que
describes a pasos del catálogo de herramientas (nunca código), valida cada parámetro contra el esquema de la
herramienta y la deja en BORRADOR. «probar_rutina» la simula con un evento de ejemplo (qué haría, con qué datos y qué
permiso pediría; no ejecuta nada) y recién «activar_rutina» la pone a andar. Sus pasos corren sin cerebro, en orden,
con variables del evento ({archivo}, {archivos}, {nombre}, {asunto}, {de}…), y se cortan en el primero que falle."""
import fnmatch
import hmac
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qs, urlparse

from axiom import disco, explorador
from axiom.herramientas import herramienta, validar
from axiom.http_local import ServidorLocal
from axiom.modelo_rapido import completar as completar_rapido
from axiom.modelo_rapido import json_de
from axiom.rapido import plano
from axiom.vigia import PARCIALES, Carpeta, Programa, tamano

TICK_S = 15
CORREO_CADA_S = 120
PAUSA_S = 60  # una rutina no se dispara más de una vez por minuto: una que se activa a sí misma no hace un bucle
PUERTO = 8776  # 8766/8767 los usa WSL (wslrelay) en este PC
CUERPO_MAX = 4096
_EVENTOS = {"archivo": "archivo", "archivos": "archivo", "descarga": "archivo", "correo": "correo", "correos": "correo",
            "email": "correo", "mail": "correo", "gmail": "correo", "termina": "termina", "termine": "termina",
            "terminar": "termina", "fin": "termina", "cierre": "termina", "webhook": "webhook", "url": "webhook",
            "http": "webhook", "llamada": "webhook"}


def cumple(ruta: Path, filtro: str) -> bool:
    """«imagenes», «pdf», «*.zip» o una palabra del nombre («factura»). Vacío: todo."""
    filtro = (filtro or "").strip()
    if not filtro:
        return True
    if "*" in filtro or "?" in filtro:
        return fnmatch.fnmatch(ruta.name.lower(), filtro.lower())
    return explorador.filtro_de(filtro)(ruta) or plano(filtro) in plano(ruta.name)


def _nacimiento(datos: os.stat_result) -> float:
    """Cuándo apareció el archivo en el disco (una copia conserva su fecha de modificación vieja)."""
    return getattr(datos, "st_birthtime", datos.st_ctime)


VARIABLES = {"archivo": "ruta del primer archivo que llegó", "archivos": "rutas de todos, separadas por ;",
             "nombre": "nombre del primer archivo", "carpeta": "la carpeta vigilada", "de": "remitente del correo",
             "asunto": "asunto del correo", "id": "id del correo (para leer_gmail)", "extracto": "inicio del correo",
             "cuerpo": "lo que trajo la llamada webhook", "detalle": "todo lo que pasó, en texto", "rutina": "su nombre"}
NO_EN_PASOS = {"crear_rutina", "armar_automatizacion", "activar_rutina", "crear_encargo", "borrar_rutina"}


def rellenar(valor, datos: dict):
    """{archivo} -> la ruta real del evento (en textos y listas). Lo que no es variable queda igual."""
    if isinstance(valor, str):
        return re.sub(r"\{(\w+)\}", lambda m: str(datos.get(m[1], m[0])), valor)
    if isinstance(valor, list):
        return [rellenar(v, datos) for v in valor]
    return valor


class Rutinas:
    def __init__(self, ruta: Path, al_disparar=None, gmail=None, puerto: int = PUERTO, reloj=time.time, registro=None,
                 completar=None):
        """al_disparar(rutina, detalle): la app lo convierte en un pedido. gmail: (consulta) -> correos (con id, de,
        asunto, extracto), o None si Google no está conectado. registro: las herramientas de AXIOM (para validar y
        simular los pasos). completar: async (mensajes) -> texto (el modelo que arma automatizaciones)."""
        self.ruta, self._al_disparar, self._gmail, self.puerto, self._reloj = Path(ruta), al_disparar, gmail, puerto, reloj
        self._registro = registro
        self._completar = completar or (lambda mensajes: completar_rapido(mensajes, max_tokens=900, espera=20))
        self._datos: dict[str, dict] = {}  # rutina -> variables del evento de esta vuelta ({archivo}, {asunto}…)
        try:
            self._lista: list[dict] = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._lista = []
        self._tamanos: dict[tuple[str, Path], int] = {}  # archivo nuevo -> tamaño de la vuelta anterior (¿terminó?)
        self._llegados: dict[str, list[str]] = {}  # rutina de archivo -> lo que llegó en esta vuelta (va adjunto)
        self._termina: dict[str, object] = {}  # id -> vigia.Carpeta / vigia.Programa
        self._candado = threading.RLock()
        self._parar = threading.Event()
        self._servidor: ServidorLocal | None = None
        self.error_webhook = ""  # por qué no anda el webhook (puerto ocupado), para la lista de rutinas

    # ---------- guardar y describir ----------

    def _guardar(self) -> None:
        disco.escribir(self.ruta, json.dumps(self._lista, ensure_ascii=False, indent=1))

    def url(self, r: dict) -> str:
        return f"http://127.0.0.1:{self.puerto}/rutina/{r['id']}?token={r['token']}"

    def describir(self, r: dict) -> str:
        if r["evento"] == "archivo":
            return f"cuando llegue {r['filtro'] or 'un archivo'} a {r['donde']}"
        if r["evento"] == "correo":
            return f"cuando llegue un correo «{r['filtro'] or 'cualquiera'}»"
        if r["evento"] == "termina":
            return f"cuando termine {r['donde']} (una vez)"
        return f"cuando llamen {self.url(r)}"

    # ---------- crear y borrar ----------

    def crear(self, cuando: str, hacer: str, donde: str = "", filtro: str = "", nombre: str = "",
              pasos: list[dict] | None = None, activa: bool = True) -> dict:
        """hacer: un pedido para el cerebro; o pasos: [{herramienta, args}] validados, sin cerebro (automatización)."""
        evento = _EVENTOS.get(plano(cuando.strip()))
        if evento is None:
            raise ValueError("¿Cuándo? archivo (llega un archivo), correo (llega un correo), termina (una carpeta o un "
                             "programa) o webhook.")
        if not hacer.strip() and not pasos:
            raise ValueError("¿Qué hago cada vez que pase?")
        if pasos:
            problemas = self.validar_pasos(pasos)
            if problemas:
                raise ValueError("Pasos inválidos: " + "; ".join(problemas))
        r = {"evento": evento, "pedido": hacer.strip(), "donde": "", "filtro": filtro.strip(), "veces": 0,
             "ultima": 0.0, "creada": self._reloj(), "activa": activa}
        if pasos:
            r["pasos"] = [{"herramienta": p["herramienta"], "args": dict(p.get("args") or {})} for p in pasos]
        if evento == "archivo":
            carpeta = explorador.resolver(donde or "descargas")
            if not carpeta.is_dir():
                raise ValueError(f"No existe la carpeta {carpeta}.")
            r.update(donde=str(carpeta), desde=self._reloj())
        elif evento == "correo":
            if self._gmail is None:
                raise ValueError("Para rutinas de correo conecta Google en Configuración > Claves > Google.")
            r["vistos"] = [c.id for c in self._gmail(self.consulta(r))]  # lo que ya estaba no dispara
        elif evento == "termina":
            if not donde.strip():
                raise ValueError("¿Qué tiene que terminar? Una carpeta (deja de crecer) o un programa (se cierra).")
            fuente = self._fuente(donde)
            if isinstance(fuente, Programa) and not fuente._buscar():
                raise ValueError(f"No encontré la carpeta ni un programa abierto llamado «{donde}».")
            r["donde"] = str(getattr(fuente, "ruta", donde))
        else:
            r["token"] = secrets.token_urlsafe(12)
        with self._candado:
            r["id"] = f"r{1 + max((int(x['id'][1:]) for x in self._lista), default=0)}"
            r["nombre"] = nombre.strip() or r["pedido"][:40] or " → ".join(p["herramienta"] for p in r["pasos"])
            self._lista.append(r)
            self._guardar()
        if evento == "webhook":
            self._servir()
        return r

    def borrar(self, numero: int) -> dict:
        with self._candado:
            if not 1 <= numero <= len(self._lista):
                raise ValueError(f"No existe la rutina {numero}: hay {len(self._lista)}.")
            r = self._lista.pop(numero - 1)
            self._termina.pop(r["id"], None)
            self._guardar()
        return r

    @staticmethod
    def que_hace(r: dict) -> str:
        if r.get("pasos"):
            return " → ".join(f"{p['herramienta']}({', '.join(f'{k}={v}' for k, v in p['args'].items())})"
                              for p in r["pasos"])
        return f"«{r['pedido']}»"

    def lista(self) -> str:
        with self._candado:
            if not self._lista:
                return "No hay rutinas. Ejemplo: «cuando llegue un PDF a descargas, resúmelo y mándamelo por Telegram»."
            return "\n".join(f"{n}. {'⚡' if r.get('activa', True) else '📝 (borrador)'} {r['nombre']} — "
                             f"{self.describir(r)} → {self.que_hace(r)}"
                             f" · se activó {r['veces']} {'vez' if r['veces'] == 1 else 'veces'}"
                             + (f" · ⚠️ {r['error']}" if r.get("error") else "")
                             + (f" · ⚠️ {self.error_webhook}" if r["evento"] == "webhook" and self.error_webhook else "")
                             for n, r in enumerate(self._lista, 1))

    # ---------- automatizaciones con pasos (validar, armar, probar, activar) ----------

    def validar_pasos(self, pasos: list[dict]) -> list[str]:
        if self._registro is None:
            return ["no hay registro de herramientas para validar los pasos"]
        problemas = []
        for n, paso in enumerate(pasos, 1):
            nombre = paso.get("herramienta", "") if isinstance(paso, dict) else ""
            h = self._registro.herramientas.get(nombre)
            if h is None or nombre in NO_EN_PASOS:
                problemas.append(f"paso {n}: «{nombre}» no es una acción permitida")
                continue
            if not isinstance(paso.get("args", {}), dict):
                problemas.append(f"paso {n}: los argumentos deben ser un objeto")
                continue
            problemas += [f"paso {n}: {p}" for p in validar(h, paso.get("args") or {})]
        return problemas

    def catalogo(self) -> str:
        """Las acciones permitidas con sus parámetros (* = obligatorio), para el modelo que arma automatizaciones."""
        lineas = []
        for h in sorted(self._registro.herramientas.values(), key=lambda h: h.nombre):
            if h.nombre in NO_EN_PASOS:
                continue
            props, requeridos = h.parametros.get("properties", {}), set(h.parametros.get("required", []))
            params = ", ".join(f"{k}{'*' if k in requeridos else ''}:{v.get('type', 'string')}" for k, v in props.items())
            lineas.append(f"- {h.nombre}({params}): {h.descripcion.split('.')[0][:140]}")
        return "\n".join(lineas)

    async def armar(self, descripcion: str) -> str:
        """Lo que describes -> una automatización en BORRADOR, con pasos del catálogo validados."""
        sistema = ("Traduces una automatización descrita en español a JSON, usando SOLO estas acciones de AXIOM (nunca "
                   "código). Eventos (cuando): archivo (llega un archivo a una carpeta; donde = la carpeta, filtro = "
                   "imagenes, pdf, *.zip o una palabra del nombre), correo (llega un correo; filtro = búsqueda de Gmail), "
                   "termina (donde = carpeta que deja de crecer o programa que se cierra) o webhook. Variables del evento "
                   "para los argumentos: " + ", ".join(f"{{{k}}} = {v}" for k, v in VARIABLES.items()) + ". Carpeta "
                   f"del usuario: {Path.home()}; para «donde» sirven tal cual los nombres descargas, documentos, "
                   "escritorio, imagenes, videos, musica. Si falta un dato que solo el usuario sabe, pregunta en vez de "
                   "inventar.\nResponde SOLO JSON: "
                   '{"cuando": "...", "donde": "...", "filtro": "...", "nombre": "...", "pasos": [{"herramienta": '
                   '"...", "args": {...}}]}  o  {"pregunta": "..."}\n\nAcciones:\n' + self.catalogo())
        mensajes = [{"role": "system", "content": sistema}, {"role": "user", "content": descripcion}]
        problemas = []
        for _ in range(2):
            datos = json_de(await self._completar(mensajes)) or {}
            if datos.get("pregunta") and not datos.get("pasos"):
                antes = f" (mi intento anterior no sirvió: {'; '.join(problemas[:2])})" if problemas else ""
                return f"Antes de armarla necesito saber: {datos['pregunta']}{antes}"
            pasos = datos.get("pasos") if isinstance(datos.get("pasos"), list) else []
            problemas = self.validar_pasos(pasos) if pasos else ["no trae pasos"]
            if not problemas:
                try:
                    r = self.crear(str(datos.get("cuando", "")), "", str(datos.get("donde", "")),
                                   str(datos.get("filtro", "")), str(datos.get("nombre", "")), pasos, activa=False)
                except ValueError as e:
                    problemas = [str(e)]
                else:
                    numero = self._lista.index(r) + 1
                    return (f"Armé la automatización «{r['nombre']}» como BORRADOR (no hace nada todavía):\n"
                            f"{self.describir(r)} → {self.que_hace(r)}\n\nPruébala con «prueba la rutina {numero}» "
                            f"(simula, sin ejecutar) y actívala con «activa la rutina {numero}».")
            mensajes.append({"role": "user", "content": "Eso no sirve: " + "; ".join(problemas) + ". Corrígelo."})
        return "No pude armar una automatización válida: " + "; ".join(problemas[:4])

    def _ejemplo(self, r: dict) -> dict:
        """Un evento de ejemplo para simular: el archivo más nuevo que calza, el último correo, o datos de muestra."""
        datos = {"rutina": r["nombre"], "carpeta": r.get("donde", ""), "detalle": "(evento de ejemplo)"}
        if r["evento"] == "archivo" and r.get("donde"):
            candidatos = [p for p in explorador.listar(Path(r["donde"]), "recientes") if p.is_file() and
                          cumple(p, r["filtro"])]
            ejemplo = str(candidatos[0]) if candidatos else str(Path(r["donde"]) / "ejemplo.pdf")
            datos.update(archivo=ejemplo, archivos=ejemplo, nombre=Path(ejemplo).name)
        elif r["evento"] == "correo":
            datos.update(de="ejemplo@correo.cl", asunto="(asunto de ejemplo)", id="(id)", extracto="(texto)")
        else:
            datos["cuerpo"] = "(datos de ejemplo)"
        return datos

    def probar(self, numero: int) -> str:
        """Simulación: qué haría con un evento de ejemplo, con qué datos y qué permiso pide cada paso. No ejecuta."""
        with self._candado:
            if not 1 <= numero <= len(self._lista):
                raise ValueError(f"No existe la rutina {numero}.")
            r = dict(self._lista[numero - 1])
        if not r.get("pasos"):
            return (f"La rutina «{r['nombre']}» no tiene pasos fijos: le pasa al cerebro «{r['pedido']}» con lo que "
                    "ocurra (eso no se puede simular sin ejecutarlo).")
        datos = self._ejemplo(r)
        lineas = [f"🧪 Simulación de «{r['nombre']}» ({'activa' if r.get('activa', True) else 'borrador'}) con: "
                  + ", ".join(f"{k}={v}" for k, v in datos.items() if k in ("archivo", "asunto", "cuerpo")), ""]
        problemas = self.validar_pasos(r["pasos"])
        for n, paso in enumerate(r["pasos"], 1):
            args = {k: rellenar(v, datos) for k, v in paso["args"].items()}
            h = self._registro.herramientas.get(paso["herramienta"])
            try:
                nivel = (h.riesgo(args, self._registro.centinela) if callable(h.riesgo) else h.riesgo) if h else "?"
            except Exception:  # un riesgo que depende de algo que la simulación no tiene
                nivel = "preguntar"
            permiso = {"seguro": "sin preguntar", "vigilar": "queda anotado", "preguntar": "pide tu aprobación en "
                       "Telegram", "bloquear": "BLOQUEADO"}.get(nivel, nivel)
            lineas.append(f"{n}. {paso['herramienta']}({json.dumps(args, ensure_ascii=False)}) · {permiso}")
        lineas.append("\n" + ("⚠️ " + "; ".join(problemas) if problemas else
                              "✅ Pasos válidos. No se ejecutó nada." + ("" if r.get("activa", True) else
                                                                        " Actívala con «activa la rutina N».")))
        return "\n".join(lineas)

    def activar(self, numero: int, activa: bool = True) -> str:
        with self._candado:
            if not 1 <= numero <= len(self._lista):
                raise ValueError(f"No existe la rutina {numero}.")
            r = self._lista[numero - 1]
            if r.get("pasos") and self.validar_pasos(r["pasos"]):
                raise ValueError("Sus pasos ya no son válidos (¿cambió una herramienta?): bórrala y ármala de nuevo.")
            r["activa"] = activa
            if activa and r["evento"] == "archivo":
                r["desde"] = self._reloj()  # lo que llegó mientras era borrador no cuenta
            self._guardar()
        return f"Rutina «{r['nombre']}» {'activa' if activa else 'en pausa (borrador)'}."

    @staticmethod
    def consulta(r: dict) -> str:
        return f"({r['filtro']}) newer_than:2d" if r["filtro"] else "in:inbox newer_than:2d"

    def _fuente(self, donde: str):
        ruta = explorador.resolver(donde)
        return Carpeta(ruta) if ruta.exists() else Programa(donde.strip())

    # ---------- revisar ----------

    def revisar(self, ahora: float | None = None) -> list[tuple[dict, str]]:
        """Las rutinas que se activan ahora, con lo que pasó. Separado del hilo para probarlo."""
        ahora = ahora or self._reloj()
        disparadas, cumplidas = [], []
        with self._candado:
            for r in list(self._lista):
                if r["evento"] == "webhook" or not r.get("activa", True) or ahora - r.get("ultima", 0) < PAUSA_S:
                    continue
                try:
                    detalle = getattr(self, f"_revisar_{r['evento']}")(r, ahora)
                    r.pop("error", None)
                except Exception as e:  # sin internet, carpeta borrada: queda anotado y se reintenta
                    r["error"] = str(e)[:120]
                    continue
                if detalle:
                    r["ultima"], r["veces"] = ahora, r["veces"] + 1
                    datos = {"rutina": r["nombre"], "carpeta": r.get("donde", ""), "detalle": detalle,
                             **self._datos.pop(r["id"], {})}
                    disparadas.append((dict(r, archivos=self._llegados.pop(r["id"], []), datos=datos), detalle))
                    if r["evento"] == "termina":
                        cumplidas.append(r)
            for r in cumplidas:
                self._lista.remove(r)
                self._termina.pop(r["id"], None)
            if disparadas:
                self._guardar()
        return disparadas

    def _revisar_archivo(self, r: dict, _ahora: float) -> str:
        listos = []
        for e in os.scandir(r["donde"]):
            ruta = Path(e.path)
            if not e.is_file() or e.name.startswith(("~$", ".")) or ruta.suffix.lower() in PARCIALES:
                continue
            datos = e.stat()
            if _nacimiento(datos) <= r["desde"] or not cumple(ruta, r["filtro"]):
                continue
            clave = (r["id"], ruta)
            if self._tamanos.get(clave) == datos.st_size:  # mismo tamaño que la vuelta anterior: terminó de llegar
                listos.append((ruta, datos))
                self._tamanos.pop(clave)
            else:
                self._tamanos[clave] = datos.st_size
        if not listos:
            return ""
        r["desde"] = max(_nacimiento(d) for _r, d in listos)
        self._llegados[r["id"]] = [str(ruta) for ruta, _d in listos]
        self._datos[r["id"]] = {"archivo": str(listos[0][0]), "archivos": ";".join(str(p) for p, _d in listos),
                                "nombre": listos[0][0].name}
        return "\n".join(f"{ruta} ({tamano(d.st_size)})" for ruta, d in listos)

    def _revisar_correo(self, r: dict, ahora: float) -> str:
        if ahora - r.get("revisado", 0) < CORREO_CADA_S:
            return ""
        r["revisado"] = ahora
        nuevos = [c for c in self._gmail(self.consulta(r)) if c.id not in r["vistos"]]
        r["vistos"] = ([c.id for c in nuevos] + r["vistos"])[:200]
        if nuevos:
            self._datos[r["id"]] = {"de": nuevos[0].de, "asunto": nuevos[0].asunto, "id": nuevos[0].id,
                                    "extracto": nuevos[0].extracto[:300]}
        return "\n".join(f"De: {c.de} · Asunto: {c.asunto} · {c.extracto[:300]} (id {c.id})" for c in nuevos)

    def _revisar_termina(self, r: dict, ahora: float) -> str:
        fuente = self._termina.get(r["id"]) or self._termina.setdefault(r["id"], self._fuente(r["donde"]))
        novedades = fuente.revisar(ahora)
        return novedades[0].texto if novedades else ""

    # ---------- webhook local ----------

    def disparar_webhook(self, rid: str, token: str, cuerpo: str = "") -> tuple[int, str]:
        """(código HTTP, mensaje). Solo con el token de esa rutina."""
        ahora = self._reloj()
        with self._candado:
            r = next((x for x in self._lista if x["id"] == rid and x["evento"] == "webhook"), None)
            if r is None or not hmac.compare_digest(str(r.get("token", "")), token or ""):
                return 404, "no existe"
            if not r.get("activa", True):
                return 409, "la rutina está en borrador: actívala primero"
            if ahora - r.get("ultima", 0) < PAUSA_S:
                return 429, "espera un minuto entre llamadas"
            r["ultima"], r["veces"] = ahora, r["veces"] + 1
            self._guardar()
            detalle = cuerpo.strip() or "(la llamada no trajo datos)"
            copia = dict(r, datos={"rutina": r["nombre"], "cuerpo": cuerpo.strip(), "detalle": detalle})
        if self._al_disparar:
            self._al_disparar(copia, detalle)
        return 202, "ok"

    def _servir(self) -> None:
        if self._servidor is not None:
            return
        rutinas = self

        class Manejador(BaseHTTPRequestHandler):
            def _atender(self):
                partes = urlparse(self.path)
                rid = partes.path.removeprefix("/rutina/").strip("/") if partes.path.startswith("/rutina/") else ""
                token = parse_qs(partes.query).get("token", [""])[0] or self.headers.get("X-Token", "")
                largo = min(int(self.headers.get("Content-Length") or 0), CUERPO_MAX)
                cuerpo = self.rfile.read(largo).decode("utf-8", "replace") if largo else ""
                codigo, mensaje = rutinas.disparar_webhook(rid, token, cuerpo)
                self.send_response(codigo)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"ok": codigo == 202, "mensaje": mensaje}).encode())

            do_GET = do_POST = _atender

            def log_message(self, *_):  # sin ruido en la consola
                pass

        try:  # solo este PC (127.0.0.1), y el puerto en exclusiva (axiom/http_local.py)
            self._servidor = ServidorLocal(("127.0.0.1", self.puerto), Manejador)
        except OSError as e:  # ocupado: las rutinas webhook no andan (las URL guardadas usan este puerto), las demás sí
            self.error_webhook = f"el puerto {self.puerto} está ocupado ({e.strerror}): cambia rutinas.puerto"
            return
        threading.Thread(target=self._servidor.serve_forever, daemon=True, name="rutinas-webhook").start()

    # ---------- el hilo ----------

    def iniciar(self) -> None:
        if any(r["evento"] == "webhook" for r in self._lista):
            self._servir()
        threading.Thread(target=self._correr, daemon=True, name="rutinas").start()

    def detener(self) -> None:
        self._parar.set()
        if self._servidor is not None:
            self._servidor.shutdown()

    def _correr(self) -> None:
        while not self._parar.wait(TICK_S):
            for rutina, detalle in self.revisar():
                if self._al_disparar:
                    self._al_disparar(rutina, detalle)

    # ---------- herramientas ----------

    @herramienta(riesgo="preguntar")  # una rutina actúa sola después: se aprueba (y un correo no puede crear otra)
    def crear_rutina(self, cuando: Annotated[str, "archivo (llega un archivo a una carpeta) · correo (llega un correo "
                                                  "que calza con una búsqueda de Gmail) · termina (una carpeta deja de "
                                                  "crecer o un programa se cierra) · webhook (una llamada local)"],
                     hacer: Annotated[str, "Lo que AXIOM hará cada vez, como se lo pedirías («resúmelo y mándamelo "
                                           "por Telegram»)"],
                     donde: Annotated[str, "archivo: la carpeta (descargas por defecto) · termina: la carpeta o el "
                                           "programa"] = "",
                     filtro: Annotated[str, "archivo: imagenes, pdf, *.zip o una palabra del nombre · correo: búsqueda "
                                            "de Gmail (from:banco subject:pago)"] = "",
                     nombre: Annotated[str, "Un nombre corto para la rutina"] = "") -> str:
        """Crea una rutina que AXIOM hace sola cuando pasa algo, aunque el usuario no esté: «cuando llegue un PDF a
        descargas, resúmelo y mándamelo», «cuando me llegue un correo del banco, avísame por Telegram», «cuando
        termine la descarga del juego, apaga el PC». Para algo a una hora fija usa programar_tarea."""
        r = self.crear(cuando, hacer, donde, filtro, nombre)
        extra = f"\nURL para activarla: {self.url(r)}" if r["evento"] == "webhook" else ""
        return f"Listo, rutina «{r['nombre']}»: {self.describir(r)}, haré «{r['pedido']}» y te cuento por Telegram.{extra}"

    @herramienta(riesgo="seguro")
    def rutinas(self) -> str:
        """Las rutinas («cuando pase X, haz Y») con su número y cuántas veces se activaron."""
        return self.lista()

    @herramienta(riesgo="seguro")
    def borrar_rutina(self, numero: Annotated[int, "Número que muestra rutinas"]) -> str:
        """Borra una rutina."""
        return f"Borré la rutina «{self.borrar(numero)['nombre']}»."

    @herramienta(riesgo="seguro")  # queda en borrador: no hace nada hasta activarla
    async def armar_automatizacion(self, descripcion: Annotated[str, "La automatización como la contó el usuario, "
                                                                     "completa"]) -> str:
        """Arma una automatización con pasos fijos (sin cerebro) desde lo que describe el usuario: «cada vez que llegue
        una factura PDF a descargas, muévela a Documentos/Facturas y mándamela por Telegram». Solo usa acciones del
        catálogo, valida cada parámetro y la deja en BORRADOR para probarla con probar_rutina y activarla con
        activar_rutina. Para algo que necesita criterio cada vez (resumir, opinar), usa crear_rutina."""
        return await self.armar(descripcion)

    @herramienta(riesgo="seguro")
    def probar_rutina(self, numero: Annotated[int, "Número que muestra rutinas"]) -> str:
        """Simula una rutina con un evento de ejemplo: muestra qué haría cada paso, con qué datos y qué permiso pide.
        No ejecuta nada."""
        return self.probar(numero)

    @herramienta(riesgo="preguntar")  # desde ahora actúa sola
    def activar_rutina(self, numero: Annotated[int, "Número que muestra rutinas"],
                       activa: Annotated[bool, "true = activarla, false = pausarla (vuelve a borrador)"] = True) -> str:
        """Activa una rutina en borrador (desde ahora actúa sola cuando pase su evento) o la pausa."""
        return self.activar(numero, activa)
