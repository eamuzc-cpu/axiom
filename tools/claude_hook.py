"""Gancho de Claude Code -> AXIOM. Claude Code lo corre en cada evento registrado (SessionStart, UserPromptSubmit,
Notification, Stop, SessionEnd) con el evento en JSON por stdin; esto lo anota en data/claude_code/eventos.jsonl, que
AXIOM lee (axiom/claude_code.py). Lo instala `python -m axiom.claude_code instalar` en ~/.claude/settings.json.

Reglas: rápido (Claude espera a que termine), nunca imprime nada (en UserPromptSubmit lo impreso iría al contexto de
Claude) y nunca falla hacia Claude: cualquier error se traga y sale con 0."""
import json
import sys
import time
from pathlib import Path

EVENTOS = Path(__file__).resolve().parents[1] / "data" / "claude_code" / "eventos.jsonl"
MAX_BYTES = 1_000_000  # al pasarlo, el archivo se rota (AXIOM vuelve a leer desde el principio)
CAMPOS = ("hook_event_name", "session_id", "transcript_path", "cwd", "permission_mode", "source", "reason",
          "notification_type", "message", "last_assistant_message")


def pid_claude() -> int | None:
    """El proceso de Claude Code que corrió el gancho (para escribir en su consola). None si es otro (app de escritorio)."""
    try:
        import psutil

        for p in psutil.Process().parents():
            nombre = p.name().lower()
            if nombre in ("claude.exe", "claude") or (nombre == "node.exe" and "claude-code" in " ".join(p.cmdline())):
                return None if "windowsapps" in (p.exe() or "").lower() else p.pid
    except Exception:
        pass
    return None


def main() -> None:
    datos = json.loads(sys.stdin.buffer.read().decode("utf-8", "replace") or "{}")
    evento = {k: datos[k] for k in CAMPOS if datos.get(k) not in (None, "")}
    if datos.get("prompt"):
        evento["prompt"] = str(datos["prompt"])[:2000]
    if evento.get("last_assistant_message"):
        evento["last_assistant_message"] = str(evento["last_assistant_message"])[:6000]
    evento.update(hora=time.time(), pid=pid_claude())
    EVENTOS.parent.mkdir(parents=True, exist_ok=True)
    if EVENTOS.exists() and EVENTOS.stat().st_size > MAX_BYTES:
        EVENTOS.replace(EVENTOS.with_suffix(".1.jsonl"))
    with open(EVENTOS, "a", encoding="utf-8") as f:
        f.write(json.dumps(evento, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
