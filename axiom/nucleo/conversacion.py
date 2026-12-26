"""Un pedido de principio a fin: cambio de cerebro determinista, respaldo entre cerebros, contexto y voz.

Lo que el usuario dice llega ya como texto a `procesar`; aquí se decide qué cerebro responde y qué
contexto recibe. Los métodos se mezclan en `axiom.app.Axiom` (ver axiom/nucleo/__init__.py)."""
import asyncio
import re
import time
from datetime import datetime

from axiom import config
from axiom.adjuntos import IMAGENES, pedido_de_captura
from axiom.claude_code import numero_solo, pedido_para_claude
from axiom import gpu_comfy, toma
from axiom.gpu_comfy import orden_comfy
from axiom.nucleo.cerebros import AVISO_LOCAL_CON_COMFY
from axiom.en_vivo import Cortador
from axiom.enlaces import sin_inventados
from axiom.herramientas import NO_EJECUTADA
from axiom.hud.acciones import es_error
from axiom.musica import controlar, donde_de, pedido_de_musica
from axiom.personalidad import extraer_tono, gusto_dicho, modo_por_nombre, solo_nombre
from axiom.rapido import SITIOS, Especial, Llamada, en_palabras, orden_rapida, plano
from axiom.recuerdos import recuerdo_dicho
from axiom.ventanas import NOMBRES, pedido_de_ventana

TONOS_DEL_ORBE = {"alegre", "exito", "empatico"}  # «serio» y «neutro» no mueven el orbe
_EN_FONDO: set = set()  # las revisiones de aprendizaje en curso (asyncio solo guarda referencias débiles a las tareas)
HECHO = ""  # una orden rápida que ya se dijo o se hizo a su manera (leer lo seleccionado, dictar): nada más que decir

NOMBRE_CEREBRO = {"local": "el modelo local", "claude": "Claude", "gemini": "Gemini"}
_DIAS =("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
_CAMBIO = re.compile(r"\b(?:modo|usa|usar|c[aá]mbia(?:te|r)?\s+a|p[aá]sa(?:te)?\s+a|piensa\s+con)\s+(local|claude|gemini)\b", re.I)
SE_DICE = {"local", "programado"}  # lo que llega por Telegram no se dice en voz alta


def pedido_de_cambio(texto: str) -> str | None:
    """Determinista primero: "Axi, modo local" cambia de cerebro sin gastar una llamada al LLM."""
    m = _CAMBIO.search(texto)
    return m.group(1).lower() if m and len(texto.split()) <= 6 else None


class ConversacionMixin:
    async def procesar(self, texto: str, origen: str = "local") -> str:
        if origen.startswith("aviso"):  # saludo o break: frase propia, sin cerebro y sin quedar como pedido tuyo
            tono = origen.partition(":")[2]  # «aviso:saludo» -> el orbe florece; «aviso:respirar» -> respira lento
            if tono:
                self.bus.emitir("tono", valor=tono)
            self.bus.emitir("respuesta", texto=texto, cerebro=self.activo)
            await self._decir(texto, "programado")
            return texto
        inicio = time.monotonic()
        self.bus.emitir("pedido", texto=texto, origen=origen)
        # Quién pide y qué, desde el principio: las órdenes rápidas también pasan por el Centinela (antes usaban el
        # origen del pedido anterior) y el revisor (axiom/revisor.py) compara cada acción con lo que se pidió.
        self.registro.origen, self.registro.pedido = origen, texto
        self.registro.enlaces_vistos = set()
        toma.olvidar()  # un clic del pedido anterior no cuenta: moviste el ratón para pedir esto
        if origen == "rutina" and texto in self._pasos_rutina:  # automatización con pasos fijos: sin cerebro
            respuesta = await self._pasos_de_rutina(self._pasos_rutina.pop(texto))
            self.bus.emitir("respuesta", texto=respuesta, cerebro="rutina", segundos=time.monotonic() - inicio, rapido=True)
            return respuesta
        # «Axi, …» pone el modo relajado y «AXIOM, …» el enfocado; «modo Axi» o «más humor» se resuelven aquí.
        por_nombre = modo_por_nombre(texto)
        if por_nombre:
            self._cambiar_modo(por_nombre)
        respuesta = self._comando_personalidad(texto)
        dato = recuerdo_dicho(texto) if respuesta is None and origen in ("local", "telegram") else None
        if dato:  # «recuerda que mi proyecto X es…»: al tiro y sin cerebro (axiom/recuerdos.py)
            respuesta = f"Anotado (#{self.recuerdos.anotar(dato)}): {dato}."
        if respuesta is None and origen in ("local", "telegram"):  # «2» contesta «¿en cuál sesión?»; sin contexto, pregunta
            respuesta = await self._respuesta_corta(texto, origen)
        if respuesta is None and por_nombre and solo_nombre(texto):
            respuesta = self.frases.elegir("llamado", self._modo()) or "Dime."
        musica = pedido_de_musica(texto) if respuesta is None and origen != "programado" else None
        if musica:  # «para la música», «sigue», «siguiente», «pon música»: al tiro, sin el cerebro
            try:
                respuesta = await controlar(musica, config.obtener(self.cfg, "musica.app", ""), donde_de(texto))
            except Exception as e:  # el control de Windows falló: se dice, no se cae el pedido
                respuesta = f"No pude controlar la música: {e}"
        ventana = pedido_de_ventana(texto) if respuesta is None and origen != "programado" else None
        if ventana:  # «Axi, ponme el calendario», «muéstrame mis correos»: al tiro, sin esperar al cerebro
            nombre, accion, dato = ventana
            if nombre == "pomodoro" and accion == "mostrar" and re.search(r"\bun\s+pomodoro\b", texto, re.I) \
                    and self.pomodoro.estado()["fase"] == "quieto":
                self.pomodoro.iniciar()  # «pon un pomodoro»: 25 de foco y 5 de descanso, al tiro
            extra = {"calendario": {"fecha": dato}, "correo": {"filtro": dato}}.get(nombre, {})
            self.bus.emitir("ventana", nombre=nombre, accion=accion, **extra)
            modo, cual = self._modo(), NOMBRES[nombre]
            if accion == "mostrar":
                respuesta = (self.frases.elegir(f"ver_{nombre}", modo) or self.frases.elegir("ver_ventana", modo, ventana=cual)
                             or f"Ahí está {cual}.")
            else:
                respuesta = (self.frases.elegir("cerrar_calendario" if nombre == "calendario" else "cerrar_ventana", modo)
                             or f"Cerré {cual}.")
        captura = pedido_de_captura(texto) if respuesta is None and origen != "programado" else None
        if captura:  # «qué opinas de mi pantalla», «toma una captura», «qué ves en esta captura»
            respuesta = await self._captura(*captura)
        claude = pedido_para_claude(texto) if respuesta is None and origen != "programado" else None
        if claude:  # «dile a Claude que…», «abre Claude Code en ventas», «qué está haciendo Claude»: directo, sin cerebro
            self.registro.origen = origen  # las herramientas de Claude Code anotan si el pedido vino de Telegram
            respuesta = await self.registro.ejecutar(*claude, origen=origen, via="rapido")
        comfy = orden_comfy(texto) if respuesta is None and origen != "programado" else None
        if comfy:  # «imagen con qwen: …», foto + «edita con flux: …», «video con ltx: …»: tu texto va tal cual
            respuesta = await self._orden_comfy(comfy, origen)
        rapida = orden_rapida(texto, config.obtener(self.cfg, "hud.ciudad", "Santiago")) \
            if respuesta is None and origen != "programado" else None
        if rapida is not None:  # el catálogo de órdenes rápidas: «sube el volumen», «abre Steam», «qué hora es»…
            respuesta = await self._orden_rapida(rapida)
            if respuesta == HECHO:  # ya lo dijo o lo hizo a su manera (leer lo seleccionado, dictar)
                if not self._dictando:  # dictando, el orbe queda escuchando
                    self.bus.emitir("fase", valor="reposo")
                return respuesta
        if respuesta is not None:
            self.bus.emitir("respuesta", texto=respuesta, cerebro=self.activo, segundos=time.monotonic() - inicio,
                            rapido=True)
            await self._decir(respuesta, origen)
            return respuesta
        gusto = gusto_dicho(texto) if origen != "programado" else None
        if gusto and self.gustos.anotar_gusto(gusto).startswith("Anotado"):
            # Queda anotado aunque el cerebro se olvide de llamar anotar_gusto; ya va en el bloque de este pedido.
            self.bus.emitir("tono", valor="gusto")
        cambio = pedido_de_cambio(texto)
        if cambio and self.activar(cambio):
            nombre = NOMBRE_CEREBRO.get(cambio, cambio)
            respuesta = self.frases.elegir("cambio_cerebro", self._modo(), cerebro=nombre) or f"Listo, ahora pienso con {nombre}."
            self.bus.emitir("respuesta", texto=respuesta, cerebro=cambio)
            await self._decir(respuesta, origen)
            return respuesta
        if cambio == "local" and self.activo != "local":  # activar lo negó: ComfyUI está abierto (axiom/gpu_comfy.py)
            self.bus.emitir("respuesta", texto=AVISO_LOCAL_CON_COMFY, cerebro=self.activo)
            await self._decir(AVISO_LOCAL_CON_COMFY, origen)
            return AVISO_LOCAL_CON_COMFY

        self.registro.origen = origen
        self.bus.emitir("fase", valor="pensando", cerebro=self.activo)
        desde_telegram = self.adjuntos.de_telegram(texto)  # «resume el PDF que te mandé por Telegram»
        if desde_telegram and not self.adjuntos.pendientes:
            await self.adjuntos.adjuntar(desde_telegram)
        de_rutina = self._archivos_rutina.pop(texto, None) if origen == "rutina" else None
        if de_rutina:  # lo que llegó y disparó la rutina: el cerebro lo lee en vez de imaginarlo
            await self.adjuntos.adjuntar(de_rutina)
        pedido = await self.adjuntos.preparar(texto, self.activo)  # archivos o capturas pendientes, una sola vez
        pedido = await self._con_seleccion(texto, pedido)  # «traduce lo que tengo seleccionado», «resume lo que copié»
        orden = [self.activo, *[n for n in self.cfg.get("respaldo", []) if n != self.activo]]
        if "local" in orden and gpu_comfy.abierto():  # regla 2: con ComfyUI abierto, nunca el local (ni de respaldo)
            if self.activo == "local" and self.cerebro_online():
                self._antes_de_comfy["cerebro"] = "local"
                self.activar(self.cerebro_online())
                self._guardia_comfy()
                self.bus.emitir("estado", valor=AVISO_LOCAL_CON_COMFY)
            orden = [n for n in orden if n != "local"] or orden  # sin ningún online, el local es lo único que hay
        nombre, respuesta = "ninguno", "Ningún cerebro respondió. Revisa internet, las claves o el servidor local."
        modelo, tono, cerebro = None, "neutro", None
        # Streaming: el texto aparece en el chat y cada frase suena apenas está completa, sin esperar el final.
        if self.voz and origen in SE_DICE:
            self.voz.preparar()  # la voz de la GPU carga mientras el cerebro piensa (regla de la VRAM: no queda en reposo)
        vivo = {"locucion": self.voz.en_vivo() if self.voz and origen in SE_DICE else None, "primera": None, "cerebro": ""}

        def en_vivo(trozo: str | None) -> None:
            locucion = vivo["locucion"]
            if trozo is None:  # el cerebro se retractó o falló: lo escrito se borra y lo que sonaba se corta
                self.bus.emitir("delta", texto=None, cerebro=vivo["cerebro"])
                vivo["cortador"] = Cortador()
                if locucion is not None and locucion.algo_dicho:
                    locucion.cancelar()
                    vivo["locucion"] = self.voz.en_vivo()
                return
            if vivo["primera"] is None:
                vivo["primera"] = time.monotonic() - inicio
            self.bus.emitir("delta", texto=trozo, cerebro=vivo["cerebro"])
            if locucion is not None:
                locucion.agregar(vivo.setdefault("cortador", Cortador()).agregar(trozo))

        hechas: list[str] = []  # lo que alcanzó a hacer un cerebro que falló: el de respaldo no lo repite
        try:
            for candidato in orden:
                vivo["cerebro"] = candidato
                self.registro.ejecutadas = []
                try:
                    cerebro = self._cerebro(candidato)
                    entrada = self._con_contexto(candidato, texto, pedido)
                    if hechas:
                        entrada = (f"[Nota de AXIOM: el cerebro anterior falló, pero antes ya hizo esto; NO lo repitas, "
                                   f"sigue desde ahí: {'; '.join(hechas)}]\n\n{entrada}")
                    # La etiqueta [tono: …] sale aquí, antes de la pantalla, la voz, la memoria y el diario.
                    respuesta, tono = extraer_tono(await cerebro.responder(entrada, en_vivo=en_vivo))
                    if candidato != "claude":  # Claude lee la web con sus propias herramientas: AXIOM no ve sus fuentes
                        respuesta = sin_inventados(respuesta, self.registro.enlaces_vistos, texto)
                    nombre, modelo = candidato, getattr(cerebro, "ultimo_modelo", None)
                    self._sesion.append((nombre, texto, respuesta))
                    self._visto[nombre] = len(self._sesion)
                    self._hora_respuesta = time.monotonic()  # un «2» después de esto puede ser la respuesta a lo que preguntó
                    break
                except Exception as e:
                    hechas += self.registro.ejecutadas
                    en_vivo(None)
                    self.bus.emitir("error", texto=f"{candidato} falló: {e}")
                    await self._descartar(candidato)
            if origen.startswith("encargo"):  # el verificador del encargo mira lo que se hizo, no solo lo que se dijo
                self._hechas_encargo[texto] = hechas + list(self.registro.ejecutadas)
            aprendiz = getattr(self, "aprendiz", None)
            if aprendiz is not None:  # bucle de aprendizaje de Hermes: en segundo plano, no demora tu respuesta
                tarea = asyncio.ensure_future(aprendiz.revisar(texto, list(self.registro.ejecutadas), respuesta, origen))
                _EN_FONDO.add(tarea)
                tarea.add_done_callback(_EN_FONDO.discard)
            velocidad = getattr(cerebro, "velocidad", None) if nombre == "local" else None
            self.bus.emitir("respuesta", texto=respuesta, cerebro=nombre, modelo=modelo, segundos=time.monotonic() - inicio,
                            primera=vivo["primera"], velocidad=velocidad)
            if tono in TONOS_DEL_ORBE:
                self.bus.emitir("tono", valor=tono)
            locucion = vivo["locucion"]
            if locucion is not None and locucion.algo_dicho:
                locucion.agregar(vivo["cortador"].terminar())
                await self._terminar_locucion(locucion)
            else:
                await self._decir(respuesta, origen)
            return respuesta
        finally:
            if vivo["locucion"] is not None:
                vivo["locucion"].terminar()  # nunca queda un hilo de voz esperando (cancelado o con error)

    async def recibido_de_telegram(self, rutas: list, pedido: str) -> str | None:
        """Archivos que llegaron desde el celular: aviso en el chat y quedan a mano («resume lo que te mandé por
        Telegram»). Si venían con un pedido («resúmelo», «¿qué dice?»), se hace con ellos y la respuesta vuelve allá."""
        from axiom.puerta_telegram import tamano

        for ruta in rutas:
            self.bus.emitir("recibido", nombre=ruta.name, ruta=str(ruta), detalle=tamano(ruta.stat().st_size))
        self.adjuntos.recibidos = list(rutas)
        if not pedido:
            return None
        await self.adjuntos.adjuntar(rutas)  # van pegados a este pedido
        return await self.encolar(pedido, "telegram")

    async def _con_seleccion(self, texto: str, pedido: str) -> str:
        """«Traduce lo que tengo seleccionado», «resume lo que acabo de copiar»: el texto va pegado al pedido."""
        from axiom.portapapeles import COPIADO, SELECCION
        from axiom.secretos import ocultar
        from axiom.seleccion import texto_del_portapapeles, texto_seleccionado

        if not (SELECCION.search(texto) or COPIADO.search(texto)):
            return pedido
        etiqueta, contenido = "Texto que el usuario tiene seleccionado", ""
        if SELECCION.search(texto):  # escrito en el chat de AXIOM no hay selección afuera: queda lo último copiado
            contenido = await asyncio.to_thread(texto_seleccionado)
        if not contenido:
            etiqueta = "Lo último que el usuario copió"
            contenido = self.portapapeles.ultimo() or await asyncio.to_thread(texto_del_portapapeles)
        if not contenido:
            return pedido
        return f"[{etiqueta}]\n{ocultar(contenido)[:8000]}\n[Fin del texto]\n\n{pedido}"

    async def _terminar_locucion(self, locucion) -> None:
        """La respuesta ya empezó a sonar mientras llegaba: se espera a que termine la última frase."""
        locucion.terminar()
        self.bus.emitir("fase", valor="hablando")
        await asyncio.to_thread(locucion.esperar)
        if locucion.error is not None and str(locucion.error) != self._error_voz:
            self._error_voz = str(locucion.error)
            self.bus.emitir("error", texto=f"no pude hablar (¿parlantes o audífonos desconectados?): {locucion.error}")
        self.bus.emitir("fase", valor="reposo")

    async def _orden_comfy(self, orden: dict, origen: str) -> str:
        """Una orden directa a ComfyUI, sin pasar por el cerebro (que reescribía tu prompt en inglés, visto). Las fotos:
        las que venían con el mensaje; con «edita»/«anima» sin foto, la última que mandaste por Telegram (15 min)."""
        self.registro.origen = origen
        if orden["tipo"] == "flujos":
            return await self.registro.ejecutar("flujos_comfyui", {}, origen=origen, via="rapido")
        fotos = [a.ruta for a in self.adjuntos.pendientes if a.es_imagen]
        if fotos:
            self.adjuntos.pendientes = [a for a in self.adjuntos.pendientes if not a.es_imagen]
        elif orden["editar"]:
            fotos = [r for r in self.adjuntos.recibidos if r.suffix.lower() in IMAGENES and r.exists()
                     and time.time() - r.stat().st_mtime < 900]
        herramienta = "generar_video" if orden["tipo"] == "video" else "generar_imagen"
        return await self.registro.ejecutar(herramienta, {"prompt": orden["prompt"], "flujo": orden["flujo"],
                                                          "imagenes": ";".join(map(str, fotos))}, origen=origen, via="rapido")

    async def _respuesta_corta(self, texto: str, origen: str) -> str | None:
        """Lo que contesta una pregunta de AXIOM sin pasar por el cerebro. «2», «la dos», «nueva» o «no» después de
        «¿en cuál sesión de Claude Code?» resuelven esa pregunta. Un número suelto que no contesta nada se pregunta:
        antes se fue al cerebro sin contexto y puso la canción 2 de la cola (visto)."""
        claude = getattr(self, "claude_code", None)
        if claude is not None and claude.pendiente is not None:
            try:
                resuelto = await asyncio.to_thread(claude.resolver_pendiente, texto)
            except (ValueError, OSError) as e:
                return f"No pude con Claude Code: {e}"
            if resuelto is not None:
                return resuelto
        n = numero_solo(texto)
        if n is None:
            return None
        sesion = getattr(self, "_sesion", [])
        ultima = sesion[-1][2] if sesion else ""
        reciente = time.monotonic() - getattr(self, "_hora_respuesta", -1e9) < 600
        if reciente and ("?" in ultima or re.search(r"(?m)^\s*\d+[.)]\s", ultima)):
            return None  # el cerebro acaba de preguntar o de listar opciones: sabe qué es ese número
        return (f"¿A qué te refieres con «{texto.strip()}»? Dime qué quieres hacer, por ejemplo «pon la canción {n} "
                f"de la cola» o «usa la sesión {n} de Claude Code».")

    async def _orden_rapida(self, accion) -> str | None:
        """Una orden del catálogo (axiom/rapido.py). None = no se pudo: el pedido sigue al cerebro."""
        if isinstance(accion, str):
            return accion
        if isinstance(accion, Especial):
            return await self._especial(accion)
        resultado = await self.registro.ejecutar(accion.herramienta, accion.args, via="rapido")
        if resultado.startswith(NO_EJECUTADA):
            return f"Ok, no lo hice ({resultado.split(': ', 1)[-1].rstrip('.')})."
        if es_error(resultado) or resultado.startswith("No encontré"):
            self.bus.emitir("estado", valor=f"orden rápida sin éxito ({resultado[:60]}): le pregunto al cerebro")
            return None
        return accion.respuesta or resultado

    async def _especial(self, accion) -> str | None:
        if accion.nombre == "abrir":
            nombre = plano(accion.dato)
            if nombre == "youtube music" and config.obtener(self.cfg, "musica.app", ""):
                nombre, accion = "", Llamada("abrir", {"objetivo": config.obtener(self.cfg, "musica.app", "")}, "Abriendo YouTube Music.")
            elif nombre in SITIOS:  # «abre youtube»: la página, no una app que se llame parecido
                accion = Llamada("abrir", {"objetivo": SITIOS[nombre]}, f"Abriendo {accion.dato}.")
            else:
                accion = Llamada("abrir", {"objetivo": accion.dato})
            return await self._orden_rapida(accion)
        if accion.nombre == "ram_cpu":
            import psutil

            memoria = psutil.virtual_memory()
            cpu = await asyncio.to_thread(psutil.cpu_percent, 0.3)
            usada = f"{memoria.used / 2**30:.1f}".replace(".", ",")
            return f"CPU al {cpu:.0f} %. RAM: {usada} de {memoria.total / 2**30:.0f} GB ({memoria.percent:.0f} %)."
        if accion.nombre == "indicador":
            from axiom.hud.datos import _pedir, leer_indicadores

            try:
                valores = await asyncio.to_thread(lambda: leer_indicadores(_pedir("https://mindicador.cl/api", 6).decode()))
            except Exception:
                return "No pude consultar los indicadores: mindicador.cl no responde ahora."
            clave = {"dolar": "dolar", "uf": "uf", "euro": "euro"}[accion.dato]
            nombre = {"dolar": "El dólar", "uf": "La UF", "euro": "El euro"}[clave]
            return f"{nombre} está a ${en_palabras(round(valores[clave], 2))}." if clave in valores else None
        if accion.nombre == "leer_seleccion":
            from axiom.seleccion import texto_del_portapapeles, texto_seleccionado

            texto = await asyncio.to_thread(texto_seleccionado) or await asyncio.to_thread(texto_del_portapapeles)
            await self.leer_en_voz(texto)
            return HECHO
        if accion.nombre == "dictar":
            self.dictar()
            return HECHO
        if accion.nombre.startswith("ytm"):
            return await self._youtube_music(accion)
        return None

    async def _youtube_music(self, accion) -> str | None:
        """La app de YouTube Music por su API (axiom/ytmusic.py): si está cerrada, se abre sola. Solo sin la app de
        escritorio instalada, «pon X» va al navegador."""
        from axiom import ytmusic

        if accion.nombre == "ytm_preparar":
            return await asyncio.to_thread(ytmusic.preparar_app)
        if accion.nombre == "ytm_reproducir" and not ytmusic.EXE_APP.exists():
            return await self._orden_rapida(Llamada("reproducir", {"busqueda": accion.dato, "donde": "youtube_music"}))
        ytm = ytmusic.YouTubeMusic()
        accion_, _sep, valor = accion.dato.partition(":")
        llamadas = {"ytm_reproducir": (ytm.reproducir, accion.dato, "ahora"),
                    "ytm_siguiente": (ytm.reproducir, accion.dato, "siguiente"),
                    "ytm_al_final": (ytm.reproducir, accion.dato, "al_final"),
                    "ytm_control": (ytm.control, accion.dato), "ytm_repetir": (ytm.repetir, accion.dato),
                    "ytm_tiempo": (ytm.tiempo, accion_, int(float(valor or 0)))}
        funcion, *args = llamadas[accion.nombre]
        try:
            return await asyncio.to_thread(funcion, *args)
        except (RuntimeError, ValueError, ytmusic.NoDisponible) as e:
            return f"No pude con YouTube Music: {e}"

    async def _captura(self, cual: str, opinion: bool) -> str | None:
        """Saca una captura nueva o toma la última que sacaste y la deja pegada al pedido. Devuelve una respuesta
        solo si no hace falta el cerebro («toma una captura» a secas) o si no hay captura."""
        try:
            if cual == "nueva":
                adjunto = await self.adjuntos.capturar()
                if not opinion:
                    return (f"Listo, guardé la captura en Documentos/AXIOM/Capturas ({adjunto.nombre}). "
                            "¿Qué quieres que te diga de ella?")
                return None
            if any(a.es_imagen for a in self.adjuntos.pendientes):
                return None  # la imagen que arrastraste ya va con este pedido
            ruta = self.adjuntos.ultima_captura()
            if ruta and ruta.name not in self.adjuntos.todos:
                await self.adjuntos.adjuntar([ruta])
            elif ruta is None and not any(a.es_imagen for a in self.adjuntos.todos.values()):
                return "No veo ninguna captura de los últimos 15 minutos. Dime «toma una captura» y la miro."
            return None
        except Exception as e:  # sin permiso para capturar o disco lleno: se dice, no se cae el pedido
            return f"No pude sacar la captura: {e}"

    def _con_contexto(self, cerebro: str, texto: str, pedido: str | None = None) -> str:
        """Lo que el cerebro necesita además del pedido (`pedido` = el texto con los archivos adjuntos pegados):
        - turnos que respondió otro cerebro (cambio o respaldo), para no perder el hilo;
        - la habilidad que el pedido nombra, adjunta sin esperar a que el modelo la pida."""
        partes = []
        faltan = [t for t in self._sesion[self._visto.get(cerebro, 0):] if t[0] != cerebro][-6:]
        if faltan:
            lineas = "\n".join(f"Usuario: {p[:400]}\nAXIOM ({c}): {r[:400]}" for c, p, r in faltan)
            partes.append(f"[Contexto: lo último que hablamos con otro cerebro]\n{lineas}\n[Fin del contexto]")
        habilidad = self.habilidades.coincidencia(texto)
        if habilidad:
            partes.append(f"[Habilidad '{habilidad}': síguela para este pedido]\n{self.habilidades.instrucciones(habilidad)}\n[Fin de la habilidad]")
        # Modo, humor, ejemplos de cómo suena y gustos anotados: aquí y no en el prompt de sistema, así cambiarlos
        # no recrea el cerebro (eso borraría el chat) y sirve igual para Claude, Gemini y el local.
        partes.append(self._contexto_personalidad())
        novedades = getattr(self, "_novedades", None)  # ComfyUI terminó, falló o lo relancé (ya se lo dije al usuario)
        if novedades:
            partes.append("[Lo que pasó con sus imágenes y videos desde el último pedido (avisos de AXIOM que ya le "
                          "llegaron; los reintentos los hace AXIOM solo)]\n" + "\n".join(f"- {n}" for n in novedades)
                          + "\n[Fin de los avisos]")
            self._novedades = []
        recuerdos = getattr(self, "recuerdos", None)  # solo los que calzan con este pedido (axiom/recuerdos.py)
        if recuerdos is not None:
            partes.append(recuerdos.contexto(texto))
        # Con la hora a la vista ningún cerebro la inventa (el de 4B lo hizo 1 de 3 veces sin esto).
        ahora = datetime.now()
        partes.append(f"[Ahora: {_DIAS[ahora.weekday()]} {ahora.day} de {_MESES[ahora.month - 1]} de {ahora.year}, {ahora:%H:%M}]")
        return "\n\n".join([*(p for p in partes if p), pedido or texto])

    async def _pasos_de_rutina(self, rutina: dict) -> str:
        """Una automatización con pasos fijos (axiom/rutinas.py): cada paso es una herramienta con sus argumentos ya
        validados y las variables del evento rellenadas; pasa por el Centinela; se corta en el primero que falle."""
        from axiom.rutinas import rellenar

        datos, lineas = rutina.get("datos") or {}, []
        for n, paso in enumerate(rutina["pasos"], 1):
            args = {clave: rellenar(valor, datos) for clave, valor in paso["args"].items()}
            resultado = await self.registro.ejecutar(paso["herramienta"], args, origen="rutina", via="rutina")
            lineas.append(f"{n}. {paso['herramienta']}: {resultado[:300]}")
            if resultado.startswith(NO_EJECUTADA) or es_error(resultado):
                lineas.append(f"Me detuve en el paso {n}: los siguientes no se hicieron.")
                break
        return "\n".join(lineas)

    async def leer_en_voz(self, texto: str) -> None:
        """Atajo de leer (hud.atajo_leer): dice en voz alta lo que tenías seleccionado, sin pasar por el cerebro,
        y lo deja en el chat en gris por si quieres convertirlo en un pedido."""
        texto = texto.strip()
        if not texto:
            self.bus.emitir("estado", valor="No había texto seleccionado: selecciónalo y aprieta el atajo de nuevo")
            return
        self.bus.emitir("propuesta", texto=texto)
        if not self.voz:
            self.bus.emitir("estado", valor="La voz está apagada (Configuración > General > Habla)")
            return
        await self._decir(texto, "local")

    async def _decir(self, texto: str, origen: str) -> None:
        if self.voz and origen in SE_DICE:
            self.bus.emitir("fase", valor="hablando")
            try:
                await asyncio.to_thread(self.voz.decir, texto)
            except Exception as e:  # sin parlantes o con el audio ocupado: la respuesta igual queda en pantalla
                if str(e) != self._error_voz:  # una vez, no en cada respuesta (sin parlantes salía siempre)
                    self._error_voz = str(e)
                    self.bitacora.excepcion("la voz falló", type(e), e, e.__traceback__)
                    self.bus.emitir("error", texto=f"no pude hablar (¿parlantes o audífonos desconectados?): {e}")
            else:
                self._error_voz = None
        self.bus.emitir("fase", valor="reposo")
