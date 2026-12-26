"""Bucle de aprendizaje (de Hermes Agent): después de un pedido de varios pasos que salió bien, AXIOM revisa en
segundo plano si vale la pena guardarlo como habilidad (skills/aprendidas) y te avisa. La próxima vez que pidas
algo parecido, la habilidad sale en el catálogo y AXIOM la sigue en vez de improvisar.

Usa el modelo rápido (Gemini lite): sin internet esa vez no aprende. Solo aprende de lo que pediste tú (voz, chat,
Telegram), nunca de lo que disparó una rutina o un webhook (eso trae texto de afuera)."""
from axiom import modelo_rapido

ORIGENES = ("local", "telegram")
INSTRUCCIONES = """Eres el revisor de aprendizaje de AXIOM, un asistente de escritorio en Windows (Chile, español).
Te paso un pedido del usuario, las herramientas que AXIOM usó (en orden, con su resultado recortado) y su respuesta.
Decide si conviene guardarlo como HABILIDAD: un procedimiento reusable de varios pasos para la próxima vez que pidan
algo parecido. Guárdalo solo si el pedido probablemente se repita, el procedimiento no es obvio y salió bien. Nunca
guardes datos personales, contraseñas ni cosas de una sola vez. No repitas una habilidad que ya existe.
Habilidades que ya existen: {existentes}
Responde SOLO con JSON: {{"guardar": false}} o {{"guardar": true, "nombre": "en-kebab-case", "descripcion": "cuándo
usarla, una frase de hasta 100 letras", "contenido": "# Título\\n\\n## Cuándo usarla\\n...\\n\\n## Pasos\\n1. ...
(nombra las herramientas de AXIOM tal como aparecen)\\n\\n## Errores a evitar\\n..."}}"""


class Aprendiz:
    def __init__(self, habilidades, bus=None, ajustes=lambda: {}):
        """ajustes() -> habilidades.aprender en la config: {activo, minimo_herramientas}."""
        self.habilidades, self.bus, self.ajustes = habilidades, bus, ajustes

    async def revisar(self, pedido: str, ejecutadas: list[str], respuesta: str, origen: str = "local") -> str | None:
        """La habilidad que aprendió («Aprendí…»), o None si no había nada que valiera la pena."""
        ajustes = self.ajustes() or {}
        if not ajustes.get("activo", True) or origen not in ORIGENES:
            return None
        hechas = [e for e in ejecutadas if "Error ejecutando" not in e and "Acción no ejecutada" not in e]
        if len(hechas) < int(ajustes.get("minimo_herramientas", 5)):
            return None
        mensajes = [{"role": "system", "content": INSTRUCCIONES.format(existentes=", ".join(self.habilidades.indice) or "ninguna")},
                    {"role": "user", "content": f"Pedido: {pedido}\n\nHerramientas:\n" + "\n".join(hechas[:25])
                                                + f"\n\nRespuesta de AXIOM: {respuesta[:800]}"}]
        try:
            datos = modelo_rapido.json_de(await modelo_rapido.completar(mensajes, max_tokens=1200, espera=25))
        except Exception:
            return None
        if not datos or not datos.get("guardar"):
            return None
        try:
            texto = self.habilidades.gestionar_habilidad("crear", str(datos.get("nombre", "")),
                                                         str(datos.get("descripcion", "")), str(datos.get("contenido", "")))
        except ValueError:
            return None
        if self.bus:
            self.bus.emitir("centinela", evento="novedad", titulo="AXIOM aprendió",
                            texto=f"🧠 {texto}\nSi no sirve: «archiva la habilidad {datos['nombre']}».")
        return texto
