"""Sistema visual del HUD. Un solo lugar para colores, tipografía y tiempos.

Idea central: el color dice QUIÉN piensa (verde local, azul Gemini, coral
Claude) y el anillo dice QUÉ pasa (cian escuchando, ámbar esperando tu
confirmación, rojo error). De un vistazo al orbe sabes ambas cosas."""
from pathlib import Path

from PyQt6.QtGui import QColor, QFont

CEREBRO = {
    "local": QColor("#34D399"),
    "gemini": QColor("#60A5FA"),
    "claude": QColor("#F0956A"),
}
NOMBRE_CEREBRO = {"local": "Local", "gemini": "Gemini", "claude": "Claude"}
ESCUCHA = QColor("#67E8F9")
ALERTA = QColor("#FBBF24")
ERROR = QColor("#F87171")
PAUSA = QColor("#6B7280")
# Personalidad en el orbe: el modo entibia o enfría un poco el color del cerebro; las reacciones destellan.
CALIDO = QColor("#FDBA74")  # modo Axi, saludo, empatía
FRIO = QColor("#A5B4FC")  # modo AXIOM
ALEGRE = QColor("#FDE68A")  # broma, más humor
CALMA = QColor("#5EEAD4")  # respirar en el break
CARINO = QColor("#F9A8D4")  # gusto anotado
# Ícono de permisos junto a "enviar" (glifos de Segoe MDL2): pregunta ámbar = consulta,
# rayo rojo = automático (actúa sin red), candado gris = restringido.
PERMISO = {
    "consulta": ("Consulta", ALERTA, ""),
    "automatico": ("Automático", ERROR, ""),
    "restringido": ("Restringido", QColor("#94A3B8"), ""),
}

FONDO = QColor(14, 16, 21, 242)
BORDE = QColor(255, 255, 255, 22)
TEXTO = "#E9EDF3"
TEXTO_2 = "#9AA3B2"
TEXTO_3 = "#5F6776"

# Menos de 300 ms en todo; cerrar más rápido que abrir (DISENO_HUD_ORBE.md de v1).
ABRIR_MS = 220
CERRAR_MS = 140

FASE_TEXTO = {
    "reposo": "En espera · 👏👏 para hablar",
    "escuchando": "Escuchando…",
    "transcribiendo": "Transcribiendo…",
    "pensando": "Pensando con {cerebro}…",
    "hablando": "Hablando…",
    "confirmando": "Esperando tu confirmación",
}


def color_cerebro(nombre: str) -> QColor:
    return CEREBRO.get(nombre, CEREBRO["claude"])


def rgba(color: QColor, alfa: float) -> str:
    return f"rgba({color.red()},{color.green()},{color.blue()},{alfa})"


def fuente(puntos: float = 10, peso: QFont.Weight = QFont.Weight.Normal) -> QFont:
    f = QFont("Segoe UI", -1, peso)
    f.setPointSizeF(puntos)
    return f


def iconos(puntos: float = 11) -> QFont:
    """Segoe MDL2 Assets viene con Windows 10: íconos nítidos sin archivos extra."""
    f = QFont("Segoe MDL2 Assets")
    f.setPointSizeF(puntos)
    return f


ICONO = {"mic": "", "enviar": "", "cerrar": "", "pausa": "", "play": ""}
ICONO["ajustes"] = ""  # engranaje
ICONO["detener"] = "\ue71a"  # cuadrado: cortar el pedido en curso

QSS = f"""
QWidget {{ color: {TEXTO}; font-family: 'Segoe UI'; font-size: 10pt; background: transparent; }}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ width: 6px; background: transparent; margin: 4px 0; }}
QScrollBar::handle:vertical {{ background: rgba(255,255,255,38); border-radius: 3px; min-height: 28px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical, QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ height: 0; background: none; }}
QLineEdit {{ border: none; font-size: 10.5pt; selection-background-color: rgba(103,232,249,90); }}
QLabel#marca {{ font-size: 11pt; font-weight: 600; letter-spacing: 1px; }}
QLabel#fase {{ color: {TEXTO_2}; font-size: 9pt; }}
QLabel#pie {{ color: {TEXTO_3}; font-size: 8.5pt; }}
QLabel#etiqueta {{ font-size: 8.5pt; font-weight: 600; }}
QLabel#chip {{ color: {TEXTO_2}; background: rgba(255,255,255,12); border-radius: 7px; padding: 2px 8px;
               font-family: 'Cascadia Mono', 'Consolas'; font-size: 8.5pt; }}
QLabel#chipError {{ color: #F87171; background: rgba(248,113,113,22); border-radius: 7px; padding: 2px 8px;
                    font-family: 'Cascadia Mono', 'Consolas'; font-size: 8.5pt; }}
QLabel#usuario {{ background: rgba(255,255,255,18); border-radius: 14px; border-top-right-radius: 4px; padding: 8px 12px; }}
QLabel#propuesta {{ color: {TEXTO_3}; font-style: italic; border: 1px dashed rgba(255,255,255,40); border-radius: 14px;
                    border-top-right-radius: 4px; padding: 8px 12px; }}
QLabel#propuesta:hover {{ color: {TEXTO_2}; border-color: rgba(255,255,255,90); }}
QLabel#adjunto {{ color: {TEXTO_2}; background: rgba(255,255,255,12); border-radius: 9px; padding: 5px 10px; font-size: 8.5pt; }}
QLabel#error {{ color: #F87171; font-size: 9pt; }}
QLabel#vacio {{ color: {TEXTO_3}; font-size: 10pt; }}
QLabel#pensando {{ color: {TEXTO_2}; font-size: 9pt; }}
QPushButton {{ border: none; }}
QPushButton#icono {{ color: {TEXTO_2}; border-radius: 14px; font-family: 'Segoe MDL2 Assets'; font-size: 10.5pt; }}
QPushButton#icono:hover {{ background: rgba(255,255,255,16); color: {TEXTO}; }}
QPushButton#icono:disabled {{ color: {TEXTO_3}; }}
QLabel#aviso {{ color: {TEXTO_2}; font-size: 8.5pt; }}
QPushButton#sugerencia {{ color: {TEXTO_2}; background: rgba(255,255,255,10); border: 1px solid rgba(255,255,255,18);
                          border-radius: 12px; padding: 6px 12px; text-align: left; }}
QPushButton#sugerencia:hover {{ color: {TEXTO}; background: rgba(255,255,255,18); }}
QFrame#entrada {{ background: rgba(255,255,255,12); border: 1px solid rgba(255,255,255,20); border-radius: 16px; }}
QFrame#segmentos {{ background: rgba(255,255,255,9); border-radius: 11px; }}
QFrame#confirmar {{ background: rgba(251,191,36,20); border: 1px solid rgba(251,191,36,70); border-radius: 12px; }}
QLabel#confirmarTitulo {{ color: #FBBF24; font-weight: 600; font-size: 9.5pt; }}
QLabel#confirmarDetalle {{ color: {TEXTO_2}; font-family: 'Cascadia Mono', 'Consolas'; font-size: 8.5pt; }}
QPushButton#si {{ background: #FBBF24; color: #1A1305; font-weight: 600; border-radius: 9px; padding: 6px 14px; }}
QPushButton#si:hover {{ background: #FCD34D; }}
QPushButton#no {{ color: {TEXTO}; background: rgba(255,255,255,14); border-radius: 9px; padding: 6px 14px; }}
QPushButton#no:hover {{ background: rgba(255,255,255,24); }}
QMenu {{ background: #1A1D24; color: {TEXTO}; border: 1px solid rgba(255,255,255,30); padding: 4px; }}
QMenu::item {{ padding: 7px 16px 7px 10px; border-radius: 6px; }}
QMenu::item:selected {{ background: rgba(255,255,255,18); }}
QMenu::icon {{ padding-left: 6px; }}
"""

# Ventana Configuración: ventana normal (con barra de Windows), mismos colores. Barra lateral, tarjetas por sección.
_ICONOS = (Path(__file__).parent / "iconos").as_posix()
QSS_AJUSTES = QSS + f"""
QWidget#ajustes {{ background: #0B0D12; }}
QFrame#lateral {{ background: #111319; border-right: 1px solid rgba(255,255,255,14); }}
QLabel#marcaAjustes {{ font-size: 13pt; font-weight: 700; letter-spacing: 3px; color: #67E8F9; padding-left: 8px; }}
QLabel#subMarca {{ color: {TEXTO_3}; font-size: 9pt; padding-left: 8px; }}
QListWidget#menu {{ border: none; outline: none; background: transparent; font-size: 10pt; }}
QListWidget#menu::item {{ color: {TEXTO_2}; padding: 0 10px; border-radius: 8px; margin: 1px 0; }}
QListWidget#menu::item:hover {{ background: rgba(255,255,255,10); color: {TEXTO}; }}
QListWidget#menu::item:selected {{ background: transparent; color: {TEXTO}; }}
QFrame#indicador {{ background: rgba(103,232,249,24); border: 1px solid rgba(103,232,249,46); border-radius: 8px; }}
QLabel#tituloPagina {{ font-size: 17pt; font-weight: 600; }}
QFrame#tarjeta {{ background: #14171E; border: 1px solid rgba(255,255,255,16); border-radius: 12px; }}
QFrame#fila {{ border: none; border-top: 1px solid rgba(255,255,255,10); }}
QFrame#filaPrimera {{ border: none; }}
QLabel#seccion {{ color: {TEXTO}; font-size: 11pt; font-weight: 600; padding: 2px 0 6px 0; }}
QLabel#etiquetaCampo {{ font-size: 10pt; }}
QLabel#ayuda {{ color: #8B94A5; font-size: 8.5pt; }}
QLabel#aviso {{ color: {TEXTO_2}; font-size: 9pt; }}
QFrame#pie {{ background: #111319; border-top: 1px solid rgba(255,255,255,14); }}
QLineEdit#campo, QComboBox, QAbstractSpinBox {{ background: #0E1016; border: 1px solid rgba(255,255,255,26);
    border-radius: 8px; padding: 6px 10px; min-height: 20px; font-size: 10pt; }}
QLineEdit#campo:hover, QComboBox:hover, QAbstractSpinBox:hover {{ border-color: rgba(255,255,255,48); }}
QLineEdit#campo:focus, QComboBox:focus, QAbstractSpinBox:focus {{ border-color: #67E8F9; }}
QLineEdit#campo:disabled, QComboBox:disabled, QAbstractSpinBox:disabled {{ color: {TEXTO_3}; border-color: rgba(255,255,255,12); }}
QLineEdit, QAbstractSpinBox, QTextEdit {{ selection-background-color: rgba(103,232,249,90); selection-color: {TEXTO}; }}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{ width: 0; border: none; }}
QComboBox {{ padding-right: 28px; }}
QComboBox::drop-down {{ border: none; width: 28px; }}
QComboBox::down-arrow {{ image: url({_ICONOS}/flecha.svg); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: #1A1D24; color: {TEXTO}; border: 1px solid rgba(255,255,255,30); padding: 4px;
    selection-background-color: rgba(103,232,249,50); outline: none; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid rgba(255,255,255,60); background: #0E1016; }}
QCheckBox::indicator:hover {{ border-color: #67E8F9; }}
QCheckBox::indicator:checked {{ background: #67E8F9; border-color: #67E8F9; image: url({_ICONOS}/check.svg); }}
QSlider::groove:horizontal {{ height: 4px; background: rgba(255,255,255,20); border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: #67E8F9; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #E9EDF3; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QProgressBar {{ background: rgba(255,255,255,10); border: none; border-radius: 4px; max-height: 8px; }}
QProgressBar::chunk {{ background: #34D399; border-radius: 4px; }}
QPushButton#accion {{ color: {TEXTO}; background: rgba(255,255,255,12); border: 1px solid rgba(255,255,255,18);
    border-radius: 8px; padding: 6px 14px; }}
QPushButton#accion:hover {{ background: rgba(255,255,255,22); }}
QPushButton#accion:pressed {{ background: rgba(255,255,255,8); }}
QPushButton#accion:disabled {{ color: {TEXTO_3}; }}
QPushButton#primario {{ background: #67E8F9; color: #0B0D11; font-weight: 600; border-radius: 8px; padding: 7px 22px; }}
QPushButton#primario:hover {{ background: #A5F3FC; }}
QPushButton#primario:pressed {{ background: #22D3EE; }}
QPushButton#enlace {{ color: #67E8F9; text-align: left; padding: 0; }}
QPushButton#enlace:hover {{ text-decoration: underline; }}
QTextEdit#registro {{ background: #0E1016; border: 1px solid rgba(255,255,255,24); border-radius: 10px; padding: 8px;
    font-family: 'Cascadia Mono', 'Consolas'; font-size: 8.5pt; }}
"""
