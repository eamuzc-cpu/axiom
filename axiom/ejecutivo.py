"""Cerebro ejecutivo: «encargos» (propuesta 1 del informe de mejoras; el patrón de LangGraph sin instalar LangGraph).

Un pedido grande («revisa mis descargas, arma un informe de lo que hay y mándamelo») se vuelve un plan de pasos. Cada
paso es un pedido normal de AXIOM (las mismas herramientas, el Centinela y el revisor); después de cada paso un
verificador revisa si se cumplió lo que había que comprobar; el avance queda guardado (checkpoint, data/encargos.json)
y un encargo cortado se retoma desde el paso donde iba.

  plan       un modelo rápido lo arma desde el catálogo de herramientas (1 a 8 pasos, validado con Pydantic); si
             falta un dato, en vez de adivinar devuelve la pregunta
  pasos      van a la cola de pedidos con origen «encargo»: de a uno, sin cruzarse con lo que tú pidas
  verificar  el verificador lee lo que hizo el paso (herramientas y resultados), no solo lo que dice; si no se
             cumplió: 1 reintento con el motivo, y si vuelve a fallar se pausa y te avisa (reintentar / saltar /
             cancelar). Nunca sigue con un paso fallado.
  límites    8 pasos, 30 min por tramo, 1 reintento por paso; un paso no puede abrir otro encargo
  permisos   lo riesgoso de cada paso pasa por el Centinela como una tarea programada: en modo automático corre
             solo salvo que el revisor dude; si no, se aprueba con los botones de Telegram"""
import asyncio
import json
import time
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, Field, ValidationError, field_validator

from axiom import disco
from axiom.herramientas import herramienta
from axiom.hud.acciones import es_error
from axiom.modelo_rapido import completar as completar_rapido
from axiom.modelo_rapido import json_de

MAX_PASOS, MAX_MIN, REINTENTOS = 8, 30, 1
ICONO = {"pendiente": "·", "hecho": "✅", "fallo": "❌", "saltado": "⏭", "en_curso": "⏳"}
ESTADO = {"en_curso": "⏳ en curso", "pausado": "⏸ pausado", "terminado": "✅ terminado", "cancelado": "✖ cancelado"}
_FALLIDA = ("Ok, no lo hice", "Ningún cerebro respondió", "No terminé", "Algo falló", "Cancelado")
PLANIFICADOR = (
    "Eres el planificador de AXIOM, un asistente que maneja el PC del usuario con herramientas. Divide el objetivo en "
    "1 a 8 pasos en orden, los menos posibles (si una herramienta resuelve dos cosas, es un paso). Cada «hacer» es "
    "una instrucción completa en español para el asistente: qué hacer, con qué datos y qué herramienta conviene "
    "(ejemplo: «Lista la carpeta descargas con listar_carpeta, tipo=pdf y orden=recientes, y cuenta cuántos hay»); "
    "nunca solo el nombre de una herramienta. Para cada paso di cómo comprobar que quedó bien (algo visible en el "
    "resultado de una herramienta). No inventes datos (rutas, nombres, correos): si hay que averiguar algo, que un "
    "paso lo averigüe. Si falta un dato que solo el usuario sabe, no armes el plan: pregunta.\n"
    "Carpeta del usuario: {casa}. Las herramientas entienden por nombre: descargas, documentos, escritorio, "
    "imagenes, videos, musica.\n"
    'Responde SOLO JSON: {{"pasos": [{{"hacer": "...", "comprobar": "..."}}]}}  o  {{"pregunta": "..."}}\n\n'
    "Herramientas disponibles:\n")
VERIFICADOR = (
    "Eres el verificador de AXIOM. Te paso un paso de una tarea, cómo comprobarlo, las herramientas que usó el asistente "
    "(con su resultado) y lo que respondió. ¿Se cumplió el paso? Desconfía de lo que el asistente afirma sin una "
    'herramienta que lo respalde. Responde SOLO JSON: {"cumplido": true | false, "motivo": "<máximo 15 palabras>"}')


class PasoPlan(BaseModel):
    hacer: str = Field(min_length=3, max_length=500)
    comprobar: str = Field(default="", max_length=300)

    @field_validator("hacer")
    @classmethod
    def instruccion_completa(cls, valor: str) -> str:
        # Visto en la prueba real: pasos «listar_carpeta» / «powershell» y el paso improvisó (e inventó un archivo).
        if len(valor.split()) < 4:
            raise ValueError("cada «hacer» debe ser una instrucción completa, no el nombre de una herramienta")
        return valor


class Plan(BaseModel):
    pasos: list[PasoPlan] = Field(min_length=1, max_length=MAX_PASOS)


def verificar_simple(respuesta: str, hechas: list[str]) -> tuple[bool, str]:
    """Sin verificador (Google caído): falla si una herramienta dio error o si el pedido no se hizo."""
    if respuesta.startswith(_FALLIDA):
        return False, respuesta[:120]
    errores = [h for h in hechas if es_error(h.partition(" -> ")[2])]
    if errores:
        return False, f"una herramienta falló: {errores[0][:100]}"
    return True, "verificación simple (el verificador no respondió)"


class Ejecutivo:
    def __init__(self, ruta: Path, catalogo=lambda: "", correr_paso=None, avisar=None, completar=None,
                 origen=lambda: "local", reloj=time.time):
        """correr_paso: async (texto, origen) -> (respuesta, herramientas usadas): el paso como pedido, por la cola.
        avisar: async (texto, botones, mensaje, final) -> id del mensaje: Telegram (edita el mismo) y el HUD."""
        self.ruta, self._catalogo, self._correr_paso, self._avisar = Path(ruta), catalogo, correr_paso, avisar
        self._completar = completar or (lambda mensajes: completar_rapido(mensajes, max_tokens=900, espera=20))
        self._origen, self._reloj = origen, reloj
        self._tareas: dict[str, asyncio.Task] = {}
        try:
            self.encargos: list[dict] = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.encargos = []
        for e in self.encargos:  # lo que quedó corriendo cuando AXIOM se cerró: se retoma cuando digas
            if e["estado"] == "en_curso":
                e["estado"], e["motivo"] = "pausado", "AXIOM se reinició: di «sigue el encargo» para retomarlo"

    def _guardar(self) -> None:
        disco.escribir(self.ruta, json.dumps(self.encargos[-30:], ensure_ascii=False, indent=1))

    def buscar(self, cual: str | int = "") -> dict:
        """Por número de la lista, por id (e3) o, vacío, el último sin terminar."""
        cual = str(cual).strip().lower()
        if not cual:
            vivos = [e for e in self.encargos if e["estado"] in ("en_curso", "pausado")]
            if not vivos:
                raise ValueError("No hay encargos en curso ni pausados.")
            return vivos[-1]
        for e in self.encargos:
            if e["id"] == cual:
                return e
        if cual.isdigit() and 1 <= int(cual) <= len(self.encargos):
            return self.encargos[int(cual) - 1]
        raise ValueError(f"No existe el encargo «{cual}».")

    # ---------- plan ----------

    async def crear(self, objetivo: str) -> str:
        origen = self._origen()
        if origen.startswith("encargo"):
            return "Un paso de un encargo no puede abrir otro encargo: hazlo con las herramientas directamente."
        objetivo = objetivo.strip()
        mensajes = [{"role": "system", "content": PLANIFICADOR.format(casa=Path.home()) + self._catalogo()},
                    {"role": "user", "content": f"Objetivo: {objetivo}"}]
        datos, problema = None, ""
        for _ in range(2):  # si el plan no pasa la validación, una vez más con el error a la vista
            datos = json_de(await self._completar(mensajes))
            if datos and datos.get("pregunta") and not datos.get("pasos"):
                return f"Antes de armar el plan necesito saber: {datos['pregunta']}"
            try:
                plan = Plan.model_validate(datos or {})
                break
            except ValidationError as e:
                problema = "; ".join(err["msg"] for err in e.errors()[:3])
                mensajes.append({"role": "user", "content": f"Ese plan no sirve ({problema}). Responde solo el JSON."})
        else:
            return f"No pude armar un plan claro para eso ({problema}). ¿Me lo dices con más detalle?"
        ahora = self._reloj()
        e = {"id": f"e{1 + max((int(x['id'][1:]) for x in self.encargos), default=0)}", "objetivo": objetivo,
             "pasos": [{"hacer": p.hacer, "comprobar": p.comprobar, "estado": "pendiente", "intentos": 0,
                        "resultado": "", "verificacion": ""} for p in plan.pasos],
             "estado": "en_curso", "actual": 0, "creado": ahora, "inicio": ahora, "mensaje": None, "motivo": "",
             # Sus pasos corren como «encargo» (en automático, sin preguntar) solo si lo pediste frente al PC; pedido
             # por Telegram, lo riesgoso de cada paso se aprueba allá («encargo-remoto»): envolverlo no salta permisos.
             "origen": "encargo" if origen in ("local", "programado") else "encargo-remoto"}
        self.encargos.append(e)
        self._guardar()
        self._lanzar(e)
        return (f"Encargo {e['id']} en marcha, {len(e['pasos'])} pasos (te voy contando y lo verifico paso a paso):\n"
                + "\n".join(f"{n}. {p['hacer']}" for n, p in enumerate(e["pasos"], 1)))

    def _lanzar(self, e: dict) -> None:
        tarea = self._tareas.get(e["id"])
        if tarea is None or tarea.done():
            self._tareas[e["id"]] = asyncio.get_running_loop().create_task(self._correr(e["id"]))

    # ---------- ejecutar ----------

    def _texto_paso(self, e: dict, paso: dict) -> str:
        n, total = e["actual"] + 1, len(e["pasos"])
        hechos = [f"{i}. {p['hacer']} -> {p['resultado'][:160]}" for i, p in enumerate(e["pasos"][:e["actual"]], 1)
                  if p["estado"] == "hecho"]
        partes = [f"[Encargo {e['id']} · paso {n} de {total}] Objetivo general: {e['objetivo']}"]
        if hechos:
            partes.append("Pasos ya hechos:\n" + "\n".join(hechos))
        partes.append(f"Haz SOLO este paso ahora: {paso['hacer']}")
        if paso["comprobar"]:
            partes.append(f"Se va a comprobar: {paso['comprobar']}")
        if paso["intentos"]:
            partes.append(f"El intento anterior no se cumplió: {paso['verificacion']}. Corrige eso.")
        partes.append("Usa las herramientas; no inventes resultados. Termina con una frase de lo que hiciste.")
        return "\n\n".join(partes)

    async def _verificar(self, paso: dict, respuesta: str, hechas: list[str]) -> tuple[bool, str]:
        if respuesta.startswith(_FALLIDA):
            return False, respuesta[:120]
        mensajes = [{"role": "system", "content": VERIFICADOR},
                    {"role": "user", "content": f"Paso: {paso['hacer']}\nCómo comprobarlo: {paso['comprobar'] or '(que se haya hecho)'}"
                                                f"\nHerramientas usadas:\n" + ("\n".join(hechas) or "(ninguna)")
                                                + f"\nRespuesta del asistente: {respuesta[:1500]}"}]
        try:
            datos = json_de(await self._completar(mensajes)) or {}
            if isinstance(datos.get("cumplido"), bool):
                return datos["cumplido"], str(datos.get("motivo", ""))[:160]
        except Exception:
            pass
        return verificar_simple(respuesta, hechas)

    async def _correr(self, eid: str) -> None:
        e = self.buscar(eid)
        await self._informar(e)
        while e["estado"] == "en_curso" and e["actual"] < len(e["pasos"]):
            if self._reloj() - e["inicio"] > MAX_MIN * 60:
                e["estado"], e["motivo"] = "pausado", f"pasó el límite de {MAX_MIN} min"
                break
            paso = e["pasos"][e["actual"]]
            paso["estado"] = "en_curso"
            await self._informar(e)
            try:
                respuesta, hechas = await self._correr_paso(self._texto_paso(e, paso), e.get("origen", "encargo-remoto"))
            except Exception as ex:  # el paso reventó: cuenta como no cumplido
                respuesta, hechas = f"Algo falló con ese paso: {ex}", []
            if e["estado"] != "en_curso":  # lo pausaste o cancelaste mientras corría
                paso["estado"] = "pendiente"
                break
            ok, motivo = await self._verificar(paso, respuesta, hechas)
            paso.update(resultado=respuesta[:600], verificacion=motivo, intentos=paso["intentos"] + 1)
            if ok:
                paso["estado"] = "hecho"
                e["actual"] += 1
            elif paso["intentos"] <= REINTENTOS:
                paso["estado"] = "pendiente"  # otra vuelta, con el motivo a la vista
            else:
                paso["estado"] = "fallo"
                e["estado"], e["motivo"] = "pausado", f"el paso {e['actual'] + 1} no se cumplió: {motivo}"
            self._guardar()
        if e["estado"] == "en_curso":
            e["estado"], e["motivo"] = "terminado", ""
        self._guardar()
        await self._informar(e, final=e["estado"] != "en_curso")

    def texto(self, e: dict) -> str:
        cabeza = f"🧭 Encargo {e['id']} · {ESTADO.get(e['estado'], e['estado'])}"
        if e.get("motivo"):
            cabeza += f" ({e['motivo']})"
        lineas = [cabeza, f"Objetivo: {e['objetivo']}"]
        for n, p in enumerate(e["pasos"], 1):
            linea = f"{ICONO.get(p['estado'], '·')} {n}. {p['hacer']}"
            if p["estado"] in ("hecho", "fallo") and p.get("verificacion"):
                linea += f"\n     ↳ {p['verificacion']}"
            lineas.append(linea)
        if e["estado"] == "terminado":
            final = next((p["resultado"] for p in reversed(e["pasos"]) if p["estado"] == "hecho"), "")
            lineas.append(f"\nResultado: {final[:800]}")
        return "\n".join(lineas)

    def botones(self, e: dict):
        if e["estado"] == "en_curso":
            return [[("⏸ Pausar", f"en:pausar:{e['id']}"), ("✖ Cancelar", f"en:cancelar:{e['id']}")]]
        if e["estado"] == "pausado":
            return [[("▶ Seguir", f"en:seguir:{e['id']}"), ("⏭ Saltar paso", f"en:saltar:{e['id']}"),
                     ("✖ Cancelar", f"en:cancelar:{e['id']}")]]
        return None

    async def _informar(self, e: dict, final: bool = False) -> None:
        if self._avisar is None:
            return
        try:
            mensaje = await self._avisar(self.texto(e), self.botones(e), e.get("mensaje"), final)
        except Exception:  # sin Telegram el encargo sigue igual
            return
        if mensaje:
            e["mensaje"] = mensaje

    async def controlar(self, cual: str, accion: str) -> str:
        e = self.buscar(cual)
        accion = accion.strip().lower()
        if accion in ("pausar", "pausa", "deten", "detener"):
            if e["estado"] != "en_curso":
                return f"El encargo {e['id']} no está en curso ({ESTADO[e['estado']]})."
            e["estado"], e["motivo"] = "pausado", "lo pausaste (el paso en curso termina primero)"
        elif accion in ("cancelar", "cancela", "anular"):
            if e["estado"] in ("terminado", "cancelado"):
                return f"El encargo {e['id']} ya estaba {ESTADO[e['estado']]}."
            e["estado"], e["motivo"] = "cancelado", "lo cancelaste"
        elif accion in ("seguir", "sigue", "reintentar", "reintenta", "retomar", "saltar", "salta"):
            if e["estado"] != "pausado":
                return f"El encargo {e['id']} no está pausado ({ESTADO[e['estado']]})."
            if accion.startswith("salta") and e["actual"] < len(e["pasos"]):
                e["pasos"][e["actual"]]["estado"] = "saltado"
                e["actual"] += 1
            elif e["actual"] < len(e["pasos"]):
                e["pasos"][e["actual"]].update(estado="pendiente", intentos=0)
            e["estado"], e["motivo"], e["inicio"] = "en_curso", "", self._reloj()
            self._guardar()
            self._lanzar(e)
            return f"Sigo con el encargo {e['id']} desde el paso {e['actual'] + 1}."
        else:
            return "¿Qué hago con el encargo? pausar, seguir, saltar o cancelar."
        self._guardar()
        await self._informar(e, final=True)
        return f"Encargo {e['id']}: {ESTADO[e['estado']]}."

    def lista(self) -> str:
        if not self.encargos:
            return ("No hay encargos. Pídeme algo de varios pasos, por ejemplo «encárgate de revisar mis descargas, "
                    "hacer un informe y mandármelo».")
        return "\n".join(f"{n}. {e['id']} · {ESTADO.get(e['estado'], e['estado'])} · paso "
                         f"{min(e['actual'] + 1, len(e['pasos']))}/{len(e['pasos'])} · {e['objetivo'][:70]}"
                         + (f" ({e['motivo']})" if e.get("motivo") else "")
                         for n, e in enumerate(self.encargos, 1))

    # ---------- herramientas ----------

    @herramienta(riesgo="vigilar")
    async def crear_encargo(self, objetivo: Annotated[str, "Lo que el usuario quiere lograr, completo y con sus datos"]) -> str:
        """Para pedidos grandes de varios pasos («revisa mis descargas, arma un informe y mándamelo», «prepara la
        carpeta del proyecto con…»): arma un plan, lo hace paso a paso en segundo plano verificando cada uno, y avisa
        el avance por Telegram. Si falta un dato, devuelve la pregunta. Para una sola acción, usa la herramienta directa."""
        return await self.crear(objetivo)

    @herramienta(riesgo="seguro")
    def encargos_en_curso(self) -> str:
        """Los encargos (tareas de varios pasos) con su estado y en qué paso van."""
        return self.lista()

    @herramienta(riesgo="seguro")
    async def controlar_encargo(self, accion: Annotated[str, "pausar, seguir, saltar (el paso que falló) o cancelar"],
                                encargo: Annotated[str, "Número o id (e3); vacío = el último sin terminar"] = "") -> str:
        """Pausa, retoma, salta un paso o cancela un encargo. Retomar sigue desde el paso donde iba."""
        return await self.controlar(encargo, accion)
