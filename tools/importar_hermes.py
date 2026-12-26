"""Copia a skills/hermes las habilidades activas de Hermes Agent que sirven en Windows, desde un clon del repositorio
(github.com/NousResearch/hermes-agent, licencia MIT; ver axiom/hermes_hub.py para las opcionales):

  git clone --depth 1 https://github.com/NousResearch/hermes-agent <carpeta>
  .venv\\Scripts\\python.exe tools\\importar_hermes.py <carpeta>"""
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from axiom.hermes_hub import EXCLUIDAS, importar_local  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    origen = Path(sys.argv[1]).resolve()
    commit = subprocess.run(["git", "-C", str(origen), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    destino = RAIZ / "skills" / "hermes"
    destino.mkdir(parents=True, exist_ok=True)
    copiadas = importar_local(origen, destino)
    (destino / "README.md").write_text(
        "# Habilidades de Hermes Agent\n\n"
        f"Copiadas de https://github.com/NousResearch/hermes-agent (commit `{commit}`), licencia MIT (ver LICENSE).\n"
        "Son las que Hermes trae activas y sirven en Windows. Fuera quedaron las de macOS/Linux y las de su propio\n"
        f"interior o que AXIOM ya hace a su manera: {', '.join(sorted(EXCLUIDAS))}.\n"
        "Las opcionales se instalan pidiéndolas (instalar_habilidad_hermes). Para actualizar: tools/importar_hermes.py.\n\n"
        + "\n".join(f"- {c}" for c in copiadas) + "\n", encoding="utf-8")
    print(f"{len(copiadas)} habilidades de Hermes en {destino}")
