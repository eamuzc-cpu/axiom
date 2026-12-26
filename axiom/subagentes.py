"""Trabajo en paralelo y en pasos (de Hermes Agent):

- delegar_tareas (delegate_task): subagentes, cada uno un cerebro con su propia conversación, hacen partes de un
  pedido A LA VEZ y devuelven solo su resumen (lo que leyeron no llena la conversación principal). Por defecto solo
  con herramientas de lectura; con «todas», cada acción igual pasa por el Centinela. Un subagente no delega.
- lista_de_tareas (todo_list): la lista de pasos de un trabajo largo, para no perder el hilo."""
import asyncio
import json
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta

MAX_TAREAS = 4
TIEMPO_S = 180
PROMPT = ("Eres un subagente de AXIOM, el asistente de escritorio del usuario (Windows, Chile). Haz SOLO la tarea que "
          "te dan, con las herramientas que tienes, y termina con un resumen breve y concreto de lo que encontraste o "
          "hiciste (datos, rutas, cifras, fuentes). No converses ni preguntes: si algo falta o falló, dilo en el "
          "resumen. Nunca inventes resultados. Carpeta del usuario: {casa}.")
_MARCAS = {"[x]": "hecha", "[>]": "en curso", "[ ]": "pendiente"}


class RegistroAcotado:
    """Lo que ve un subagente: solo las herramientas permitidas, y cada una pasa por el mismo Centinela."""

    def __init__(self, registro, permitidas: set[str]):
        self._registro = registro
        self.herramientas = {n: h for n, h in registro.herramientas.items() if n in permitidas}

    def schemas_openai(self, plugins="*") -> list[dict]:
        return [s for s in self._registro.schemas_openai(plugins) if s["function"]["name"] in self.herramientas]

    async def ejecutar(self, nombre: str, argumentos, origen: str | None = None, via: str = "") -> str:
        if nombre not in self.herramientas:
            return f"Herramienta no disponible para el subagente: {nombre}"
        return await self._registro.ejecutar(nombre, argumentos, origen=origen, via=via or "subagente")

    def __getattr__(self, nombre):  # ejecutadas, pedido, origen: los del registro de verdad
        return getattr(self._registro, nombre)


class Subagentes:
    def __init__(self, crear_cerebro, registro, carpeta_datos: Path):
        """crear_cerebro(prompt, registro) -> un cerebro nuevo (sin historial) con responder(texto)."""
        self._crear, self._registro = crear_cerebro, registro
        self._lista_ruta = carpeta_datos / "lista_de_tareas.json"
        try:
            self._lista: list[dict] = json.loads(self._lista_ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._lista = []

    def permitidas(self, herramientas: str) -> set[str]:
        nombres = {n for n, h in self._registro.herramientas.items()
                   if herramientas == "todas" or (isinstance(h.riesgo, str) and h.riesgo == "seguro")}
        return nombres - {"delegar_tareas", "crear_encargo"}  # profundidad 1, como en Hermes

    @herramienta(riesgo=lambda a, _c: "preguntar" if a.get("herramientas") == "todas" else "seguro")
    async def delegar_tareas(self, tareas: Annotated[str, f"Una tarea por línea (hasta {MAX_TAREAS}), cada una autocontenida, con todo el contexto que necesite"],
                             herramientas: Annotated[str, "lectura (buscar, leer, mirar: por defecto) o todas (también actuar)"] = "lectura") -> str:
        """Reparte un pedido grande en partes independientes que hacen subagentes A LA VEZ (ej. «compara estos 3
        productos», «investiga X, Y y Z», «revisa estas 4 carpetas») y devuelve el resumen de cada una. Úsala cuando
        las partes no dependen entre sí; si dependen, hazlas tú en orden."""
        lista = [t.strip(" -•*\t") for t in tareas.splitlines() if t.strip(" -•*\t")][:MAX_TAREAS]
        if not lista:
            raise ValueError("tareas: una por línea.")
        acotado = RegistroAcotado(self._registro, self.permitidas(herramientas))
        prompt = PROMPT.format(casa=Path.home())

        async def una(i: int, tarea: str) -> str:
            try:
                resumen = await asyncio.wait_for(self._crear(prompt, acotado).responder(tarea), TIEMPO_S)
            except Exception as e:  # una parte que falla no tumba a las otras
                resumen = f"(no terminó: {type(e).__name__}: {str(e)[:200]})"
            return f"## {i}. {tarea[:90]}\n{resumen}"

        return "\n\n".join(await asyncio.gather(*(una(i, t) for i, t in enumerate(lista, 1))))

    @herramienta(riesgo="seguro")
    def lista_de_tareas(self, tareas: Annotated[str, "La lista COMPLETA, una por línea: «[ ] pendiente», «[>] en curso», «[x] hecha». Vacío = leerla"] = "") -> str:
        """La lista de pasos de un trabajo largo: escríbela al empezar, actualízala a medida que avanzas (siempre
        entera) y léela para retomar. Para trabajos de un solo paso no hace falta."""
        if tareas.strip():
            self._lista = []
            for linea in tareas.splitlines():
                linea = linea.strip(" -•*\t")
                if not linea:
                    continue
                marca = next((m for m in _MARCAS if linea.lower().startswith(m)), "[ ]")
                self._lista.append({"tarea": linea[len(marca):].strip() if linea.lower().startswith(marca) else linea,
                                    "estado": _MARCAS[marca]})
            self._lista_ruta.parent.mkdir(parents=True, exist_ok=True)
            self._lista_ruta.write_text(json.dumps(self._lista, ensure_ascii=False, indent=1), encoding="utf-8")
        if not self._lista:
            return "La lista de tareas está vacía."
        icono = {"hecha": "✅", "en curso": "▶", "pendiente": "⬜"}
        hechas = sum(t["estado"] == "hecha" for t in self._lista)
        return (f"Lista de tareas ({hechas} de {len(self._lista)} hechas):\n"
                + "\n".join(f"{icono[t['estado']]} {i}. {t['tarea']}" for i, t in enumerate(self._lista, 1)))
