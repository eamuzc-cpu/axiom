"""Esc cierra todos los widgets de la bienvenida, y el Esc global se suelta cuando ya no queda ninguno."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace  # noqa: E402

from PyQt6.QtCore import Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from axiom.hud.hud import Hud  # noqa: E402
from axiom.hud.ventana import Ventana  # noqa: E402

_qt = QApplication.instance() or QApplication([])


def test_esc_en_una_ventana_avisa_para_cerrar_todas():
    una, otra = Ventana(200, 120), Ventana(200, 120)
    avisos = []
    una.escape.connect(lambda: (avisos.append(1), otra.hide()))
    una.show(), otra.show()
    QTest.keyClick(una, Qt.Key.Key_Escape)
    assert avisos == [1]
    assert not una.isVisible() and not otra.isVisible()


def test_el_esc_global_se_suelta_solo_sin_widgets_a_la_vista():
    soltado = []
    visible = SimpleNamespace(isVisible=lambda: True)
    oculta = SimpleNamespace(isVisible=lambda: False)
    hud = SimpleNamespace(ventanas={"clima": visible, "correo": oculta},
                          _soltar_esc=SimpleNamespace(stop=lambda: None),
                          atajo_esc=SimpleNamespace(detener=lambda: soltado.append(1)))
    Hud._esc_si_quedan(hud)
    assert soltado == []  # queda uno abierto: Esc sigue cerrándolos
    hud.ventanas["clima"] = oculta
    Hud._esc_si_quedan(hud)
    assert soltado == [1]
