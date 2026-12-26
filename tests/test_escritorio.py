"""Widgets de escritorio (axiom/hud/escritorio.py): reloj y velocidad de internet."""
from datetime import datetime

from PyQt6.QtWidgets import QApplication

from axiom.hud.escritorio import RedEscritorio, RelojEscritorio, dia_y_fecha, es_conexion_real, velocidad
from axiom.hud.estado import EstadoHud

QT = QApplication.instance() or QApplication([])  # Qt necesita la app viva mientras se dibuja


def test_velocidad_a_la_chilena():
    assert velocidad(6_025_000) == ("48,2", "Mb/s")
    assert velocidad(106_250) == ("850", "kb/s")
    assert velocidad(20_000_000) == ("160", "Mb/s")
    assert velocidad(3.1 * 1024 * 1024, bits=False) == ("3,1", "MB/s")


def test_solo_cuenta_la_conexion_real_y_el_dia_en_castellano():
    assert es_conexion_real("Wi-Fi 3") and es_conexion_real("Ethernet")
    assert not any(map(es_conexion_real, ["vEthernet (WSL)", "Tailscale", "Loopback Pseudo-Interface 1"]))
    assert dia_y_fecha(datetime(2026, 10, 27)) == ("martes", "27 oct")


def test_se_dibujan_transparentes_recuerdan_su_tamano_y_miden_la_red(tmp_path):
    estado = EstadoHud(tmp_path / "hud.json")
    reloj = RelojEscritorio(estado, (10, 10), reloj=lambda: datetime(2026, 10, 27, 21, 47, 30))
    imagen = reloj.grab().toImage()
    alfas = {imagen.pixelColor(x, y).alpha() for x in range(0, imagen.width(), 7) for y in range(0, imagen.height(), 7)}
    assert 0 in alfas and max(alfas) > 200  # fondo transparente, la hora bien visible
    reloj.escalar(1.5)
    assert estado.leer()["escritorio"]["reloj"]["escala"] == 1.5 and reloj.width() == 600
    otra_vez = RelojEscritorio(estado, (10, 10))
    assert otra_vez.escala == 1.5  # al reiniciar AXIOM vuelve con el tamaño que le diste

    lecturas = iter([(1000, 500, "Wi-Fi 3"), (1000 + 6_025_000, 500 + 125_000, "Wi-Fi 3")])
    red = RedEscritorio(estado, (10, 220), leer=lambda: next(lecturas))
    red._timer.stop()
    red.muestrear(ahora=red._anterior[2] + 1.0)
    assert red.bajada[-1] == 6_025_000 and red.subida[-1] == 125_000 and red.conexion == "Wi-Fi 3"
    assert red.grab().toImage().width() == RedEscritorio.BASE[0]
    red._cambiar_unidad()
    assert estado.leer()["escritorio"]["red"]["bits"] is False


def test_vuelve_solo_al_lugar_donde_lo_dejaste(tmp_path):
    estado = EstadoHud(tmp_path / "hud.json")
    estado.guardar(escritorio={"reloj": {"x": 300, "y": 200}})
    reloj = RelojEscritorio(estado, (10, 10))
    reloj._guardia.stop()
    reloj.move(900, 600)  # Windows lo corrió (cambio de resolución, inicio de sesión)
    reloj.volver_a_su_lugar()
    assert (reloj.x(), reloj.y()) == (300, 200)
    reloj.move(500, 100)
    reloj.guardar()  # lo arrastraste: ese es su lugar nuevo
    reloj.volver_a_su_lugar()
    assert (reloj.x(), reloj.y()) == (500, 100) and estado.leer()["escritorio"]["reloj"]["x"] == 500
