import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QPoint, Qt  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402
from PyQt6.QtWidgets import QApplication  # noqa: E402

from axiom.hud.panel import SOMBRA, Panel  # noqa: E402

_qt = QApplication.instance() or QApplication([])


def _panel():
    p = Panel("claude", {"local": True, "gemini": True, "claude": True})
    p.set_permisos("consulta")
    p.setGeometry(400, 300, p.width(), p.height())
    p.show()
    return p


def test_botones_rapidos_se_arman_emiten_y_avisan():
    p = Panel("claude", {"local": True, "gemini": True, "claude": True}, ["captura", "no_existe", "silenciar", "captura"])
    assert list(p.botones_accion) == ["captura", "silenciar"]  # desconocidos y repetidos se ignoran
    pedidos = []
    p.accion.connect(pedidos.append)
    p.botones_accion["silenciar"].click()
    assert pedidos == ["silenciar"]
    p.accion_ocupada("silenciar", True)
    assert not p.botones_accion["silenciar"].isEnabled()  # mientras corre no se puede apretar de nuevo
    p.accion_ocupada("silenciar", False)
    assert p.botones_accion["silenciar"].isEnabled()
    p.mostrar_aviso("Sonido silenciado.")
    assert p.lbl_aviso.texto_completo == "Sonido silenciado." and "Sonido" in p.lbl_aviso.toolTip()
    p.set_acciones(["bloquear", "modos", "respaldar"])  # Configuración > Guardar los cambia en vivo
    assert list(p.botones_accion) == ["bloquear", "modos", "respaldar"]
    p.set_acciones([])
    assert not p.botones_accion and not p.lbl_aviso.isVisible()
    p.set_acciones(["captura", "silenciar", "musica", "modos", "bloquear"])
    p.set_tamano(420, 608)
    p.mostrar_aviso("Error: " + "muy largo " * 80, error=True)
    p.show()
    _qt.processEvents()
    assert (p.width(), p.height()) == (420, 608)  # un aviso largo no agranda el chat
    assert p.lbl_aviso.text().endswith("…") and p.lbl_aviso.fontMetrics().horizontalAdvance(p.lbl_aviso.text()) <= p.lbl_aviso.width()
    p.set_tamano(700, 608)  # si lo agrandas, el aviso muestra más
    _qt.processEvents()
    assert len(p.lbl_aviso.text()) > 40
    p.hide()


def test_arrastrar_la_esquina_cambia_el_tamano_y_avisa():
    p = _panel()
    antes = p.geometry()
    avisos = []
    p.redimensionado.connect(lambda w, h: avisos.append((w, h)))
    esquina = QPoint(SOMBRA + 3, SOMBRA + 3)  # arriba a la izquierda
    assert p.bordes(esquina.toPointF()) == "LT"
    QTest.mousePress(p, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, esquina)
    QTest.mouseMove(p, esquina + QPoint(-60, -80))
    QTest.mouseRelease(p, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, esquina + QPoint(-60, -80))
    despues = p.geometry()
    assert (despues.width(), despues.height()) == (antes.width() + 60, antes.height() + 80)
    assert despues.right() == antes.right() and despues.bottom() == antes.bottom()  # crece hacia la esquina agarrada
    assert avisos == [(despues.width(), despues.height())]
    p.hide()


def test_no_achica_bajo_el_minimo_y_un_texto_largo_no_lo_agranda():
    p = _panel()
    p.set_tamano(10, 10)
    assert p.width() == p.minimumWidth() and p.height() == p.minimumHeight()
    p.set_tamano(420, 608)
    p.mostrar_estado("No se pudo abrir el micrófono (reintento cada 5 s; mientras, usa el teclado): " * 3)
    p.agregar_axiom("x" * 600, "claude")
    _qt.processEvents()
    assert (p.width(), p.height()) == (420, 608)
    assert p.bordes(QPoint(p.width() // 2, p.height() // 2).toPointF()) == ""  # adentro no agarra
    p.hide()
