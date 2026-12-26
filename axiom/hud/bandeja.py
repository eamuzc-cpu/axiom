"""Ícono de la bandeja del sistema y su menú: abrir, cerebro, permisos, pausa, tarjetas, configuración y salir."""
import os
import threading

from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import QMenu, QSystemTrayIcon

from axiom import carpetas
from axiom.centinela import MODOS
from axiom.hud import estilo
from axiom.hud.orbe import pintar_orbe


def icono_cerebro(cerebro: str) -> QIcon:
    """El orbe en miniatura, del color del cerebro activo."""
    lienzo = QPixmap(64, 64)
    lienzo.fill(QColor(0, 0, 0, 0))
    p = QPainter(lienzo)
    pintar_orbe(p, QPointF(32, 32), 22, estilo.color_cerebro(cerebro), brillo=0.6)
    p.end()
    return QIcon(lienzo)


class Bandeja:
    """Guarda sus propias acciones para que el HUD pueda marcarlas cuando cambia algo."""

    def __init__(self, hud):
        self.hud = hud
        app = hud.app
        self.menu = QMenu()
        self.menu.addAction("Abrir / cerrar AXIOM", hud.alternar)
        ventanas = self.menu.addMenu("Ventanas")
        for nombre, titulo in (("calendario", "Calendario"), ("correo", "Correo"), ("clima", "Clima"), ("pc", "Estado del PC"),
                               ("discos", "Discos"), ("procesos", "Procesos"), ("modelo", "Modelo local"),
                               ("pomodoro", "Pomodoro"), ("camara", "Cámara")):
            ventanas.addAction(titulo, lambda _marcado=False, n=nombre: hud.mostrar_ventana(n))  # Qt pasa «checked» primero
        widgets = self.menu.addMenu("Widgets de escritorio")  # reloj y red pegados al fondo (axiom/hud/escritorio.py)
        self.acciones_escritorio = {}
        for nombre, titulo in (("reloj", "Reloj"), ("red", "Velocidad de internet")):
            a = QAction(titulo, widgets, checkable=True)
            a.setChecked(hud.escritorio.todos[nombre].visible_guardado)
            a.triggered.connect(lambda visible, n=nombre: hud.escritorio.poner_visible(n, visible))
            widgets.addAction(a)
            self.acciones_escritorio[nombre] = a
        widgets.aboutToShow.connect(lambda: [a.setChecked(hud.escritorio.todos[n].isVisible())
                                             for n, a in self.acciones_escritorio.items()])
        self.menu.addAction("Carpeta de AXIOM", lambda: os.startfile(carpetas.raiz()))  # capturas, Telegram, cámara…
        self.accion_orbe = self.menu.addAction(
            "Ocultar orbe", lambda: hud.mostrar_orbe() if hud.orbe_oculto else hud.ocultar_orbe())
        sub = self.menu.addMenu("Cerebro")
        grupo = QActionGroup(sub)
        self.acciones_cerebro = {}
        for nombre, titulo in estilo.NOMBRE_CEREBRO.items():
            a = QAction(titulo, sub, checkable=True)
            a.setChecked(nombre == app.activo)
            a.triggered.connect(lambda _c, n=nombre: hud.en_nucleo(app.activar, n))
            grupo.addAction(a)
            sub.addAction(a)
            self.acciones_cerebro[nombre] = a
        sub_permisos = self.menu.addMenu("Permisos")
        grupo_permisos = QActionGroup(sub_permisos)
        self.acciones_permiso = {}
        for modo, titulo in MODOS.items():
            a = QAction(titulo, sub_permisos, checkable=True)
            a.setChecked(modo == app.centinela.modo)
            a.triggered.connect(lambda _c, m=modo: hud.cambiar_permisos(m))
            grupo_permisos.addAction(a)
            sub_permisos.addAction(a)
            self.acciones_permiso[modo] = a
        # Te vas del PC: AXIOM te cuenta por Telegram Claude Code, descargas, copias, Steam y ComfyUI (axiom/vigia.py).
        # En un hilo: avisar por Telegram puede tardar y no debe frenar el núcleo ni la pantalla.
        self.accion_centinela = QAction("Modo centinela (avisos por Telegram)", self.menu, checkable=True)
        self.accion_centinela.setChecked(app.vigia.activo)
        self.accion_centinela.triggered.connect(
            lambda activo: threading.Thread(target=app.vigia.activar, args=(activo,), daemon=True).start())
        self.menu.addAction(self.accion_centinela)
        self.accion_pausa = QAction("Pausar micrófono", self.menu, checkable=True)
        self.accion_pausa.triggered.connect(lambda p: hud.en_nucleo(app.pausar_microfono, p))
        self.menu.addAction(self.accion_pausa)
        self.menu.addAction("Activar / desactivar tarjetas de información", hud.tarjetas.alternar)
        self.menu.addAction("Configuración…", hud.abrir_ajustes)
        self.menu.addSeparator()
        self.menu.addAction("Salir", hud.salir)
        self.icono = QSystemTrayIcon(icono_cerebro(app.activo))
        self.icono.setToolTip("AXIOM")
        self.icono.setContextMenu(self.menu)
        self.icono.activated.connect(hud.al_tocar_bandeja)
        self.icono.show()

    def ocultar(self) -> None:
        self.icono.hide()  # si no, el ícono queda "fantasma" en la bandeja hasta pasarle el mouse
