"""Ventanas del sistema: PC (uso y temperatura de CPU y GPU), discos, procesos que más consumen y modelo local.
Se actualizan solas mientras están abiertas (cerradas no gastan nada); la lectura corre en otro hilo para que
nvidia-smi o recorrer los procesos nunca traben la HUD. Barras con los colores de las tarjetas (verde, ámbar, rojo)."""
import threading

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget

from axiom import rendimiento
from axiom.hud import estilo
from axiom.hud.sistema_datos import (Disco, EstadoModelo, MuestreoPC, MuestreoProcesos, Proceso, UsoPC, discos,
                                     estado_modelo)
from axiom.hud.ventana import Ventana, linea, marcar

QSS_SISTEMA = f"""
QProgressBar {{ background: rgba(255,255,255,14); border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ border-radius: 3px; background: #34D399; }}
QProgressBar[nivel="medio"]::chunk {{ background: #FBBF24; }}
QProgressBar[nivel="alto"]::chunk {{ background: #F87171; }}
QLabel#sisNombre {{ color: {estilo.TEXTO}; font-size: 9.5pt; font-weight: 600; }}
QLabel#sisValor {{ color: {estilo.TEXTO}; font-size: 9.5pt; }}
QLabel#sisDetalle {{ color: {estilo.TEXTO_3}; font-size: 8.5pt; }}
QLabel#sisGrande {{ color: {estilo.TEXTO}; font-size: 20pt; font-weight: 300; }}
"""
SIN_TEMP_CPU = ("Windows no deja leer la temperatura de la CPU sin ser administrador. Abre LibreHardwareMonitor "
                "(gratis) o corre AXIOM como administrador y aparece sola.")


def nivel(porcentaje: float | None, medio: float = 70, alto: float = 90) -> str:
    if porcentaje is None:
        return "bajo"
    return "alto" if porcentaje >= alto else "medio" if porcentaje >= medio else "bajo"


def poner_barra(barra: QProgressBar, porcentaje: float | None, medio: float = 70, alto: float = 90) -> None:
    barra.setValue(int(round(porcentaje or 0)))
    barra.setProperty("nivel", nivel(porcentaje, medio, alto))
    barra.style().unpolish(barra)
    barra.style().polish(barra)


def _barra() -> QProgressBar:
    barra = QProgressBar()
    barra.setRange(0, 100)
    barra.setTextVisible(False)
    return barra


def _gb(valor: float | None) -> str:
    return "—" if valor is None else f"{valor:,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _temp(valor: float | None) -> str:
    return "— °C" if valor is None else f"{valor:.0f} °C"


class Fila:
    """Nombre a la izquierda, valor a la derecha, detalle abajo y una barra."""

    def __init__(self, grilla: QGridLayout, fila: int, nombre: str):
        self.nombre = QLabel(nombre, objectName="sisNombre")
        self.valor = QLabel(objectName="sisValor")
        self.valor.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.detalle = QLabel(objectName="sisDetalle")
        self.barra = _barra()
        grilla.addWidget(self.nombre, fila * 3, 0)
        grilla.addWidget(self.valor, fila * 3, 1)
        grilla.addWidget(self.detalle, fila * 3 + 1, 0, 1, 2)
        grilla.addWidget(self.barra, fila * 3 + 2, 0, 1, 2)

    def poner(self, valor: str, detalle: str, porcentaje: float | None, medio: float = 70, alto: float = 90) -> None:
        self.valor.setText(valor)
        self.detalle.setText(detalle)
        poner_barra(self.barra, porcentaje, medio, alto)


class VentanaEnVivo(Ventana):
    """Una ventana que lee algo cada `cada_ms` mientras está abierta. leer() corre en otro hilo; pintar() en el de Qt."""

    _llego = pyqtSignal(object)

    def __init__(self, ancho: int, alto: int, cada_ms: int):
        super().__init__(ancho, alto, QSS_SISTEMA)
        self._ocupado = False
        self._reloj = QTimer(self, interval=cada_ms, timeout=self._tic)
        self._llego.connect(self._recibir)
        self.lbl_estado = QLabel(objectName="pie")
        self.lbl_estado.setWordWrap(True)

    def leer(self):
        raise NotImplementedError

    def pintar(self, datos) -> None:
        raise NotImplementedError

    def mostrar(self) -> None:
        self.show()
        self.raise_()
        self._pedir()
        self._reloj.start()

    def hideEvent(self, e) -> None:
        self._reloj.stop()  # cerrada no lee nada
        super().hideEvent(e)

    def _tic(self) -> None:
        if not rendimiento.pausado():  # en modo ahorro queda lo leído al abrir
            self._pedir()

    def _pedir(self) -> None:
        if self._ocupado:
            return
        self._ocupado = True
        threading.Thread(target=self._trabajo, daemon=True, name=type(self).__name__).start()

    def _trabajo(self) -> None:
        try:
            datos = rendimiento.COSTOS.medir("ventana " + type(self).__name__.removeprefix("Ventana"), self.leer)
        except Exception as e:  # que una lectura fallida no mate la ventana: se dice abajo y se reintenta
            datos = e
        self._llego.emit(datos)

    def _recibir(self, datos) -> None:
        self._ocupado = False
        if isinstance(datos, Exception):
            self.lbl_estado.setText(f"No pude leer: {datos}")
        else:
            self.lbl_estado.setText("")
            self.pintar(datos)


class VentanaPC(VentanaEnVivo):
    def __init__(self):
        super().__init__(360, 330, 2000)
        self._muestreo = MuestreoPC()
        self.cabecera("Estado del PC")
        grilla = QGridLayout()
        grilla.setVerticalSpacing(3)
        self.cpu, self.ram, self.gpu, self.vram = (Fila(grilla, i, n) for i, n in enumerate(("CPU", "RAM", "GPU", "VRAM")))
        self.capas.addLayout(grilla)
        self.capas.addStretch(1)
        self.capas.addWidget(self.lbl_estado)

    def leer(self) -> UsoPC:
        return self._muestreo.leer()

    def pintar(self, uso: UsoPC) -> None:
        self.cpu.poner(f"{uso.cpu:.0f} %  ·  {_temp(uso.cpu_temp)}", "Temperatura no disponible: pasa el mouse para "
                       "ver por qué" if uso.cpu_temp is None else "Procesador", uso.cpu)
        self.cpu.detalle.setToolTip(SIN_TEMP_CPU if uso.cpu_temp is None else "")
        self.ram.poner(f"{uso.ram:.0f} %", f"{_gb(uso.ram_usada)} de {_gb(uso.ram_total)} GB", uso.ram)
        g = uso.gpu
        if g is None:
            self.gpu.poner("—", "No encontré una GPU NVIDIA (nvidia-smi no respondió)", None)
            self.vram.poner("—", "", None)
            return
        vatios = f" · {g.watts:.0f} W" if g.watts is not None else ""
        self.gpu.poner(f"{g.uso or 0:.0f} %  ·  {_temp(g.temp)}", f"{g.nombre}{vatios}", g.uso)
        vram = 100 * g.vram_usada / g.vram_total if g.vram_usada is not None and g.vram_total else None
        self.vram.poner(f"{vram or 0:.0f} %", f"{_gb(g.vram_usada)} de {_gb(g.vram_total)} GB", vram, 75, 92)


COLOR_NIVEL = {"bajo": "#34D399", "medio": "#FBBF24", "alto": "#F87171"}


class Medidor(QWidget):
    """Un reloj de disco: el arco es lo usado (verde, ámbar desde 80 %, rojo desde 92 %), el % al medio."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(124, 124)
        self.porcentaje = 0.0

    def poner(self, porcentaje: float) -> None:
        self.porcentaje = max(0.0, min(100.0, porcentaje))
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        anillo = QRectF(9, 9, self.width() - 18, self.height() - 18)
        p.setPen(QPen(QColor(255, 255, 255, 18), 10, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawEllipse(anillo)
        p.setPen(QPen(QColor(COLOR_NIVEL[nivel(self.porcentaje, 80, 92)]), 10, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap))
        p.drawArc(anillo, 90 * 16, int(-360 * 16 * self.porcentaje / 100))  # desde arriba, como un reloj
        p.setPen(QColor(estilo.TEXTO))
        p.setFont(estilo.fuente(17, QFont.Weight.DemiBold))
        p.drawText(QRectF(0, self.height() / 2 - 20, self.width(), 30), Qt.AlignmentFlag.AlignCenter,
                   f"{self.porcentaje:.0f} %")
        p.setPen(QColor(estilo.TEXTO_3))
        p.setFont(estilo.fuente(8))
        p.drawText(QRectF(0, self.height() / 2 + 8, self.width(), 16), Qt.AlignmentFlag.AlignCenter, "usado")
        p.end()


class VentanaDiscos(VentanaEnVivo):
    """Un reloj por disco (de a dos por fila), con cuánto queda libre debajo."""

    def __init__(self):
        super().__init__(360, 270, 15000)
        self.cabecera("Discos")
        self.grilla = QGridLayout()
        self.grilla.setHorizontalSpacing(12)
        self.grilla.setVerticalSpacing(10)
        self.capas.addLayout(self.grilla)
        self.capas.addStretch(1)
        self.capas.addWidget(self.lbl_estado)
        self._discos: dict[str, tuple[Medidor, QLabel, QLabel]] = {}

    def leer(self) -> list[Disco]:
        return discos()

    def pintar(self, lista: list[Disco]) -> None:
        for i, d in enumerate(lista):
            if d.unidad not in self._discos:
                caja = QVBoxLayout()
                caja.setSpacing(2)
                medidor = Medidor()
                nombre = QLabel(f"{d.unidad}  {d.nombre}".strip(), objectName="sisNombre")
                detalle = QLabel(objectName="sisDetalle")
                for w in (medidor, nombre, detalle):
                    caja.addWidget(w, alignment=Qt.AlignmentFlag.AlignHCenter)
                self.grilla.addLayout(caja, i // 2, i % 2)
                self._discos[d.unidad] = (medidor, nombre, detalle)
            medidor, _nombre, detalle = self._discos[d.unidad]
            medidor.poner(d.porcentaje)
            detalle.setText(f"{_gb(d.libre)} GB libres de {_gb(d.total)}")
            medidor.setToolTip(f"Usado {_gb(d.usado)} de {_gb(d.total)} GB")


class VentanaProcesos(VentanaEnVivo):
    def __init__(self):
        super().__init__(380, 400, 2000)
        self._muestreo = MuestreoProcesos()
        self.por = "cpu"
        self.cabecera("Procesos")
        fila = QHBoxLayout()
        self.botones = {}
        for clave, texto in (("cpu", "Por CPU"), ("ram", "Por RAM")):
            boton = QPushButton(texto, objectName="opcion")
            boton.setCursor(Qt.CursorShape.PointingHandCursor)
            boton.clicked.connect(lambda _c, k=clave: self._ordenar(k))
            fila.addWidget(boton)
            self.botones[clave] = boton
        fila.addStretch(1)
        self.capas.addLayout(fila)
        self.grilla = QGridLayout()
        self.grilla.setVerticalSpacing(3)
        self.filas = [Fila(self.grilla, i, "") for i in range(5)]
        self.capas.addLayout(self.grilla)
        self.capas.addStretch(1)
        self.capas.addWidget(self.lbl_estado)
        self._ordenar("cpu", pedir=False)

    def _ordenar(self, por: str, pedir: bool = True) -> None:
        self.por = por
        for clave, boton in self.botones.items():
            marcar(boton, clave == por)
        if pedir:
            self._pedir()

    def leer(self) -> list[Proceso]:
        return self._muestreo.leer(5, self.por)

    def pintar(self, procesos: list[Proceso]) -> None:
        import psutil

        ram_total = psutil.virtual_memory().total / 2**20
        for fila, p in zip(self.filas, procesos + [None] * (5 - len(procesos))):
            visible = p is not None
            for w in (fila.nombre, fila.valor, fila.detalle, fila.barra):
                w.setVisible(visible)
            if not visible:
                continue
            fila.nombre.setText(p.nombre + (f"  ×{p.cuantos}" if p.cuantos > 1 else ""))
            ram = f"{p.ram_mb / 1024:.1f} GB".replace(".", ",") if p.ram_mb >= 1024 else f"{p.ram_mb:.0f} MB"
            if self.por == "cpu":
                fila.poner(f"{p.cpu:.0f} % CPU", f"RAM {ram}", p.cpu, 50, 80)
            else:
                fila.poner(ram, f"CPU {p.cpu:.0f} %", 100 * p.ram_mb / ram_total, 25, 50)


class VentanaModelo(VentanaEnVivo):
    """El modelo local (llama-server): si está cargado, a qué velocidad respondió y cuándo se apaga solo."""

    ESTADOS = {"listo": "Cargado y listo", "cargando": "Cargando el modelo…", "apagado": "Apagado (se enciende al usarlo)",
               "externo": "Encendido por otro programa"}

    def __init__(self, datos, encender, apagar):
        """datos() -> (cerebro local o None, cfg de cerebros.local); encender() y apagar() los da la HUD."""
        super().__init__(360, 330, 2000)
        self._datos = datos
        self.cabecera("Modelo local")
        self.lbl_modelo = QLabel(objectName="sisGrande")
        self.lbl_estado_modelo = QLabel(objectName="venDato")
        self.capas.addWidget(self.lbl_modelo)
        self.capas.addWidget(self.lbl_estado_modelo)
        self.capas.addWidget(linea())
        grilla = QGridLayout()
        grilla.setVerticalSpacing(3)
        self.velocidad = QLabel(objectName="sisValor")
        self.apagado = QLabel(objectName="sisValor")
        for i, (texto, etiqueta) in enumerate((("Velocidad", self.velocidad), ("Apagado automático", self.apagado))):
            grilla.addWidget(QLabel(texto, objectName="sisNombre"), i, 0)
            etiqueta.setAlignment(Qt.AlignmentFlag.AlignRight)
            grilla.addWidget(etiqueta, i, 1)
        self.vram = Fila(grilla, 1, "VRAM (toda la GPU)")
        self.capas.addLayout(grilla)
        botones = QHBoxLayout()
        self.btn_encender = QPushButton("Encender", objectName="accion")
        self.btn_encender.clicked.connect(lambda: (encender(), self.lbl_estado.setText("Encendiendo…")))
        self.btn_apagar = QPushButton("Apagar ahora", objectName="accion")
        self.btn_apagar.clicked.connect(lambda: (apagar(), self.lbl_estado.setText("Apagando…")))
        botones.addWidget(self.btn_encender)
        botones.addWidget(self.btn_apagar)
        botones.addStretch(1)
        self.capas.addLayout(botones)
        self.capas.addStretch(1)
        self.capas.addWidget(self.lbl_estado)

    def leer(self) -> EstadoModelo:
        cerebro, cfg = self._datos()
        return estado_modelo(cerebro, cfg)

    def pintar(self, e: EstadoModelo) -> None:
        self.lbl_modelo.setText(e.modelo)
        self.lbl_estado_modelo.setText(self.ESTADOS.get(e.estado, e.estado))
        tokens = f" · {e.tokens} tokens" if e.tokens else ""
        self.velocidad.setText(f"{e.velocidad:.0f} tok/s{tokens}" if e.velocidad else "— (aún no respondió)")
        self.velocidad.setToolTip("De la última respuesta del modelo local.")
        if e.apaga_en is not None:
            self.apagado.setText(f"en {e.apaga_en} s sin uso")
        else:
            self.apagado.setText("—" if e.estado != "externo" else "no (lo encendió otro programa)")
        g = e.gpu
        vram = 100 * g.vram_usada / g.vram_total if g and g.vram_usada is not None and g.vram_total else None
        self.vram.poner(f"{vram or 0:.0f} %", f"{_gb(g.vram_usada if g else None)} de {_gb(g.vram_total if g else None)} GB",
                        vram, 75, 92)
        self.btn_encender.setEnabled(e.estado == "apagado")
        self.btn_apagar.setEnabled(e.estado in ("listo", "cargando") and e.apaga_en is not None)
