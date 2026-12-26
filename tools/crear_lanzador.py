"""Crea el lanzador de AXIOM: ícono del orbe (assets/axiom.ico) y acceso en el
menú Inicio; abre la carpeta para anclarlo a la barra de tareas con un clic
derecho. Se puede correr de nuevo sin problema.

    .venv\\Scripts\\python tools\\crear_lanzador.py

Si AXIOM ya está abierto, el lanzador muestra el orbe (aunque esté oculto)."""
import io
import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
ICONO = RAIZ / "assets" / "axiom.ico"
ACCESO = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "AXIOM.lnk"
ANCLADOS = Path(os.environ["APPDATA"]) / "Microsoft" / "Internet Explorer" / "Quick Launch" / "User Pinned" / "TaskBar"


def crear_icono() -> None:
    from PIL import Image
    from PyQt6.QtCore import QBuffer, QPointF
    from PyQt6.QtGui import QColor, QGuiApplication, QImage, QPainter

    from axiom.hud.orbe import pintar_orbe

    _app = QGuiApplication.instance() or QGuiApplication([])  # noqa: F841 (QPainter la necesita viva)
    imagen = QImage(256, 256, QImage.Format.Format_ARGB32)
    imagen.fill(0)
    p = QPainter(imagen)
    pintar_orbe(p, QPointF(128, 128), 72, QColor("#67E8F9"), brillo=0.8)  # halo = 1,75 x radio: cabe justo
    p.end()
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    imagen.save(buffer, "PNG")
    ICONO.parent.mkdir(exist_ok=True)
    Image.open(io.BytesIO(bytes(buffer.data()))).save(ICONO, sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])


def _powershell(script: str) -> None:
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True, capture_output=True)


def crear_acceso() -> None:
    destino = RAIZ / ".venv" / "Scripts" / "pythonw.exe"  # pythonw: sin ventana de consola
    _powershell(f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{ACCESO}'); $s.TargetPath = '{destino}'; "
                f"$s.Arguments = '-m axiom'; $s.WorkingDirectory = '{RAIZ}'; $s.IconLocation = '{ICONO},0'; "
                f"$s.Description = 'AXIOM: asistente de escritorio por voz'; $s.Save()")


if __name__ == "__main__":
    crear_icono()
    print(f"Ícono: {ICONO}")
    crear_acceso()
    print(f"Menú Inicio: {ACCESO}")
    if any(ANCLADOS.glob("AXIOM*.lnk")):
        print("Ya está anclado a la barra de tareas.")
    else:
        # Windows 10 (1809+) no deja que un programa se ancle solo (probado: el truco del verbo ya no anda).
        subprocess.Popen(["explorer", f"/select,{ACCESO}"])
        print("Para anclarlo: en la carpeta que se abrió, clic derecho en AXIOM > Anclar a la barra de tareas.")
