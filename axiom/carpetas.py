"""Las carpetas de AXIOM: todo lo que guarda para ti, ordenado en una sola (por defecto Documentos\\AXIOM).

    AXIOM\\
      Capturas\\               capturas de pantalla (botón del chat, «toma una captura»)
      Telegram\\Recibidos\\     lo que le mandas al bot desde el celular
      Telegram\\Enviados\\      copia de lo que AXIOM te mandó al celular · se borra sola a los 7 días
      Cámara\\                 fotos que miró AXIOM con la cámara · se borran solas a los 7 días
      Reuniones\\              el audio de cada reunión grabada (la minuta queda en la bóveda de Obsidian)
      Respaldos\\              respaldos de AXIOM (código, claves y ajustes)
      Encargos\\               donde AXIOM abre sesiones nuevas de Claude Code («abre Claude Code», /nueva)

Lo interno del programa (configuración, memoria, caché de voz, registros) sigue en axiom2\\data y axiom2\\logs.
Al arrancar, lo que AXIOM guardaba antes en otros lados (Imágenes\\Capturas, data\\camara…) se mueve aquí."""
import shutil
import time
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parents[1]
RAIZ_POR_DEFECTO = "~/Documents/AXIOM"
SUBCARPETAS = {"capturas": "Capturas", "telegram_recibidos": "Telegram/Recibidos", "telegram_enviados": "Telegram/Enviados",
               "camara": "Cámara", "reuniones": "Reuniones", "respaldos": "Respaldos", "claude": "Encargos",
               "trading": "Trading", "telefono": "Celular"}
DIAS = {"telegram_enviados": 7, "camara": 7, "trading": 30}  # se borran solos pasados estos días
LEEME = """Carpeta de AXIOM: lo que AXIOM guarda para ti.

Capturas             capturas de pantalla («toma una captura» o el botón de la cámara del chat)
Telegram\\Recibidos   lo que le mandas al bot desde el celular
Telegram\\Enviados    copia de lo que AXIOM te mandó al celular · se borra sola a los {telegram_enviados} días
Cámara               fotos que miró AXIOM con la cámara web · se borran solas a los {camara} días
Reuniones            el audio de cada reunión grabada (la minuta queda en tu bóveda de Obsidian)
Respaldos            respaldos de AXIOM (código, claves y ajustes): no los compartas, tienen tus claves
Encargos             donde AXIOM abre sesiones nuevas de Claude Code («abre Claude Code», /nueva en Telegram)
Trading              gráficos del mercado de tu app de trading · se borran solos a los {trading} días
Celular              lo que AXIOM trae de tu celular (fotos, capturas de su pantalla, archivos que te manda)

Se cambia de lugar en Configuración > Herramientas > Carpetas.
"""
_raiz = Path(RAIZ_POR_DEFECTO).expanduser()


def configurar(raiz: str | None = None, dias: dict | None = None) -> None:
    """Desde la config (carpetas.raiz, carpetas.telegram_enviados_dias, carpetas.camara_dias)."""
    global _raiz
    _raiz = Path(raiz or RAIZ_POR_DEFECTO).expanduser()
    for nombre, valor in (dias or {}).items():
        if nombre in DIAS and valor is not None:
            DIAS[nombre] = int(valor)


def raiz() -> Path:
    return _raiz


def carpeta(nombre: str) -> Path:
    ruta = _raiz / SUBCARPETAS[nombre]
    ruta.mkdir(parents=True, exist_ok=True)
    return ruta


def ruta_libre(ruta: Path) -> Path:
    """informe.pdf, informe (2).pdf, informe (3).pdf…: nunca pisa lo que ya estaba."""
    if not ruta.exists():
        return ruta
    n = 2
    while (otra := ruta.with_name(f"{ruta.stem} ({n}){ruta.suffix}")).exists():
        n += 1
    return otra


def preparar() -> None:
    """Crea las carpetas y el LÉEME.txt que explica cada una."""
    for nombre in SUBCARPETAS:
        carpeta(nombre)
    leeme = _raiz / "LÉEME.txt"
    texto = LEEME.format(**DIAS)
    if not leeme.exists() or leeme.read_text(encoding="utf-8") != texto:
        leeme.write_text(texto, encoding="utf-8")


def limpiar(ahora: float | None = None) -> int:
    """Borra lo que pasó su plazo (Telegram\\Enviados y Cámara). Devuelve cuántos archivos borró."""
    ahora = ahora or time.time()
    borrados = 0
    for nombre, dias in DIAS.items():
        base = _raiz / SUBCARPETAS[nombre]
        if not base.exists() or dias <= 0:
            continue
        for archivo in [p for p in base.rglob("*") if p.is_file()]:
            if ahora - archivo.stat().st_mtime > dias * 86400:
                archivo.unlink(missing_ok=True)
                borrados += 1
    return borrados


def _antes() -> list[tuple[Path, str, str]]:
    """Donde guardaba AXIOM antes: (carpeta, qué archivos son suyos, a qué carpeta nueva van)."""
    casa = Path.home()
    return [(casa / "Pictures" / "Capturas", "captura-*.png", "capturas"),
            (PROGRAMA / "data" / "camara", "camara-*.jpg", "camara"),
            (PROGRAMA / "data" / "reuniones", "*", "reuniones"),
            (casa / "Downloads" / "Telegram AXIOM", "*", "telegram_recibidos"),
            (casa / "Documents" / "respaldos", "axiom2-*.bundle", "respaldos"),
            (casa / "Documents" / "respaldos", ".env", "respaldos"),
            (casa / "Documents" / "respaldos", "ajustes.yaml", "respaldos")]


def migrar() -> list[str]:
    """Mueve aquí lo que AXIOM guardaba en otros lados (solo sus archivos; lo tuyo no se toca). Devuelve qué movió."""
    movido = []
    for origen, patron, destino in _antes():
        if not origen.is_dir() or origen.resolve() == carpeta(destino).resolve():
            continue
        cuantos = 0
        for ruta in sorted(origen.glob(patron)):
            if ruta.name.startswith(".nota-de-voz-"):  # una nota de voz a medio transcribir
                continue
            final = carpeta(destino) / ruta.name
            if destino == "respaldos" and ruta.name in (".env", "ajustes.yaml"):  # la copia más nueva manda
                if final.exists() and final.stat().st_mtime >= ruta.stat().st_mtime:
                    ruta.unlink()
                    continue
                final.unlink(missing_ok=True)
            shutil.move(str(ruta), str(ruta_libre(final)))
            cuantos += 1
        if cuantos:
            movido.append(f"{cuantos} de {origen} -> {carpeta(destino)}")
        try:
            origen.rmdir()  # solo si quedó vacía
        except OSError:
            pass
    return movido
