"""Ventana de correo (Gmail): la lista (no leídos o todos), el correo completo y redactar.

Redactar comparte el borrador con el núcleo (axiom/redaccion.py): si AXIOM escribe un correo aparece aquí; lo que
cambies se guarda al tiro, así «envíalo» manda lo que ves. «Enviar» lo manda directo (lo apretaste tú).
Todo lo que habla con Google corre en otro hilo con su propio cliente (gmail_api + google_cuenta.nuevo_servicio)."""
import html
import threading
import time
from datetime import date, datetime, timedelta

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QStackedWidget,
                             QVBoxLayout, QWidget)

from axiom import google_cuenta
from axiom.gmail_api import Borrador, Correo, CorreoCompleto, enviar, leer, listar, no_leidos, nombre_corto, respuesta_a
from axiom.google_cuenta import SinConectar
from axiom.hud import estilo
from axiom.hud.componentes import Recortada
from axiom.hud.ventana import Ventana, desplazable, linea, marcar, vaciar

ANCHO, ALTO = 420, 640
FRESCO_S = 60  # una lista leída hace menos que esto no se vuelve a pedir al abrir
_MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")
QSS_CORREO = f"""
QFrame#fila {{ border-radius: 10px; }}
QFrame#fila:hover {{ background: rgba(255,255,255,10); }}
QLabel#corDe {{ color: {estilo.TEXTO_2}; font-size: 9.5pt; }}
QLabel#corDeNuevo {{ color: {estilo.TEXTO}; font-size: 9.5pt; font-weight: 600; }}
QLabel#corAsunto {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
QLabel#corExtracto {{ color: {estilo.TEXTO_3}; font-size: 8.5pt; }}
QLabel#corFecha {{ color: {estilo.TEXTO_3}; font-size: 8.5pt; }}
QLabel#corPunto {{ color: #67E8F9; font-size: 9pt; }}
QLabel#corTitulo {{ color: {estilo.TEXTO}; font-size: 11.5pt; font-weight: 600; }}
QLabel#corCuerpo {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
"""


def fecha_corta(cuando: datetime | None, hoy: date | None = None) -> str:
    """Hoy -> «14:05»; ayer -> «ayer»; este año -> «27 oct»; antes -> «27/10/25»."""
    if cuando is None:
        return ""
    hoy = hoy or date.today()
    if cuando.date() == hoy:
        return f"{cuando:%H:%M}"
    if cuando.date() == hoy - timedelta(days=1):
        return "ayer"
    if cuando.year == hoy.year:
        return f"{cuando.day} {_MESES[cuando.month - 1]}"
    return f"{cuando:%d/%m/%y}"


class FilaCorreo(QFrame):
    """Un correo de la lista: punto si no está leído, remitente, fecha, asunto y extracto. Clic = abrirlo."""

    abrir = pyqtSignal(str)

    def __init__(self, correo: Correo):
        super().__init__(objectName="fila")
        self.correo = correo
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        capas = QVBoxLayout(self)
        capas.setContentsMargins(8, 6, 8, 6)
        capas.setSpacing(1)
        arriba = QHBoxLayout()
        arriba.setSpacing(6)
        if correo.no_leido:
            arriba.addWidget(QLabel("●", objectName="corPunto"))
        de = Recortada("corDeNuevo" if correo.no_leido else "corDe")
        de.poner(nombre_corto(correo.de))
        arriba.addWidget(de, 1)
        arriba.addWidget(QLabel(fecha_corta(correo.fecha), objectName="corFecha"))
        capas.addLayout(arriba)
        for texto, nombre in ((correo.asunto, "corAsunto"), (correo.extracto, "corExtracto")):
            etiqueta = Recortada(nombre)
            etiqueta.poner(texto)
            capas.addWidget(etiqueta)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self.abrir.emit(self.correo.id)


class VentanaCorreo(Ventana):
    _llegaron = pyqtSignal(str, object)  # (qué se pidió, resultado o excepción)

    def __init__(self, redaccion):
        super().__init__(ANCHO, ALTO, QSS_CORREO)
        self.redaccion = redaccion
        self.filtro = "no_leidos"
        self._listas: dict[str, tuple[float, list[Correo], int]] = {}
        self._pidiendo: set[str] = set()
        self._abierto: CorreoCompleto | None = None
        self._llenando = False  # mientras se llena el formulario no se guardan «cambios»
        self._llegaron.connect(self._recibir)
        self._armar()

    # ---------- armado ----------

    def _armar(self) -> None:
        self.lbl_cuantos = QLabel(objectName="venDato")
        self.cabecera("Correo", self.lbl_cuantos,
                      self.boton_icono("", "Redactar", lambda: self.redactar(Borrador(), "")),
                      self.boton_icono("", "Actualizar", lambda: self._cargar(forzar=True)))
        self.pila = QStackedWidget()
        self.pila.addWidget(self._vista_lista())
        self.pila.addWidget(self._vista_leer())
        self.pila.addWidget(self._vista_redactar())
        self.capas.addWidget(self.pila, 1)
        self.lbl_estado = QLabel(objectName="pie")
        self.lbl_estado.setWordWrap(True)
        self.capas.addWidget(self.lbl_estado)

    def _vista_lista(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        fila = QHBoxLayout()
        self.btn_filtros = {}
        for clave, texto in (("no_leidos", "No leídos"), ("todos", "Todos")):
            boton = QPushButton(texto, objectName="opcion")
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.clicked.connect(lambda _c, k=clave: self.mostrar(k))
            fila.addWidget(boton)
            self.btn_filtros[clave] = boton
        fila.addStretch(1)
        v.addLayout(fila)
        zona, self.lista_capas = desplazable()
        v.addWidget(zona, 1)
        return w

    def _vista_leer(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        arriba = QHBoxLayout()
        volver = QPushButton("‹ Bandeja", objectName="opcion")
        volver.clicked.connect(lambda: self.pila.setCurrentIndex(0))
        arriba.addWidget(volver)
        arriba.addStretch(1)
        v.addLayout(arriba)
        self.lbl_asunto = QLabel(objectName="corTitulo")
        self.lbl_asunto.setWordWrap(True)
        self.lbl_meta = QLabel(objectName="venDato")
        self.lbl_meta.setWordWrap(True)
        self.lbl_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(self.lbl_asunto)
        v.addWidget(self.lbl_meta)
        v.addWidget(linea())
        zona, capas = desplazable()
        self.lbl_cuerpo = QLabel(objectName="corCuerpo")
        self.lbl_cuerpo.setWordWrap(True)
        self.lbl_cuerpo.setTextFormat(Qt.TextFormat.PlainText)
        self.lbl_cuerpo.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.lbl_cuerpo.setAlignment(Qt.AlignmentFlag.AlignTop)
        capas.addWidget(self.lbl_cuerpo)
        capas.addStretch(1)
        v.addWidget(zona, 1)
        abajo = QHBoxLayout()
        responder = QPushButton("Responder", objectName="primario")
        responder.clicked.connect(lambda: self._abierto and self.redactar(respuesta_a(self._abierto), ""))
        gmail = QPushButton("Abrir en Gmail ↗", objectName="accion")
        gmail.clicked.connect(lambda: self._abierto and QDesktopServices.openUrl(
            QUrl(f"https://mail.google.com/mail/u/0/#inbox/{self._abierto.id}")))
        abajo.addWidget(responder)
        abajo.addWidget(gmail)
        abajo.addStretch(1)
        v.addLayout(abajo)
        return w

    def _vista_redactar(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        self.lbl_nota = QLabel(objectName="venDato")
        self.lbl_nota.setWordWrap(True)
        v.addWidget(self.lbl_nota)
        self.campo_para = QLineEdit(objectName="campo", placeholderText="Para (separa con coma)")
        self.campo_cc = QLineEdit(objectName="campo", placeholderText="CC (opcional)")
        self.campo_asunto = QLineEdit(objectName="campo", placeholderText="Asunto")
        self.campo_cuerpo = QPlainTextEdit(objectName="texto", placeholderText="Escribe aquí…")
        for campo in (self.campo_para, self.campo_cc, self.campo_asunto):
            v.addWidget(campo)
            campo.textChanged.connect(self._guardar_cambios)
        self.campo_cuerpo.textChanged.connect(self._guardar_cambios)
        v.addWidget(self.campo_cuerpo, 1)
        abajo = QHBoxLayout()
        self.btn_enviar = QPushButton("Enviar", objectName="primario")
        self.btn_enviar.clicked.connect(self._enviar)
        descartar = QPushButton("Descartar", objectName="accion")
        descartar.clicked.connect(self._descartar)
        abajo.addWidget(self.btn_enviar)
        abajo.addWidget(descartar)
        abajo.addStretch(1)
        v.addLayout(abajo)
        return w

    # ---------- lista ----------

    def mostrar(self, filtro: str = "") -> None:
        if filtro in ("no_leidos", "todos"):
            self.filtro = filtro
        for clave, boton in self.btn_filtros.items():
            marcar(boton, clave == self.filtro)
        self.pila.setCurrentIndex(0)
        self._pintar_lista()
        self._cargar()
        self.show()
        self.raise_()

    def _pintar_lista(self) -> None:
        vaciar(self.lista_capas)
        _instante, correos, total = self._listas.get(self.filtro, (0.0, None, None))
        if total is not None:
            self.lbl_cuantos.setText(f"{total} sin leer" if total else "al día")
        if correos is None:
            self.lista_capas.addStretch(1)
            return
        if not correos:
            vacio = "No tienes correos sin leer. Bien ahí." if self.filtro == "no_leidos" else "La bandeja está vacía."
            self.lista_capas.addWidget(QLabel(vacio, objectName="vacio"))
        for correo in correos:
            fila = FilaCorreo(correo)
            fila.abrir.connect(self.abrir_correo)
            self.lista_capas.addWidget(fila)
        self.lista_capas.addStretch(1)

    # ---------- leer ----------

    def abrir_correo(self, id_correo: str) -> None:
        self.lbl_asunto.setText("Abriendo…")
        self.lbl_meta.setText("")
        self.lbl_cuerpo.setText("")
        self.pila.setCurrentIndex(1)
        self._en_hilo("correo", lambda servicio: leer(servicio, id_correo))

    def _pintar_correo(self, c: CorreoCompleto) -> None:
        self._abierto = c
        self.lbl_asunto.setText(c.asunto)
        meta = [f"De: {c.de}", f"Para: {c.para}"] + ([f"CC: {c.cc}"] if c.cc else [])
        meta.append(f"{c.fecha:%d/%m/%Y %H:%M}" if c.fecha else "")
        if c.adjuntos:
            meta.append("Adjuntos: " + ", ".join(c.adjuntos))
        self.lbl_meta.setText(html.escape("\n".join(m for m in meta if m)).replace("\n", "<br>"))
        self.lbl_cuerpo.setText(c.cuerpo or "(sin texto)")

    # ---------- redactar ----------

    def redactar(self, borrador: Borrador, nota: str) -> None:
        self.redaccion.poner(borrador)
        self.mostrar_borrador(nota)

    def mostrar_borrador(self, nota: str = "AXIOM lo redactó: revísalo, cámbialo si quieres y aprieta Enviar "
                                             "(o pídele que lo envíe).") -> None:
        borrador = self.redaccion.actual() or Borrador()
        self._llenando = True
        self.campo_para.setText(borrador.para)
        self.campo_cc.setText(borrador.cc)
        self.campo_asunto.setText(borrador.asunto)
        self.campo_cuerpo.setPlainText(borrador.cuerpo)
        self._llenando = False
        self.lbl_nota.setText(nota)
        self.lbl_nota.setVisible(bool(nota))
        self.btn_enviar.setEnabled(True)
        self.pila.setCurrentIndex(2)
        self.show()
        self.raise_()

    def _guardar_cambios(self) -> None:
        if not self._llenando:
            self.redaccion.editar(para=self.campo_para.text().strip(), cc=self.campo_cc.text().strip(),
                                  asunto=self.campo_asunto.text().strip(), cuerpo=self.campo_cuerpo.toPlainText())

    def _enviar(self) -> None:
        borrador = self.redaccion.actual()
        if borrador is None:
            return
        self.btn_enviar.setEnabled(False)
        self.lbl_estado.setText("Enviando…")

        def mandar(servicio):
            google_cuenta.exigir_envio()
            enviar(servicio, borrador)
            return borrador.para

        self._en_hilo("enviado", mandar)

    def _descartar(self) -> None:
        self.redaccion.poner(None)
        self.lbl_estado.setText("Borrador descartado.")
        self.mostrar()

    def borrador_enviado(self, para: str) -> None:
        """AXIOM lo envió (enviar_borrador): el formulario se limpia y vuelve a la bandeja."""
        self.lbl_estado.setText(f"Enviado a {para}.")
        if self.pila.currentIndex() == 2:
            self.mostrar()

    # ---------- hilos ----------

    def _cargar(self, forzar: bool = False) -> None:
        guardado = self._listas.get(self.filtro)
        if guardado and not forzar and time.monotonic() - guardado[0] < FRESCO_S:
            return
        filtro = self.filtro
        consulta = "in:inbox is:unread" if filtro == "no_leidos" else "in:inbox"
        self._en_hilo(f"lista:{filtro}", lambda servicio: (listar(servicio, consulta, 25), no_leidos(servicio)))

    def _en_hilo(self, pedido: str, trabajo) -> None:
        if pedido in self._pidiendo:
            return
        self._pidiendo.add(pedido)
        if pedido.startswith("lista"):
            self.lbl_estado.setText("Revisando tu correo…")

        def correr() -> None:
            try:
                resultado = trabajo(google_cuenta.nuevo_servicio("gmail", "v1"))
            except Exception as e:  # sin conexión, sin permiso o sin internet: se dice abajo
                resultado = e
            self._llegaron.emit(pedido, resultado)

        threading.Thread(target=correr, daemon=True, name="correo").start()

    def _recibir(self, pedido: str, resultado) -> None:
        self._pidiendo.discard(pedido)
        if isinstance(resultado, Exception):
            self.lbl_estado.setText(str(resultado) if isinstance(resultado, (SinConectar, ValueError))
                                    else f"No pude hablar con Gmail: {resultado}")
            if pedido == "enviado":
                self.btn_enviar.setEnabled(True)
            return
        if pedido.startswith("lista:"):
            correos, total = resultado
            self._listas[pedido.partition(":")[2]] = (time.monotonic(), correos, total)
            if pedido.endswith(self.filtro) and self.pila.currentIndex() == 0:
                self._pintar_lista()
            self.lbl_estado.setText(f"Actualizado a las {datetime.now():%H:%M}")
        elif pedido == "correo":
            self._pintar_correo(resultado)
            self.lbl_estado.setText("")
        elif pedido == "enviado":
            self.redaccion.poner(None)
            self._listas.clear()
            self.lbl_estado.setText(f"Enviado a {resultado}.")
            self.mostrar()
