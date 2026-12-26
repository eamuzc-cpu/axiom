"""Panel de chat: crece desde el orbe (no desde el centro), con selector de cerebro,
conversación en globos, herramientas usadas como chips y la tarjeta de confirmación en ámbar.

Se arma con piezas: la conversación (panel_conversacion.py) y el movimiento y tamaño (panel_movimiento.py).
La burbuja de subtítulos vive en burbuja.py; se re-exporta aquí por compatibilidad."""
from PyQt6.QtCore import QPoint, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea,
                             QSizePolicy, QVBoxLayout, QWidget)

from axiom.centinela import MODOS
from axiom.hud import estilo
from axiom.hud.acciones import ACCIONES, POR_DEFECTO
from axiom.hud.burbuja import Burbuja  # noqa: F401  (compatibilidad: antes vivía aquí)
from axiom.hud.componentes import (ALTO, ALTO_MIN, ANCHO, ANCHO_MIN, SOMBRA, Flotante, Recortada, SoltarArchivos, etiqueta,
                                   icono_glifo)
from axiom.hud.panel_conversacion import ConversacionMixin
from axiom.hud.panel_movimiento import MovimientoMixin

__all__ = ["Panel", "Burbuja", "Flotante", "SOMBRA"]


class Panel(MovimientoMixin, ConversacionMixin, SoltarArchivos, Flotante):
    archivos = pyqtSignal(list)  # archivos soltados sobre el chat
    detener = pyqtSignal()  # cortar el pedido en curso
    enviar = pyqtSignal(str)
    elegir_cerebro = pyqtSignal(str)
    escuchar = pyqtSignal()
    pausar = pyqtSignal(bool)
    responder = pyqtSignal(bool)
    cerrar = pyqtSignal()
    ajustes = pyqtSignal()
    elegir_permisos = pyqtSignal(str)
    redimensionado = pyqtSignal(int, int)  # al soltar el borde: el HUD guarda el tamaño
    accion = pyqtSignal(str)  # botón rápido apretado (id de acciones.ACCIONES)
    ver_en_grande = pyqtSignal(list, int)  # una miniatura de ComfyUI tocada: el HUD abre el visor

    def __init__(self, cerebro: str, disponibles: dict[str, bool], acciones: list[str] | None = None):
        super().__init__(radio=20)
        self._acciones_iniciales = POR_DEFECTO if acciones is None else acciones
        self._tamano = QSize(ANCHO + 2 * SOMBRA, ALTO + 2 * SOMBRA)
        self.setMinimumSize(ANCHO_MIN + 2 * SOMBRA, ALTO_MIN + 2 * SOMBRA)
        self.resize(self._tamano)
        self.fondo.setAlpha(191)  # el chat al 75 % de opacidad (pedido 15/10)
        self.setMouseTracking(True)  # para mostrar el cursor de cambiar tamaño al pasar por el borde
        self.setAcceptDrops(True)
        self._redim: tuple | None = None  # (bordes, punto inicial, geometría inicial) mientras arrastras
        self._esquina = "LT"  # la esquina lejos del orbe: ahí va la marca para agarrar
        self.cerebro = cerebro
        self._fase = "reposo"
        self._chips: list[QLabel] = []
        self._costo = 0.0
        self._puntos = 0
        self._anim = None
        self._vivo = None  # (bloque, caja, texto, [lo escrito]) de la respuesta que llega en vivo
        self._reloj_vivo = QTimer(self, singleShot=True, timeout=self._pintar_vivo)
        self._armar(disponibles)

    # ---------- construcción ----------

    def _armar(self, disponibles: dict[str, bool]) -> None:
        raiz = QVBoxLayout(self)
        raiz.setSizeConstraint(QVBoxLayout.SizeConstraint.SetNoConstraint)  # el contenido nunca agranda la ventana
        raiz.setContentsMargins(SOMBRA + 18, SOMBRA + 14, SOMBRA + 18, SOMBRA + 12)
        raiz.setSpacing(12)

        cabecera = QHBoxLayout()
        self.punto = QLabel()
        self.punto.setFixedSize(10, 10)
        cabecera.addWidget(self.punto)
        titulos = QVBoxLayout()
        titulos.setSpacing(0)
        titulos.addWidget(etiqueta("AXIOM", "marca"))
        self.lbl_fase = etiqueta("", "fase")
        # Un aviso largo ("No se pudo abrir el micrófono...") ensanchaba el panel: ahora se corta.
        self.lbl_fase.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        titulos.addWidget(self.lbl_fase)
        cabecera.addLayout(titulos, 1)
        engranaje = self._boton_icono(estilo.ICONO["ajustes"], "Configuración: micrófono, voz, cerebros, claves")
        engranaje.clicked.connect(self.ajustes.emit)
        cabecera.addWidget(engranaje)
        self.btn_pausa = self._boton_icono(estilo.ICONO["pausa"], "Pausar el micrófono (las palmadas no hacen nada)")
        self.btn_pausa.setCheckable(True)
        self.btn_pausa.toggled.connect(self._al_pausar)
        cabecera.addWidget(self.btn_pausa)
        cerrar = self._boton_icono(estilo.ICONO["cerrar"], "Ocultar (Esc)")
        cerrar.clicked.connect(self.cerrar.emit)
        cabecera.addWidget(cerrar)
        raiz.addLayout(cabecera)

        segmentos = QFrame(objectName="segmentos")
        fila = QHBoxLayout(segmentos)
        fila.setContentsMargins(3, 3, 3, 3)
        fila.setSpacing(3)
        self._grupo = QButtonGroup(self)
        self.botones_cerebro: dict[str, QPushButton] = {}
        for nombre, titulo in estilo.NOMBRE_CEREBRO.items():
            b = QPushButton(f"●  {titulo}")
            b.setCheckable(True)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setEnabled(disponibles.get(nombre, True))
            if not b.isEnabled():
                b.setToolTip("No disponible: revisa la clave en .env o con python -m axiom --doctor")
            b.setStyleSheet(self._estilo_segmento(estilo.color_cerebro(nombre)))
            b.clicked.connect(lambda _c, n=nombre: self.elegir_cerebro.emit(n))
            self._grupo.addButton(b)
            self.botones_cerebro[nombre] = b
            fila.addWidget(b)
        raiz.addWidget(segmentos)

        self.lista = QWidget()
        self.mensajes = QVBoxLayout(self.lista)
        self.mensajes.setContentsMargins(0, 4, 6, 4)
        self.mensajes.setSpacing(12)
        self.mensajes.addStretch(1)
        self._vacio = self._estado_vacio()
        self.mensajes.addWidget(self._vacio)
        self.lbl_pensando = etiqueta("", "pensando")
        self.lbl_pensando.hide()
        self.mensajes.addWidget(self.lbl_pensando)
        self.desplazar = QScrollArea()
        self.desplazar.setWidgetResizable(True)
        self.desplazar.setWidget(self.lista)
        self.desplazar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        raiz.addWidget(self.desplazar, 1)

        self.tarjeta = self._tarjeta_confirmar()
        raiz.addWidget(self.tarjeta)

        # Botones rápidos: justo sobre la caja de escribir; a la derecha, qué pasó al apretar uno.
        self.fila_acciones = QHBoxLayout()
        self.fila_acciones.setSpacing(2)
        self.botones_accion: dict[str, QPushButton] = {}
        self.lbl_aviso = Recortada("aviso")
        self.lbl_aviso.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight)
        self._reloj_aviso = QTimer(self, singleShot=True, timeout=lambda: self.lbl_aviso.poner(""))
        raiz.addLayout(self.fila_acciones)
        self.set_acciones(self._acciones_iniciales)

        entrada = QFrame(objectName="entrada")
        entrada.setFixedHeight(48)
        fila = QHBoxLayout(entrada)
        fila.setContentsMargins(8, 6, 8, 6)
        self.btn_mic = self._boton_icono(estilo.ICONO["mic"], "Hablar sin aplaudir")
        self.btn_mic.clicked.connect(self.escuchar.emit)
        fila.addWidget(self.btn_mic)
        self.campo = QLineEdit()
        self.campo.setPlaceholderText("Escribe o aplaude dos veces…")
        self.campo.returnPressed.connect(self._enviar)
        fila.addWidget(self.campo, 1)
        fila.addWidget(self._boton_permisos())
        self.btn_enviar = QPushButton(estilo.ICONO["enviar"])
        self.btn_enviar.setFont(estilo.iconos(10))
        self.btn_enviar.setFixedSize(34, 34)
        self.btn_enviar.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_enviar.clicked.connect(self._enviar)
        fila.addWidget(self.btn_enviar)
        raiz.addWidget(entrada)

        pie = QHBoxLayout()
        pie.addWidget(etiqueta("Alt+Espacio abre/cierra · Esc oculta", "pie"))
        pie.addStretch(1)
        self.lbl_costo = etiqueta("", "pie")
        pie.addWidget(self.lbl_costo)
        raiz.addLayout(pie)

        self._reloj_puntos = QTimer(self, timeout=self._animar_puntos)
        self.set_cerebro(self.cerebro)
        self.set_fase("reposo")

    # ---------- botones rápidos ----------

    def set_acciones(self, ids: list[str]) -> None:
        """(Re)arma la fila con esos botones, en ese orden; los desconocidos se ignoran."""
        while self.fila_acciones.count():
            w = self.fila_acciones.takeAt(0).widget()
            if w is not None and w is not self.lbl_aviso:
                w.deleteLater()
        self.botones_accion = {}
        for ident in ids:
            acc = ACCIONES.get(ident)
            if acc is None or ident in self.botones_accion:
                continue
            b = self._boton_icono(acc.glifo, acc.ayuda)
            b.clicked.connect(lambda _c, i=ident: self.accion.emit(i))
            self.fila_acciones.addWidget(b)
            self.botones_accion[ident] = b
        self.fila_acciones.addWidget(self.lbl_aviso, 1)
        self.lbl_aviso.setVisible(bool(self.botones_accion))

    def accion_ocupada(self, ident: str, ocupada: bool) -> None:
        """Mientras una acción corre, su botón queda apagado (evita apretarlo dos veces)."""
        if ident in self.botones_accion:
            self.botones_accion[ident].setEnabled(not ocupada)

    def mostrar_aviso(self, texto: str, error: bool = False) -> None:
        """Qué pasó al apretar un botón; se borra solo a los 5 s."""
        self.lbl_aviso.setStyleSheet(f"color: {estilo.ERROR.name() if error else estilo.TEXTO_2};")
        self.lbl_aviso.poner(texto)
        self.lbl_aviso.setToolTip(texto)
        self._reloj_aviso.start(5000)

    # ---------- permisos ----------

    def _boton_permisos(self) -> QPushButton:
        """Un ícono junto a «enviar» con el modo actual; al tocarlo, menú con los tres."""
        self.btn_permisos = self._boton_icono("", "")
        self.menu_permisos = QMenu(self)
        self.acciones_permiso = {}
        for modo, (titulo, color, glifo) in estilo.PERMISO.items():
            accion = self.menu_permisos.addAction(icono_glifo(glifo, color), MODOS[modo])
            accion.triggered.connect(lambda _c, m=modo: self.elegir_permisos.emit(m))
            self.acciones_permiso[modo] = accion
        self.btn_permisos.clicked.connect(
            lambda: self.menu_permisos.popup(self.btn_permisos.mapToGlobal(self.btn_permisos.rect().topLeft())
                                             - QPoint(0, self.menu_permisos.sizeHint().height() + 4)))
        return self.btn_permisos

    def set_permisos(self, modo: str) -> None:
        titulo, color, glifo = estilo.PERMISO[modo]
        self.btn_permisos.setText(glifo)
        # La fuente va en la hoja de estilos: si no, la regla general "Segoe UI" pisa el glifo (sale un cuadro).
        self.btn_permisos.setStyleSheet(f"QPushButton {{ color: {color.name()}; font-family: 'Segoe MDL2 Assets'; }}"
                                        f"QPushButton:hover {{ background: {estilo.rgba(color, 0.16)}; }}")
        self.btn_permisos.setToolTip(f"Permisos: {MODOS[modo]}. Toca para cambiar.")
        for m, accion in self.acciones_permiso.items():  # el activo, en negrita
            fuente = accion.font()
            fuente.setBold(m == modo)
            accion.setFont(fuente)

    # ---------- estilo de botones ----------

    def _boton_icono(self, glifo: str, ayuda: str) -> QPushButton:
        b = QPushButton(glifo)
        b.setObjectName("icono")
        b.setFont(estilo.iconos(10.5))
        b.setFixedSize(30, 30)
        b.setToolTip(ayuda)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        return b

    @staticmethod
    def _estilo_segmento(c: QColor) -> str:
        return (f"QPushButton {{ color: {estilo.TEXTO_2}; border-radius: 8px; padding: 6px 0; font-size: 9.5pt; }}"
                f"QPushButton:hover {{ color: {estilo.TEXTO}; background: rgba(255,255,255,10); }}"
                f"QPushButton:checked {{ color: {estilo.TEXTO}; background: {estilo.rgba(c, 0.16)};"
                f" border: 1px solid {estilo.rgba(c, 0.55)}; font-weight: 600; }}"
                f"QPushButton:disabled {{ color: {estilo.TEXTO_3}; }}")

    # ---------- estado ----------

    def set_cerebro(self, nombre: str) -> None:
        self.cerebro = nombre
        c = estilo.color_cerebro(nombre)
        if nombre in self.botones_cerebro:
            self.botones_cerebro[nombre].setChecked(True)
        self.punto.setStyleSheet(f"background: {c.name()}; border-radius: 5px; border: 2px solid {estilo.rgba(c, 0.35)};")
        # La fuente va en la hoja de estilos: si no, la regla general "Segoe UI" pisa a setFont y el glifo sale como cuadro.
        self.btn_enviar.setStyleSheet(f"QPushButton {{ background: {c.name()}; color: #0B0D11; border-radius: 17px;"
                                      f" font-family: 'Segoe MDL2 Assets'; font-size: 10pt; }}"
                                      f"QPushButton:hover {{ background: {c.lighter(115).name()}; }}")
        self.set_fase(self._fase)

    def set_fase(self, fase: str) -> None:
        self._fase = fase
        texto = estilo.FASE_TEXTO.get(fase, fase).format(cerebro=estilo.NOMBRE_CEREBRO.get(self.cerebro, self.cerebro))
        if self.btn_pausa.isChecked() and fase == "reposo":
            texto = "Micrófono en pausa · escribe tu pedido"
        self.lbl_fase.setText(texto)
        escuchando = fase == "escuchando"
        self.btn_mic.setStyleSheet(f"background: {estilo.ESCUCHA.name()}; color: #0B0D11; border-radius: 15px;"
                                   " font-family: 'Segoe MDL2 Assets';" if escuchando else "")
        if fase in ("pensando", "transcribiendo"):
            self.lbl_pensando.show()
            self._reloj_puntos.start(350)
        else:
            self.lbl_pensando.hide()
            self._reloj_puntos.stop()
        # Mientras piensa o habla, el botón de enviar es «detener» (con el cuadro vacío): corta sin cerrar AXIOM.
        ocupado = fase in ("pensando", "hablando")
        self.btn_enviar.setText(estilo.ICONO["detener" if ocupado else "enviar"])
        self.btn_enviar.setToolTip("Detener lo que está haciendo (o di «basta»)" if ocupado else "Enviar")

    def mostrar_estado(self, texto: str) -> None:
        self.lbl_fase.setText(texto)

    def set_pausado(self, pausado: bool) -> None:
        self.btn_pausa.blockSignals(True)
        self.btn_pausa.setChecked(pausado)
        self.btn_pausa.setText(estilo.ICONO["play" if pausado else "pausa"])
        self.btn_pausa.blockSignals(False)
        self.set_fase(self._fase)

    def sumar_costo(self, usd: float) -> None:
        self._costo += usd
        self._pie_derecho()

    def mostrar_tiempos(self, e: dict) -> None:
        """Pie del chat: cuánto tardó la última respuesta (y el primer texto, y tok/s del local)."""
        if e.get("segundos") is None:
            return
        def s(valor: float, decimales: int = 1) -> str:
            return f"{valor:.{decimales}f}".replace(".", ",") + " s"

        if e.get("rapido"):
            partes = [f"al tiro · {s(e['segundos'], 2)}"]
        else:
            partes = [s(e["segundos"])]
            if e.get("primera") is not None:
                partes.insert(0, f"1.ª palabra {s(e['primera'])}")
            if e.get("velocidad"):
                partes.append(f"{e['velocidad']:.0f} tok/s")
        self._tiempos = " · ".join(partes)
        self._pie_derecho()

    def _pie_derecho(self) -> None:
        partes = [getattr(self, "_tiempos", ""), f"sesión ${self._costo:.3f}" if self._costo else ""]
        self.lbl_costo.setText("   ".join(p for p in partes if p))

    def _animar_puntos(self) -> None:
        self._puntos = (self._puntos + 1) % 4
        base = "Transcribiendo" if self._fase == "transcribiendo" else f"{estilo.NOMBRE_CEREBRO.get(self.cerebro, '')} está pensando"
        self.lbl_pensando.setText(base + "." * self._puntos)

    # ---------- entrada ----------

    def _enviar(self) -> None:
        texto = self.campo.text().strip()
        if texto:
            self.campo.clear()
            self.enviar.emit(texto)
        elif self._fase in ("pensando", "hablando"):
            self.detener.emit()

    def _al_pausar(self, pausado: bool) -> None:
        self.btn_pausa.setText(estilo.ICONO["play" if pausado else "pausa"])
        self.pausar.emit(pausado)

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.cerrar.emit()
        else:
            super().keyPressEvent(e)
