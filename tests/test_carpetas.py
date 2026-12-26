"""Las carpetas de AXIOM: la estructura, lo que se borra solo, mover lo de antes sin tocar lo tuyo y el respaldo de
lo enviado a Telegram."""
import importlib.util
import os
import time
from pathlib import Path

from axiom import carpetas
from axiom.rapido import Llamada, orden_rapida

RAIZ = Path(__file__).resolve().parents[1]


def test_estructura_y_leeme(carpetas_de_prueba):
    carpetas.preparar()
    hay = sorted(str(p.relative_to(carpetas_de_prueba)).replace("\\", "/") for p in carpetas_de_prueba.rglob("*"))
    assert hay == ["Capturas", "Celular", "Cámara", "Encargos", "LÉEME.txt", "Respaldos", "Reuniones", "Telegram",
                   "Telegram/Enviados", "Telegram/Recibidos", "Trading"]
    assert "se borra sola a los 7 días" in (carpetas_de_prueba / "LÉEME.txt").read_text(encoding="utf-8")


def test_solo_se_borra_lo_vencido_de_enviados_y_camara(carpetas_de_prueba):
    hace_8_dias = time.time() - 8 * 86400
    archivos = {nombre: carpetas.carpeta(nombre) / f"{nombre}.bin" for nombre in carpetas.SUBCARPETAS}
    for ruta in archivos.values():
        ruta.write_bytes(b"x")
        os.utime(ruta, (hace_8_dias, hace_8_dias))
    nuevo = carpetas.carpeta("telegram_enviados") / "hoy.txt"
    nuevo.write_text("recién mandado", encoding="utf-8")
    assert carpetas.limpiar() == 2
    quedan = {n for n, r in archivos.items() if r.exists()}
    assert quedan == {"capturas", "telegram_recibidos", "reuniones", "respaldos", "claude", "trading", "telefono"} \
        and nuevo.exists()
    assert carpetas.limpiar(time.time() + 23 * 86400) == 2  # los gráficos de trading duran 30 días (+ el «hoy.txt»)


def test_migrar_mueve_solo_lo_de_axiom(tmp_path, monkeypatch):
    viejas_capturas, viejos_respaldos = tmp_path / "Pictures" / "Capturas", tmp_path / "Documents" / "respaldos"
    for carpeta, nombres in ((viejas_capturas, ("captura-1.png", "captura-2.png", "vacaciones.jpg")),
                             (viejos_respaldos, ("axiom2-20261015.bundle", ".env", "otra cosa.docx"))):
        carpeta.mkdir(parents=True)
        for nombre in nombres:
            (carpeta / nombre).write_text(nombre, encoding="utf-8")
    (carpetas.carpeta("capturas") / "captura-1.png").write_text("ya estaba", encoding="utf-8")
    monkeypatch.setattr(carpetas, "_antes", lambda: [(viejas_capturas, "captura-*.png", "capturas"),
                                                     (viejos_respaldos, "axiom2-*.bundle", "respaldos"),
                                                     (viejos_respaldos, ".env", "respaldos")])
    movido = carpetas.migrar()
    assert len(movido) == 3
    assert sorted(p.name for p in carpetas.carpeta("capturas").iterdir()) == ["captura-1 (2).png", "captura-1.png",
                                                                               "captura-2.png"]  # nada se pisa
    assert (viejas_capturas / "vacaciones.jpg").exists() and (viejos_respaldos / "otra cosa.docx").exists()  # lo tuyo
    assert sorted(p.name for p in carpetas.carpeta("respaldos").iterdir()) == [".env", "axiom2-20261015.bundle"]
    assert carpetas.migrar() == []  # la segunda vez no hay nada que mover


def test_lo_enviado_a_telegram_queda_respaldado(tmp_path):
    spec = importlib.util.spec_from_file_location("prueba_telegram_salida", RAIZ / "plugins" / "telegram_salida.py")
    salida = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(salida)
    pdf = tmp_path / "informe.pdf"
    pdf.write_bytes(b"%PDF")
    copia = salida.respaldar_enviado("", pdf)
    texto = salida.respaldar_enviado("el enlace https://x.cl", None)
    assert copia.parent == texto.parent == carpetas.carpeta("telegram_enviados")
    assert copia.name.endswith(" informe.pdf") and copia.read_bytes() == b"%PDF" and pdf.exists()
    assert texto.name.endswith(" mensaje.txt") and texto.read_text(encoding="utf-8") == "el enlace https://x.cl"


def test_abrir_las_carpetas_de_axiom_por_voz(carpetas_de_prueba):
    assert orden_rapida("abre la carpeta de axiom") == Llamada("abrir", {"objetivo": str(carpetas_de_prueba)},
                                                               "Abriendo la carpeta de AXIOM.")
    assert orden_rapida("abre mis capturas").args["objetivo"] == str(carpetas_de_prueba / "Capturas")
    assert orden_rapida("ábreme lo que me llegó por telegram").args["objetivo"] == str(carpetas_de_prueba / "Telegram" / "Recibidos")
    assert orden_rapida("abre telegram") is not None and orden_rapida("abre telegram").nombre == "abrir"  # la app
