"""Cliente de consola: imprime los eventos del bus. El HUD (orbe de v1) será
otro oyente igual a este, sin tocar el núcleo."""
import json

_COLOR = {"respuesta": "96", "error": "91", "confirmar": "93", "herramienta": "90", "uso": "90", "palmadas": "95"}


def consola(evento: dict) -> None:
    tipo = evento["tipo"]
    if tipo == "estado":
        texto = f"· {evento['valor']}"
    elif tipo == "palmadas":
        texto = "🗣 «AXIOM»: te escucho..." if evento.get("por") == "palabra" else "👏👏 te escucho..."
    elif tipo == "transcripcion":
        texto = f"🎤 {evento['texto'] or '(no entendí nada)'}"
    elif tipo == "respuesta":
        texto = f"AXIOM [{evento['cerebro']}]: {evento['texto']}"
    elif tipo == "herramienta":
        texto = f"  ⚙ {evento['nombre']} [{evento['nivel']}] → {evento['resultado']}"
    elif tipo == "uso":
        texto = f"  ⚙ {evento['nombre']} {json.dumps(evento['args'], ensure_ascii=False)[:120]}"
    elif tipo == "confirmar":
        texto = f"⚠ Confirmar: {evento['texto']}\n  Responde 'sí' o 'no' (teclado o voz):"
    elif tipo == "cerebro":
        texto = f"🧠 Cerebro activo: {evento['nombre']}"
    elif tipo == "error":
        texto = f"✖ {evento['texto']}"
    elif tipo == "costo":
        texto = f"  $ {evento['usd']:.4f} USD"
    else:
        return
    color = _COLOR.get(tipo)
    print(f"\033[{color}m{texto}\033[0m" if color else texto, flush=True)
