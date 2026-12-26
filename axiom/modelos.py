"""Qué modelos tienes y para qué sirve cada uno (Configuración > Cerebros), y cuánto usaste cada uno.

La lista de Gemini sale en vivo de tu clave (GET /v1beta/models) y queda guardada en
data/modelos_gemini.json para abrir la ventana al instante. El uso sale de logs/axiom.jsonl."""
import json
import re
import time
import urllib.request
from pathlib import Path

URL_MODELOS = "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"

# Familias de la API de Google que no sirven como cerebro de AXIOM (no conversan con herramientas), con su uso.
OTROS_USOS = (
    ("image", "Imágenes (Nano Banana): crear y editar fotos"),
    ("nano-banana", "Imágenes (Nano Banana): crear y editar fotos"),
    ("veo", "Video (Veo): generar clips de video"),
    ("lyria", "Música (Lyria): generar canciones"),
    ("tts", "Voz: convertir texto en voz hablada"),
    ("live", "Conversación de voz en tiempo real"),
    ("native-audio", "Conversación de voz en tiempo real"),
    ("transcribe", "Transcribir audio a texto"),
    ("embedding", "Buscar por significado (memoria, RAG)"),
    ("deep-research", "Investigaciones largas con fuentes"),
    ("antigravity", "Agente de programación (Antigravity)"),
    ("computer-use", "Manejar el computador por capturas"),
    ("robotics", "Robótica"),
    ("omni", "Multimodal (Omni)"),
    ("gemma", "Gemma: modelos abiertos"),
    ("aqa", "Respuestas con fuentes citadas"),
)
CLAUDE = {  # alias de Claude Code: siempre la última versión de cada familia
    "haiku": ("el más rápido", "Pedidos simples y rápidos. Gasta lo mínimo de tu límite de suscripción."),
    "sonnet": ("equilibrio (recomendado)", "El día a día: buen razonamiento y buena velocidad."),
    "opus": ("el más capaz", "Tareas difíciles o largas. Más lento y gasta más de tu límite de suscripción."),
}


def orden(modelo: str):
    """Estables antes que de prueba; flash-lite, flash, pro; dentro de cada uno, el más nuevo primero."""
    familia = 0 if "flash-lite" in modelo else 1 if "flash" in modelo else 2
    return "preview" in modelo, familia, modelo.endswith("-latest"), [-int(n) for n in re.findall(r"\d+", modelo)]


def para_que(modelo: str) -> tuple[str, str]:
    """(etiqueta corta, explicación) de un modelo de Gemini que sirve como cerebro."""
    if "flash-lite" in modelo:
        corto, largo = "rápido, para voz", "Rápido y liviano (1-2 s): ideal para voz y pedidos simples. La cuota gratis más alta."
    elif "flash" in modelo:
        corto, largo = "equilibrio", "Equilibrio entre rapidez e inteligencia."
    elif "pro" in modelo:
        corto, largo = "el más inteligente", "El más inteligente: razonamiento y tareas largas. Más lento y con poca cuota gratis."
    else:
        corto, largo = "general", "Modelo general."
    if "customtools" in modelo:
        largo += " Afinado para usar herramientas."
    if modelo.endswith("-latest"):
        corto, largo = corto + ", siempre el último", largo + " Apunta siempre a la versión más nueva."
    if "preview" in modelo:
        corto, largo = corto + ", prueba", largo + " Versión de prueba: puede cambiar y su cuota gratis es baja (flash-preview: 5 pedidos por minuto)."
    return corto, largo


def _retirado(m: dict) -> bool:
    """Los LLM 2.5: la API los lista pero responde 404 "no longer available to new users" (visto)."""
    return m["id"].startswith("gemini-2.5") and "createCachedContent" in m["metodos"]


def sirve_de_cerebro(m: dict) -> bool:
    """Conversa con herramientas: los LLM de texto de Gemini (son los que admiten caché de contexto)."""
    i = m["id"]
    return (i.startswith("gemini-") and "createCachedContent" in m["metodos"] and not _retirado(m)
            and not any(clave in i for clave, _uso in OTROS_USOS))


def otros_por_uso(lista: list[dict]) -> dict[str, list[str]]:
    grupos: dict[str, list[str]] = {}
    for m in lista:
        if sirve_de_cerebro(m) or _retirado(m):
            continue
        uso = next((u for clave, u in OTROS_USOS if clave in m["id"]), "Otros")
        grupos.setdefault(uso, []).append(m["id"])
    return grupos


def modelos_google(clave: str, guardar_en: Path) -> list[dict]:
    pedido = urllib.request.Request(URL_MODELOS, headers={"x-goog-api-key": clave})  # en cabecera: la clave no queda en URLs ni errores
    with urllib.request.urlopen(pedido, timeout=15) as r:
        datos = json.load(r).get("models", [])
    lista = [{"id": m["name"].removeprefix("models/"), "nombre": m.get("displayName", ""),
              "metodos": m.get("supportedGenerationMethods", [])} for m in datos]
    guardar_en.parent.mkdir(parents=True, exist_ok=True)
    guardar_en.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
    return lista


def guardados(ruta: Path) -> list[dict]:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def uso_por_modelo(registro: Path, cerebro: str | None, dias: int = 30) -> tuple[dict[str, int], float]:
    """Pedidos respondidos por cada modelo de ese cerebro en los últimos días, y el costo sumado (USD).
    cerebro=None: pedidos por cerebro (local / gemini / claude)."""
    desde = time.time() - dias * 86400
    conteo: dict[str, int] = {}
    costo = 0.0
    try:
        lineas = registro.open(encoding="utf-8")
    except OSError:
        return conteo, costo
    with lineas:
        for linea in lineas:
            try:
                e = json.loads(linea)
            except ValueError:
                continue
            if e.get("hora", 0) < desde or (cerebro and e.get("cerebro") != cerebro):
                continue
            if e.get("tipo") == "respuesta" and e.get("cerebro") in ("local", "gemini", "claude"):
                # sin "modelo": respuestas de antes de registrarlo
                clave = e["cerebro"] if cerebro is None else (e.get("modelo") or "sin dato de modelo")
                conteo[clave] = conteo.get(clave, 0) + 1
            elif e.get("tipo") == "costo":
                costo += float(e.get("usd") or 0)
    return conteo, costo
