"""Cerebro para cualquier servidor con API compatible con OpenAI:
llama.cpp (llama-server) y Gemini (endpoint /v1beta/openai/). AXIOM corre el
bucle de herramientas, así ambos usan exactamente las mismas herramientas y
el mismo Centinela."""
import asyncio
import re
import subprocess
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from openai import (APIConnectionError, APIError, AsyncOpenAI, AuthenticationError, BadRequestError, NotFoundError,
                    PermissionDeniedError, RateLimitError)
from openai.types.chat import ChatCompletion

from axiom.herramientas import NO_EJECUTADA
from axiom.hud.acciones import es_error

_PENSAMIENTO = re.compile(r"<think>.*?</think>", re.S)
# «Modos centinela y vigía activados» sin llamar nada (Gemma, 31/10): activar y vigilar también son acciones.
_AFIRMA_ACCION = re.compile(r"\b(ya (est[aá]|lo|qued)|listo|hecho|abr[ií]|abiert[oa]|cerr[eé]|cerrad[oa]|reproduc\w*|sonando|puse|pongo|"
                            r"activ[eé]|activad[oa]s?|encend[ií]|vigilar[eé])\b", re.I)
_INSISTIR = ("[Aviso de AXIOM] En este pedido no usaste ninguna herramienta, así que eso NO pasó. "
             "Si hay que hacerlo, llama la herramienta ahora. Si no puedes, dilo en una frase.")
# Herramientas cuyo resultado ya es la respuesta («Volumen en 40%.», «Listo, te mandé 4 archivos a Telegram: …»). Si el
# pedido era solo eso, no se le pide al modelo que lo repita con otras palabras: se ahorra un viaje entero a la nube.
DIRECTAS = {"volumen", "multimedia", "abrir", "cerrar", "energia", "cambiar_dispositivo_audio", "enviar_a_telegram",
            "generar_imagen", "generar_video", "perfil_rendimiento"}
_OTRA_COSA = re.compile(r"\b(?:y|e|luego|despu[eé]s|tambi[eé]n|adem[aá]s|antes|pero|entonces|si)\b", re.I)


def pedido_simple(entrada: str) -> bool:
    """¿Pide una sola cosa? «sube el volumen y abre Steam» no: el modelo tiene que seguir después del volumen.
    La entrada trae bloques de contexto antes; el pedido del usuario es el último párrafo."""
    return not _OTRA_COSA.search(entrada.rsplit("\n\n", 1)[-1])


RECHAZOS = Path(__file__).resolve().parents[2] / "logs" / "rechazos"
ESPERA_REINTENTO = 1.0  # s antes de reintentar el mismo modelo


def _otro_intento(error: Exception) -> bool:
    """¿Vale la pena reintentar el MISMO modelo? Saturado (503), caído (500), un 400 «invalid argument» que Gemini da
    de vez en cuando (29-30/10: con el mismo pedido otro intento pasó) o la red, sí. Sin cuota (429) o un modelo que
    no existe o no se te permite (404/403), no: se pasa directo al siguiente."""
    return not isinstance(error, (RateLimitError, NotFoundError, PermissionDeniedError))


def _motivo(error: Exception | None) -> str:
    codigo = getattr(error, "status_code", None)
    return str(codigo) if codigo else "sin conexión" if isinstance(error, APIConnectionError) else type(error).__name__


def _guardar_rechazo(mensajes: list[dict], opcionales: dict, error: Exception) -> None:
    """Un pedido que el proveedor rechazó (400), sin el prompt de sistema: para saber qué argumento no le gustó. Quedan
    los últimos 10 en logs/rechazos."""
    import json

    try:
        RECHAZOS.mkdir(parents=True, exist_ok=True)
        datos = {"error": str(error)[:2000], "herramientas": [h["function"]["name"] for h in opcionales.get("tools", [])],
                 "mensajes": mensajes[1:]}
        (RECHAZOS / f"{time.strftime('%Y%m%d-%H%M%S')}.json").write_text(
            json.dumps(datos, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        for viejo in sorted(RECHAZOS.glob("*.json"))[:-10]:
            viejo.unlink()
    except OSError:
        pass


def _solo_lectura(registro, nombres) -> bool:
    """Herramientas que solo leen (riesgo «seguro»): se pueden correr a la vez. Las demás van en orden: abrir el Bloc de
    notas y escribir en él no pueden cruzarse."""
    herramientas = getattr(registro, "herramientas", {})
    return all(getattr(herramientas.get(n), "riesgo", None) == "seguro" for n in nombres)


@dataclass
class _Intento:
    """Un modelo respondiendo por streaming en su propia tarea (ver CerebroOpenAI._carrera)."""
    modelo: str
    cola: asyncio.Queue = field(default_factory=asyncio.Queue)
    hablo: asyncio.Event = field(default_factory=asyncio.Event)  # llegó el primer trozo, o terminó
    recibio: bool = False
    error: Exception | None = None
    fuera: bool = False
    tarea: asyncio.Task | None = None


class CerebroOpenAI:
    def __init__(self, nombre: str, base_url: str, modelo: str, prompt: str, registro, api_key: str = "",
                 plugins="*", max_pasos: int = 8, max_turnos: int = 6, extra_body: dict | None = None,
                 arranque: list[str] | None = None, bus=None, max_tokens: int | None = None,
                 modelo_respaldo: str | list[str] | None = None, antes_de_arrancar=None,
                 apagar_tras_s: float | None = None, primer_token_s: float | None = None,
                 intentos_por_modelo: int = 1, mas_modelos=None):
        self.nombre = nombre
        # Gemini (pedido 2026-10-30): cada modelo se reintenta y después se prueban los demás que tu clave ve en la API
        # (mas_modelos() -> list[str]); solo cuando ninguno pudo, el pedido pasa al cerebro de respaldo (el local).
        self._intentos = max(1, int(intentos_por_modelo))
        self._mas_modelos = mas_modelos
        # Si el modelo no empieza a responder en estos segundos, se lanza también el de respaldo y gana el que hable
        # primero (visto 2026-10-29: gemini-3.5-flash-lite tardaba 16-23 s en la primera palabra). None = esperar.
        self._primer_token_s = primer_token_s
        self._antes_de_arrancar = antes_de_arrancar  # p. ej. soltar la GPU que tiene Gemma antes de cargar el modelo local
        self._apagar_tras_s = apagar_tras_s  # segundos sin uso para apagar llama-server; None = nunca
        self._en_vuelo = 0  # pedidos en curso: nunca se apaga el servidor a mitad de una respuesta
        self.velocidad: float | None = None  # tok/s de la última respuesta (llama-server lo manda en «timings»)
        self.tokens_ultima: int | None = None
        self._ultimo_uso = time.monotonic()
        self._vigilante: threading.Thread | None = None
        # max_retries=1: con 429 el cliente esperaba y reintentaba solo; mejor pasar rápido al modelo de respaldo.
        self._cliente = AsyncOpenAI(base_url=base_url, api_key=api_key or "sin-clave", timeout=180, max_retries=1)
        self._modelo_respaldo = modelo_respaldo
        self.ultimo_modelo = modelo
        self._base_url = base_url
        self._modelo = modelo
        self._prompt = prompt
        self._registro = registro
        self._plugins = plugins
        self._max_pasos = max_pasos
        self._max_turnos = max_turnos
        self._extra_body = extra_body or {}
        self._arranque = arranque
        self._bus = bus
        self._max_tokens = max_tokens  # tope: un modelo chico puede entrar en bucle y escribir 85 mil caracteres (visto)
        self._historial: list[list[dict]] = []  # un turno = pedido, llamadas a herramientas y respuesta
        self._servidor_listo = arranque is None
        self._proceso: subprocess.Popen | None = None
        self._candado = threading.RLock()  # RLock: el vigilante revisa y apaga bajo el mismo candado

    async def responder(self, texto: str, en_vivo=None) -> str:
        """en_vivo(trozo): el texto va saliendo mientras el modelo escribe (streaming); en_vivo(None) = borra lo
        escrito (el modelo se retractó). Sin en_vivo, la respuesta llega entera al final."""
        with self._candado:
            self._en_vuelo += 1
        try:
            return await self._responder(texto, en_vivo)
        finally:
            with self._candado:
                self._en_vuelo -= 1
                self._ultimo_uso = time.monotonic()

    async def _responder(self, texto: str, en_vivo=None) -> str:
        await asyncio.to_thread(self._asegurar_servidor)
        anteriores = [m for turno in self._historial for m in turno]
        mensajes = [{"role": "system", "content": self._prompt}, *anteriores, {"role": "user", "content": texto}]
        herramientas = self._registro.schemas_openai(self._plugins)
        opcionales = {"tools": herramientas} if herramientas else {}
        if self._max_tokens:
            opcionales["max_tokens"] = self._max_tokens
        pasos: list[dict] = []  # llamadas y resultados de este pedido: van al historial
        insistido = False
        for _ in range(self._max_pasos):
            try:
                r = await self._completar(en_vivo, messages=mensajes, extra_body=self._extra_body, **opcionales)
            except BadRequestError as e:
                # 29/10: Gemini respondió 400 «invalid argument» con los 3 modelos y el pedido cayó al modelo local
                # (~70 s). Si hay conversación anterior, se reintenta sin ella; el rechazo queda guardado para ver qué fue
                # (también el primero de la conversación: el 30/10 pasó así y no quedó nada para revisar).
                _guardar_rechazo(mensajes, opcionales, e)
                if pasos or insistido or len(mensajes) <= 2:
                    raise
                if self._bus:
                    self._bus.emitir("estado", valor="el cerebro rechazó el pedido (400): lo reintento sin la conversación anterior")
                self._historial, mensajes = [], [mensajes[0], mensajes[-1]]
                r = await self._completar(en_vivo, messages=mensajes, extra_body=self._extra_body, **opcionales)
            msg = r.choices[0].message
            if not msg.tool_calls:
                respuesta = _PENSAMIENTO.sub("", msg.content or "").strip() or "(sin respuesta)"
                if herramientas and not pasos and not insistido and _AFIRMA_ACCION.search(respuesta):
                    # Los modelos locales dicen "ya está reproduciendo" sin llamar nada (visto con 4B y 35B).
                    insistido = True
                    mensajes += [{"role": "assistant", "content": respuesta}, {"role": "user", "content": _INSISTIR}]
                    if en_vivo:
                        en_vivo(None)  # eso no pasó: se borra del chat y se calla
                    continue
                if r.choices[0].finish_reason == "length":
                    respuesta += " […respuesta cortada por largo]"
                return self._recordar(texto, respuesta, pasos)
            # model_dump conserva campos extra del proveedor (ej. la firma de pensamiento de Gemini 3).
            llamada_msg = msg.model_dump(exclude_none=True)
            mensajes.append(llamada_msg)
            llamadas, textos = msg.tool_calls, []
            nombres = [llamada.function.name for llamada in llamadas]
            if len(llamadas) > 1 and _solo_lectura(self._registro, nombres):
                # clima + correos + agenda a la vez: tarda lo que la más lenta, no la suma
                textos = await asyncio.gather(*(self._registro.ejecutar(n, ll.function.arguments)
                                                for n, ll in zip(nombres, llamadas)))
            else:
                for llamada in llamadas:
                    textos.append(await self._registro.ejecutar(llamada.function.name, llamada.function.arguments))
                    if textos[-1].startswith(NO_EJECUTADA):
                        break
            negado = next((t for t in textos if t.startswith(NO_EJECUTADA)), None)
            if negado:
                # El modelo local reintentó 6 veces lo mismo tras un "no" (visto): un no cierra el pedido.
                return self._recordar(texto, f"Ok, no lo hice ({negado.split(': ', 1)[-1].rstrip('.')}).", pasos)
            resultados = [{"role": "tool", "tool_call_id": ll.id, "content": t} for ll, t in zip(llamadas, textos)]
            mensajes += resultados
            pasos += [llamada_msg, *({**m, "content": m["content"][:300]} for m in resultados)]
            if set(nombres) <= DIRECTAS and not any(map(es_error, textos)) and pedido_simple(texto):
                respuesta = " ".join(textos)
                if en_vivo:
                    en_vivo(respuesta)  # se ve y se dice igual que una respuesta que llega en vivo
                return self._recordar(texto, respuesta, pasos)
        return self._recordar(texto, "No terminé: llegué al límite de pasos con herramientas.", pasos)

    def _modelos(self) -> list[str]:
        """El elegido, los de respaldo y (Gemini) los demás de la API, sin repetir."""
        respaldos = self._modelo_respaldo if isinstance(self._modelo_respaldo, list) else [self._modelo_respaldo]
        try:
            extra = list(self._mas_modelos()) if self._mas_modelos else []
        except Exception:  # sin la lista de la API siguen los de la config
            extra = []
        return list(dict.fromkeys(m for m in (self._modelo, *respaldos, *extra) if m))

    async def _completar(self, en_vivo=None, **kwargs):
        """Cada modelo hasta `intentos_por_modelo` veces (si vale la pena: _otro_intento) y después el siguiente, hasta
        que no quede ninguno. Visto: el tier gratis de Gemini da 503 "high demand" seguido y a veces 400 «invalid
        argument»; antes eso mandaba el pedido al modelo local (~40 s cargando). Una clave mala (401) corta al tiro."""
        modelos = self._modelos()
        if en_vivo is not None:
            r = await self._carrera(modelos, en_vivo, kwargs)
            return self._anotar(r, r.model)
        error = None
        for i, modelo in enumerate(modelos):
            for vez in range(self._intentos):
                try:
                    return self._anotar(await self._cliente.chat.completions.create(model=modelo, **kwargs), modelo)
                except AuthenticationError:
                    raise
                except APIError as e:
                    error = e
                    if not _otro_intento(e) or vez + 1 == self._intentos:
                        break
                    await asyncio.sleep(ESPERA_REINTENTO)
            if self._bus and i + 1 < len(modelos):
                self._bus.emitir("estado", valor=f"{modelo} falló ({_motivo(error)}): pruebo {modelos[i + 1]}")
        raise error

    def _anotar(self, r, modelo: str):
        self.ultimo_modelo = modelo  # para el gráfico de uso por modelo
        tiempos = getattr(r, "timings", None) or (getattr(r, "model_extra", None) or {}).get("timings")
        if isinstance(tiempos, dict) and tiempos.get("predicted_per_second"):  # solo llama-server lo trae
            self.velocidad, self.tokens_ultima = tiempos["predicted_per_second"], tiempos.get("predicted_n")
        return r

    async def _carrera(self, modelos: list[str], en_vivo, kwargs: dict) -> ChatCompletion:
        """Streaming con respaldo: un modelo que falla sin decir nada se reintenta (si vale la pena, hasta
        `intentos_por_modelo`) y si no, se pasa al siguiente al tiro. Y si el modelo no dice nada en `primer_token_s`,
        se lanza también el siguiente SIN cortar el primero: gana el que hable antes."""
        restantes, intentos, ultimo_error = list(modelos), [], None
        veces: dict[str, int] = {}

        def lanzar(repetir: str | None = None, motivo: str = "no responde") -> None:
            intento = _Intento(repetir or restantes.pop(0))
            veces[intento.modelo] = veces.get(intento.modelo, 0) + 1
            intento.tarea = asyncio.create_task(self._leer(intento, kwargs))
            if intentos and self._bus:
                self._bus.emitir("estado", valor=f"{intento.modelo} falló ({motivo}): lo intento otra vez" if repetir
                                 else f"{intentos[-1].modelo} {motivo}: pruebo también {intento.modelo}")
            intentos.append(intento)

        lanzar()
        try:
            while True:
                ganador = None
                for intento in (i for i in intentos if not i.fuera and i.hablo.is_set()):
                    if intento.recibio or intento.error is None:
                        ganador = intento
                        break
                    intento.fuera, ultimo_error = True, intento.error  # falló sin decir nada
                    if isinstance(intento.error, AuthenticationError):
                        raise intento.error  # la clave está mala: ningún modelo va a andar
                    if _otro_intento(intento.error) and veces[intento.modelo] < self._intentos:
                        await asyncio.sleep(ESPERA_REINTENTO)
                        lanzar(intento.modelo, _motivo(intento.error))
                    elif restantes:
                        lanzar(motivo=f"falló ({_motivo(intento.error)})")
                if ganador:
                    break
                vivos = [i for i in intentos if not i.fuera]
                if not vivos:
                    raise ultimo_error
                esperas = [asyncio.ensure_future(i.hablo.wait()) for i in vivos]
                listas, _ = await asyncio.wait(esperas, return_when=asyncio.FIRST_COMPLETED,
                                               timeout=self._primer_token_s if restantes else None)
                for espera in esperas:
                    espera.cancel()
                if not listas:
                    lanzar()
            for intento in intentos:
                if intento is not ganador and not intento.tarea.done():
                    intento.tarea.cancel()  # el que perdió no sigue gastando cuota

            async def trozos():
                while (trozo := await ganador.cola.get()) is not None:
                    yield trozo
                if ganador.error is not None:  # se cortó a mitad de la respuesta
                    raise ganador.error
            return await self._transmitir(ganador.modelo, en_vivo, trozos())
        finally:
            for intento in intentos:
                if not intento.tarea.done():
                    intento.tarea.cancel()

    async def _leer(self, intento: _Intento, kwargs: dict) -> None:
        """Pasa los trozos de un modelo a su cola. Un None al final; el error, si hubo, queda en el intento."""
        try:
            flujo = await self._cliente.chat.completions.create(model=intento.modelo, stream=True, **kwargs)
            try:
                async for trozo in flujo:
                    intento.cola.put_nowait(trozo)
                    intento.recibio = True
                    intento.hablo.set()
            finally:
                if hasattr(flujo, "close"):  # AsyncStream: suelta la conexión si esta tarea se cancela
                    await flujo.close()
        except Exception as e:
            intento.error = e
        finally:
            intento.cola.put_nowait(None)
            intento.hablo.set()

    async def _transmitir(self, modelo: str, en_vivo, flujo) -> ChatCompletion:
        """El texto sale por en_vivo mientras llega, y al final se arma la misma respuesta que sin stream
        (llamadas a herramientas incluidas, y los campos extra del proveedor: la firma de pensamiento de Gemini 3)."""
        mensaje: dict = {"role": "assistant"}
        llamadas: dict[int, dict] = {}
        ranura: dict[int, int] = {}  # index del proveedor -> llamada
        fin, tiempos = None, None
        async for trozo in flujo:
            tiempos = (trozo.model_extra or {}).get("timings") or tiempos  # llama-server los manda en el último trozo
            if not trozo.choices:
                continue
            fin = trozo.choices[0].finish_reason or fin
            delta = trozo.choices[0].delta.model_dump(exclude_none=True)
            delta.pop("role", None)
            for llamada in delta.pop("tool_calls", None) or []:
                i = llamada.pop("index", 0)
                # Gemini manda cada llamada entera con el MISMO index: un id nuevo es otra llamada. Antes se fundían en
                # una («{"a":1}{"b":2}», con el nombre de la última) y el viaje de vuelta daba 400 (visto 30-31/10).
                nuevo_id = llamada.get("id")
                if i not in ranura or nuevo_id and llamadas[ranura[i]].get("id") not in (None, nuevo_id):
                    ranura[i] = len(llamadas)
                _juntar(llamadas.setdefault(ranura[i], {}), llamada)
            if delta.get("content"):
                en_vivo(delta["content"])
            _juntar(mensaje, delta)
        for llamada in llamadas.values():
            llamada.setdefault("function", {}).setdefault("arguments", "")  # una herramienta sin argumentos
        if llamadas:
            mensaje["tool_calls"] = [{"id": f"llamada-{i}", "type": "function", **llamadas[i]} for i in sorted(llamadas)]
        mensaje.setdefault("content", None)
        datos = {"id": "en-vivo", "object": "chat.completion", "created": 0, "model": modelo,
                 "choices": [{"index": 0, "finish_reason": fin or ("tool_calls" if llamadas else "stop"), "message": mensaje}]}
        if tiempos:
            datos["timings"] = tiempos
        return ChatCompletion.model_validate(datos)

    def _recordar(self, texto: str, respuesta: str, pasos: list[dict]) -> str:
        """El historial guarda también las herramientas que se usaron: si solo guardara "Listo, cerré la
        pestaña", el modelo aprende de sí mismo a contestar eso sin llamar nada (visto con el 35B)."""
        turno = [{"role": "user", "content": texto}, *pasos, {"role": "assistant", "content": respuesta}]
        self._historial = [*self._historial, turno][-self._max_turnos:]
        return respuesta

    async def precalentar(self) -> None:
        """Carga el modelo antes del primer pedido (el de 35B tarda ~85 s la primera vez)."""
        if self._arranque is None:
            return
        await asyncio.to_thread(self._asegurar_servidor)
        await self._cliente.chat.completions.create(model=self._modelo, messages=[{"role": "user", "content": "hola"}],
                                                    max_tokens=1, extra_body=self._extra_body)

    def _asegurar_servidor(self) -> None:
        """Si el servidor local no responde, lo levanta con el comando de la config y espera hasta 3 min."""
        with self._candado:  # precalentar y el primer pedido pueden llegar juntos: un solo servidor
            if not self._servidor_listo:
                self._levantar()

    def _levantar(self) -> None:
        salud = self._base_url.rstrip("/").removesuffix("/v1") + "/health"
        if not _responde(salud):
            if self._antes_de_arrancar:
                self._antes_de_arrancar()
            if self._bus:
                self._bus.emitir("estado", valor="arrancando servidor local")
            self._proceso = subprocess.Popen(self._arranque, creationflags=subprocess.CREATE_NO_WINDOW,
                                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            _atar_a_axiom(self._proceso.pid)
            limite = time.time() + 180  # Qwen4 en Basalt tardó 106 s en cargar con Whisper ocupando la GPU
            while not _responde(salud):
                if time.time() > limite:
                    raise RuntimeError(f"el servidor local no respondió en {salud} tras 3 minutos")
                time.sleep(2)
        self._servidor_listo = True
        self._ultimo_uso = time.monotonic()
        if self._apagar_tras_s is not None and self._proceso is not None and (  # 0 = al instante (regla de la VRAM)
                self._vigilante is None or not self._vigilante.is_alive()):
            self._vigilante = threading.Thread(target=self._vigilar, daemon=True, name=f"vigilante-{self.nombre}")
            self._vigilante.start()

    def _vigilar(self) -> None:
        """Apaga llama-server tras `apagar_tras_s` sin pedidos. Termina solo cuando ya no hay servidor propio."""
        while self._apagar_si_ocioso():
            time.sleep(5)

    def _apagar_si_ocioso(self) -> bool:
        """Devuelve False cuando ya no hay servidor propio que vigilar."""
        with self._candado:  # revisar y apagar en un solo paso: un pedido nuevo espera y luego levanta el servidor
            if self._proceso is None:
                return False
            ocioso = self._en_vuelo == 0 and time.monotonic() - self._ultimo_uso >= self._apagar_tras_s
            if ocioso:
                self.detener_servidor()
            return True

    def detener_servidor(self) -> None:
        """Apaga llama-server para liberar la VRAM (p. ej. para que Gemma escuche). No toca el historial ni el cliente:
        el próximo pedido lo vuelve a levantar. Solo apaga el servidor que levantó AXIOM."""
        with self._candado:
            if self._proceso is None:
                return
            subprocess.run(["taskkill", "/PID", str(self._proceso.pid), "/T", "/F"], capture_output=True)
            self._proceso = None
            self._servidor_listo = False

    async def cerrar(self) -> None:
        await self._cliente.close()
        if self._proceso is not None:
            # Solo si lo levantó AXIOM. /T mata también el proceso hijo que tiene el modelo en VRAM.
            subprocess.run(["taskkill", "/PID", str(self._proceso.pid), "/T", "/F"], capture_output=True)
            self._proceso = None
            self._servidor_listo = self._arranque is None


def _juntar(destino: dict, delta: dict) -> None:
    """Un trozo del stream sobre lo acumulado: los textos se concatenan, los dicts se mezclan y lo demás se pisa."""
    for clave, valor in delta.items():
        if isinstance(valor, dict):
            _juntar(destino.setdefault(clave, {}), valor)
        elif isinstance(valor, str) and clave in ("content", "arguments", "reasoning_content") \
                and isinstance(destino.get(clave), str):
            destino[clave] += valor
        else:
            destino[clave] = valor


_TRABAJO = None


def _atar_a_axiom(pid: int) -> None:
    """Job de Windows: si AXIOM se cae, Windows cierra llama-server y su modelo con él.
    Sin esto quedó un llama-server huérfano tras una caída (visto 2026-10-15)."""
    global _TRABAJO
    try:
        import win32api
        import win32con
        import win32job

        if _TRABAJO is None:
            _TRABAJO = win32job.CreateJobObject(None, "")
            info = win32job.QueryInformationJobObject(_TRABAJO, win32job.JobObjectExtendedLimitInformation)
            info["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(_TRABAJO, win32job.JobObjectExtendedLimitInformation, info)
        proceso = win32api.OpenProcess(win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, pid)
        win32job.AssignProcessToJobObject(_TRABAJO, proceso)
    except Exception as e:  # sin job sigue andando: solo se pierde la limpieza ante una caída
        print(f"[local] no pude atar llama-server a AXIOM: {e}")


def _responde(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as r:
            return r.status == 200
    except OSError:
        return False
