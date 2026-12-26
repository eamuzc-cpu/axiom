"""Ventana de noticias: lo último de los portales que guardaste (Hipertextual, Gizmodo…), con el portal, hace cuánto
y el resumen. Un clic abre la nota en el navegador. La abren la bienvenida y la herramienta «noticias»."""
import threading
import time
import webbrowser
from datetime import datetime, timezone

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout

from axiom.hud import estilo
from axiom.hud.ventana import Ventana, desplazable, vaciar

ANCHO, ALTO = 420, 560
FRESCO_S = 10 * 60
COLORES = ("#67E8F9", "#FBBF24", "#34D399", "#F0956A", "#60A5FA", "#F472B6")  # un color por portal, siempre el mismo
QSS_NOTICIAS = f"""
QFrame#notFila {{ background: rgba(255,255,255,6); border-radius: 12px; }}
QFrame#notFila:hover {{ background: rgba(103,232,249,22); }}
QLabel#notPortal {{ font-size: 8pt; font-weight: 600; }}
QLabel#notTitulo {{ color: {estilo.TEXTO}; font-size: 10pt; font-weight: 600; }}
QLabel#notResumen {{ color: {estilo.TEXTO_2}; font-size: 8.5pt; }}
"""


def hace(fecha: datetime | None, ahora: datetime | None = None) -> str:
    if fecha is None:
        return ""
    segundos = ((ahora or datetime.now(timezone.utc)) - fecha).total_seconds()
    if segundos < 3600:
        return f"hace {max(1, int(segundos // 60))} min"
    if segundos < 86400:
        return f"hace {int(segundos // 3600)} h"
    return f"{fecha.astimezone():%d/%m}"


class _Fila(QFrame):
    def __init__(self, noticia, color: str):
        super().__init__(objectName="notFila")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Abrir la nota en el navegador")
        self._enlace = noticia.enlace
        capas = QVBoxLayout(self)
        capas.setContentsMargins(12, 9, 12, 10)
        capas.setSpacing(3)
        arriba = QLabel(f"{noticia.portal.upper()}  ·  {hace(noticia.fecha)}", objectName="notPortal")
        arriba.setStyleSheet(f"color: {color};")
        titulo = QLabel(noticia.titulo, objectName="notTitulo")
        titulo.setWordWrap(True)
        capas.addWidget(arriba)
        capas.addWidget(titulo)
        if noticia.resumen:
            resumen = QLabel(noticia.resumen, objectName="notResumen")
            resumen.setWordWrap(True)
            capas.addWidget(resumen)

    def mouseReleaseEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton and self._enlace.startswith(("http://", "https://")):
            webbrowser.open(self._enlace)


class VentanaNoticias(Ventana):
    _llego = pyqtSignal(object)  # (noticias, fallas) o la excepción

    def __init__(self, traer):
        """traer() -> (lista de Noticia, portales que fallaron): axiom.noticias.Noticias.titulares."""
        super().__init__(ANCHO, ALTO, QSS_NOTICIAS)
        self._traer, self._ultimo, self._pidiendo = traer, 0.0, False
        self._colores: dict[str, str] = {}
        self._llego.connect(self._recibir)
        self.cabecera("Noticias", self.boton_icono("", "Actualizar", lambda: self._cargar(True)))
        zona, self.filas = desplazable()
        self.filas.setSpacing(6)
        self.capas.addWidget(zona, 1)
        self.lbl_estado = QLabel(objectName="pie")
        self.lbl_estado.setWordWrap(True)
        self.capas.addWidget(self.lbl_estado)

    def mostrar(self) -> None:
        self._cargar()
        self.show()
        self.raise_()

    def _cargar(self, forzar: bool = False) -> None:
        if self._pidiendo or (not forzar and time.monotonic() - self._ultimo < FRESCO_S and self.filas.count()):
            return
        self._pidiendo = True
        self.lbl_estado.setText("Leyendo tus portales…")

        def traer() -> None:
            try:
                resultado = self._traer()
            except Exception as e:  # sin internet: se dice abajo
                resultado = e
            self._llego.emit(resultado)

        threading.Thread(target=traer, daemon=True, name="noticias").start()

    def _recibir(self, resultado) -> None:
        self._pidiendo = False
        if isinstance(resultado, Exception):
            self.lbl_estado.setText(f"No pude traer las noticias: {resultado}")
            return
        noticias, fallas = resultado
        vaciar(self.filas)
        for n in noticias:
            color = self._colores.setdefault(n.portal, COLORES[len(self._colores) % len(COLORES)])
            self.filas.addWidget(_Fila(n, color))
        self.filas.addStretch(1)
        self._ultimo = time.monotonic()
        portales = len({n.portal for n in noticias})
        texto = f"{len(noticias)} noticias de {portales} portal{'es' if portales != 1 else ''} · {datetime.now():%H:%M}"
        self.lbl_estado.setText(texto + (f" · no respondió: {', '.join(fallas)}" if fallas else ""))
