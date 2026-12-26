"""Ventana Configuración: todo lo editable de AXIOM en un lugar.

Guarda en config/ajustes.yaml (solo lo que difiere de axiom.yaml) y las claves
en .env. Al guardar, AXIOM aplica los cambios sin reiniciar (app.aplicar_ajustes);
plugins y bóveda, al reiniciar. Las pruebas de micrófono corren en otro proceso
(axiom.voz.prueba_mic) para ver los equipos recién conectados."""
import ctypes
import html
import json
import os
import sys
import threading
import time
from pathlib import Path

from dotenv import dotenv_values, set_key
from PyQt6.QtCore import QEasingCurve, QProcess, QProcessEnvironment, QPropertyAnimation, QSize, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QGridLayout,
                             QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QStackedWidget,
                             QAbstractSpinBox, QGraphicsOpacityEffect, QProgressBar, QPushButton, QScrollArea, QSlider, QSpinBox, QTabWidget,
                             QTextEdit, QVBoxLayout, QWidget)

from axiom import config, google_cuenta, modelos, rendimiento
from axiom.bitacora import entradas
from axiom.centinela import MODOS
from axiom.doctor import inicio_windows
from axiom.hud import estilo
from axiom.hud.acciones import ACCIONES
from axiom.hud.pastel import Pastel
from axiom.voz.habla import MOTORES as MOTORES_VOZ, VOCES_KOKORO

VOCES = ("es-CL-CatalinaNeural", "es-CL-LorenzoNeural", "es-MX-DaliaNeural", "es-MX-JorgeNeural",
         "es-AR-ElenaNeural", "es-AR-TomasNeural", "es-ES-ElviraNeural", "es-ES-AlvaroNeural")
MODELOS_GEMINI = ("gemini-3.1-flash-lite", "gemini-3-flash-preview")
WHISPER = {  # transcripción local; medido el 15/10 con voz tipo audífono Bluetooth
    "large-v3-turbo": ("en tu PC, 0,4 s", "Privado y rápido, en tu GPU. Con audífonos Bluetooth se equivoca bastante (17 % de palabras)."),
    "large-v3": ("en tu PC, 0,8 s", "El Whisper más grande: apenas mejor que turbo con Bluetooth (15 %). "
                                    "La primera vez descarga ~3 GB."),
    "medium": ("en tu PC, intermedio", "Más liviano; la primera vez descarga ~1,5 GB."),
    "small": ("en tu PC, liviano", "Para cuando la GPU está ocupada (ponlo con CPU). El menos preciso."),
}
GEMMA_AUDIO = {  # Gemma que escucha el audio con Transformers. El 12B (~24 GB en bf16) no cabe en 16 GB de VRAM.
    "google/gemma-4-E2B-it": "E2B",
    "google/gemma-4-E4B-it": "E4B",
}
MODELOS_LOCALES = {
    "qwen4": "Qwen4 35B · Basalt (por defecto)",
}
FUENTES = {"pc": "PC", "internet": "Internet", "musica": "Música", "clima": "Clima", "noticias": "Noticias",
           "indicadores": "Dólar y UF"}  # las de las tarjetas (hud/datos.py)
CEREBROS = ("local", "gemini", "claude")
ICONOS_PAGINA = {"General": "\ue713", "Personalidad": "\ue76e", "Voz": "\ue720", "Cerebros": "\ue950",
                 "Herramientas": "\ue90f", "Claves": "\ue8d7", "Registro": "\ue9d9"}  # Segoe MDL2 Assets
REINICIO = ("plugins", "memoria.")  # lo que solo cambia al reiniciar AXIOM
ACCESO_INICIO = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "AXIOM.lnk"

# ---------- controles: cada fábrica devuelve (widget, leer, poner) ----------


def _opciones(valores, editable=False, nombres=None):
    c = QComboBox()
    c.setEditable(editable)
    for v in valores:
        c.addItem((nombres or {}).get(v, str(v)), v)

    def poner(v):
        i = c.findData(v)
        if i < 0:
            c.addItem(str(v), v)
            i = c.count() - 1
        c.setCurrentIndex(i)

    return c, (lambda: c.currentText().strip()) if editable else c.currentData, poner


def _entero(minimo, maximo):
    s = QSpinBox()
    s.setRange(minimo, maximo)
    return s, s.value, lambda v: s.setValue(int(v))


def _barra(minimo, maximo):
    """Barra deslizante con su número al lado (la barra de humor, de 0 a 10)."""
    w = QWidget()
    fila = QHBoxLayout(w)
    fila.setContentsMargins(0, 0, 0, 0)
    barra = QSlider(Qt.Orientation.Horizontal)
    barra.setRange(minimo, maximo)
    barra.setPageStep(1)
    barra.setTickPosition(QSlider.TickPosition.TicksBelow)
    barra.setTickInterval(1)
    numero = QLabel(str(minimo))
    numero.setMinimumWidth(24)
    barra.valueChanged.connect(lambda v: numero.setText(str(v)))
    fila.addWidget(barra, 1)
    fila.addWidget(numero)
    return w, barra.value, lambda v: barra.setValue(int(v))


def _decimal(minimo, maximo, paso, decimales=2):
    s = QDoubleSpinBox()
    s.setRange(minimo, maximo)
    s.setSingleStep(paso)
    s.setDecimals(decimales)
    return s, lambda: round(s.value(), decimales), lambda v: s.setValue(float(v))


def _si_no(si=True, no=False):
    c = QCheckBox()
    return c, lambda: si if c.isChecked() else no, lambda v: c.setChecked(v == si)


def _texto(secreto=False):
    e = QLineEdit(objectName="campo")
    if secreto:
        e.setEchoMode(QLineEdit.EchoMode.Password)
    return e, lambda: e.text().strip(), lambda v: e.setText("" if v is None else str(v))


def _carpeta():
    w = QWidget()
    fila = QHBoxLayout(w)
    fila.setContentsMargins(0, 0, 0, 0)
    e, leer, poner = _texto()
    b = QPushButton("Elegir…", objectName="accion")
    b.clicked.connect(lambda: (d := QFileDialog.getExistingDirectory(w, "Elegir carpeta", e.text())) and e.setText(d))
    fila.addWidget(e, 1)
    fila.addWidget(b)
    return w, leer, poner


def _varios(valores, todos=None, nombres=None):
    """Casillas; leer() da la lista marcada en el orden de valores, o `todos` si están todas."""
    w = QWidget()
    grilla = QGridLayout(w)
    grilla.setContentsMargins(0, 0, 0, 0)
    casillas = {}
    for n, v in enumerate(valores):
        casillas[v] = QCheckBox((nombres or {}).get(v, v))
        grilla.addWidget(casillas[v], n // 4, n % 4)  # 4 por fila: 8 plugins no caben en una

    previo = []

    def leer():
        marcados = [v for v, c in casillas.items() if c.isChecked()]
        if todos is not None and len(marcados) == len(casillas):
            return todos
        # Respeta el orden que ya tenía (en respaldo importa); los nuevos van al final.
        return sorted(marcados, key=lambda v: previo.index(v) if v in previo else len(previo) + valores.index(v))

    def poner(v):
        previo[:] = v if isinstance(v, list) else []
        for nombre, c in casillas.items():
            c.setChecked(v == todos or nombre in (v or []))

    return w, leer, poner


def _clave(url):
    w = QWidget()
    fila = QHBoxLayout(w)
    fila.setContentsMargins(0, 0, 0, 0)
    e, leer, poner = _texto(secreto=True)
    ver = QPushButton("Ver", objectName="accion", checkable=True)
    ver.toggled.connect(lambda si: e.setEchoMode(QLineEdit.EchoMode.Normal if si else QLineEdit.EchoMode.Password))
    fila.addWidget(e, 1)
    fila.addWidget(ver)
    if url:
        obtener = QPushButton("Obtener ↗", objectName="accion")
        obtener.setToolTip(url)
        obtener.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        fila.addWidget(obtener)
    return w, leer, poner


# ---------- qué se puede editar ----------
# (ruta en la config, etiqueta, fábrica, ayuda). Las rutas en MAYÚSCULAS van a .env.

def _secciones(raiz: Path) -> list:
    plugins = sorted(p.stem if p.is_file() else p.name for p in (raiz / "plugins").iterdir()
                     if not p.name.startswith("_") and (p.suffix == ".py" or (p / "__init__.py").exists()))
    ini = raiz / "config" / "llama-axiom.ini"
    modelos_locales = [l.strip()[1:-1] for l in ini.read_text(encoding="utf-8").splitlines()
                       if l.strip().startswith("[") and l.strip().endswith("]")] if ini.exists() else []
    nombres = estilo.NOMBRE_CEREBRO
    return [
        ("General", [
            ("Cerebros", None),
            ("cerebro", "Cerebro al arrancar", lambda: _opciones(CEREBROS, nombres=nombres), ""),
            ("respaldo", "Si falla, probar con", lambda: _varios(("gemini", "claude", "local"), nombres=nombres),
             "En este orden. El local no necesita internet."),
            ("Permisos", None),
            ("permisos", "Antes de una acción que cambia algo (borrar, escribir, comandos, clics, enviar)",
             lambda: _opciones(tuple(MODOS), nombres=MODOS),
             "Consulta: te pregunta cada vez. Automático: lo hace sin preguntar. Restringido: nunca lo hace "
             "(solo mira, lee, abre y busca). Formatear discos o tocar el arranque de Windows queda bloqueado en "
             "todos los modos. También se cambia desde la bandeja > Permisos."),
            ("Claude Code y modo centinela", None),
            ("claude_code.avisar", "Avisarme por Telegram cuando Claude Code termina, pide permiso o falla",
             lambda: _opciones(("auto", "siempre", "nunca"), nombres={
                 "auto": "Auto · si estoy lejos, en modo centinela o si lo pedí por Telegram",
                 "siempre": "Siempre", "nunca": "Nunca"}),
             "Frente al PC sale una burbuja junto al orbe. Para que AXIOM vea a Claude Code hay que instalar sus "
             "ganchos una vez: python -m axiom.claude_code instalar (valen para las sesiones que abras después)."),
            ("claude_code.ausente_min", "Estoy lejos del PC tras (minutos sin tocar teclado ni mouse)", lambda: _entero(1, 120), ""),
            ("avisos.capturas", "Mandar una captura de pantalla con cada aviso", _si_no,
             "Con una frase de AXIOM y el detalle. Como mucho una cada 15 s; con el PC bloqueado llega solo el texto."),
            ("modo_centinela.panel_s", "Actualizar el panel del modo centinela cada (segundos)", lambda: _entero(10, 600),
             "El panel se edita sin sonar. Modo centinela: «me voy», /centinela en Telegram o bandeja > Modo centinela."),
            ("modo_centinela.resumen_min", "Además, un panel nuevo que suena cada (minutos; 0 = nunca)", lambda: _entero(0, 240), ""),
            ("Orbe", None),
            ("hud.orbe", "Estilo", lambda: _opciones(("particulas", "clasico"), nombres={
                "particulas": "Partículas · enjambre animado", "clasico": "Clásico · esfera de vidrio"}), ""),
            ("hud.ventanas_por_contexto", "Mostrar ventanas según lo que preguntes", _si_no,
             "Si preguntas por el clima, tu agenda, tus correos o el PC, su ventana aparece junto con la respuesta. "
             "Igual puedes pedirlas («muéstrame el clima») y cerrarlas con un clic y Esc."),
            ("hud.atajo_escuchar", "Atajo para que te escuche", _texto,
             "Por defecto ctrl+space. Funciona con el chat abierto o el orbe flotando; con el orbe oculto se suelta. "
             "Ojo: en VS Code y otros editores Ctrl+Espacio es el autocompletado; si te molesta, usa ctrl+alt+space. "
             "Vacío = sin atajo. F9 sigue funcionando igual."),
            ("hud.atajo_leer", "Atajo para leer en voz alta lo seleccionado", _texto,
             "Por defecto ctrl+alt+l. Selecciona texto en cualquier programa y apriétalo: AXIOM lo lee sin pasarlo "
             "al cerebro y lo deja en gris en el chat (tócalo para convertirlo en pedido). Otra vez = callar. "
             "Vacío = sin atajo."),
            ("hud.atajo_dictar", "Atajo para dictar donde está el cursor", _texto,
             "Por defecto ctrl+alt+d. Apriétalo y habla: lo que digas se escribe en la ventana donde tienes el cursor "
             "(Word, VS Code, WhatsApp, el navegador), sin pasar por el cerebro. También: «Axi, dicta». Vacío = sin atajo."),
            ("portapapeles.historial", "Recordar mis últimas copias (para «resume lo que copié»)", _si_no,
             "Las últimas 25, solo en memoria (no se guardan en disco). Lo que copian los gestores de contraseñas no entra "
             "y las claves se ocultan antes de mandarlas al cerebro. Se aplica al reiniciar AXIOM."),
            ("hud.particulas", "Cantidad de partículas", lambda: _entero(200, 1500),
             "600 se ve fluido y usa menos del 1 % del CPU. Más partículas = más denso y más CPU."),
            ("hud.widgets", "Tarjetas de información al preguntar (clima, hora, PC, internet, dólar, música, noticias)", _si_no,
             "Aparecen solas junto al orbe cuando preguntas algo relacionado y se van a los 12 s."),
            ("hud.ciudad", "Ciudad del clima", _texto, "Se aplica al reiniciar AXIOM."),
            ("hud.acciones", "Botones rápidos del chat", lambda: _varios(list(ACCIONES), nombres={k: a.titulo for k, a in ACCIONES.items()}),
             "Aparecen sobre el cuadro de escribir y hacen su acción al instante, sin pasar por el cerebro. "
             "Lo que cambia cosas igual respeta tus permisos."),
            ("Rendimiento", None),
            ("_rendimiento", "Cuánto gasta cada fuente desde que abriste AXIOM (la más cara arriba)", "rendimiento",
             "«ms c/u» = lo que tarda cada lectura; «CPU» = lo que usa AXIOM en ella (lo que gasta un programa "
             "externo como nvidia-smi entra en el tiempo, no en la CPU). PC, internet y música se leen solo con las "
             "tarjetas a la vista; las ventanas del sistema, solo abiertas."),
            ("hud.fuentes_apagadas", "Fuentes apagadas (nunca se leen)", lambda: _varios(tuple(FUENTES), nombres=FUENTES),
             "Su tarjeta queda sin datos. Clima, noticias y dólar se guardan en disco: al abrir sin red igual hay datos."),
            ("hud.pausar_en_ahorro", "En modo ahorro de Windows, no leer nada solo", _si_no,
             "Con el ahorro de batería o el plan de energía «Economizador» las tarjetas y las ventanas del sistema "
             "solo leen lo que preguntas o lo que hay al abrirlas."),
            ("gpu.liberar_tras_s", "Regla de la VRAM: soltar cada modelo tras (segundos sin usarlo)",
             lambda: _entero(0, 3600),
             "Todo modelo en la GPU (cerebro local, Whisper, Gemma, la voz Qwen/Kokoro, MiniCPM de las cámaras) se "
             "libera al terminar de usarlo: nada queda cargado en reposo. Este plazo deja seguir conversando sin "
             "recargar (cuesta 10-40 s). 0 = al instante. ComfyUI suelta al terminar cada trabajo."),
            ("Habla", None),
            ("habla.activa", "Responder en voz alta", _si_no, ""),
            ("habla.motor", "Motor de voz", lambda: _opciones(MOTORES_VOZ, nombres={
                "edge": "Edge · online, voz chilena (1-3 s por frase)",
                "kokoro": "Kokoro · en tu GPU, sin internet (0,2 s por frase)",
                "qwen": "Qwen-TTS (faster) · en tu GPU, clona una voz (1,2 s por frase)"}),
             "Si el elegido falla, habla el siguiente: con Qwen, Kokoro en la GPU (queda cargado al lado); después "
             "Kokoro por la CPU, Edge y la voz de Windows. Kokoro y Qwen "
             "sueltan la GPU cuando AXIOM usa ComfyUI o entras en modo gamer (mientras tanto, Kokoro por la CPU). "
             "La voz de Qwen sale de data/voz/referencia.wav: reemplázalo por cualquier audio limpio de 5-15 s (y su "
             "texto en referencia.txt) para clonar otra voz."),
            ("habla.voz_edge", "Voz de Edge", lambda: _opciones(VOCES, editable=True), "Sin internet usa la voz de Windows."),
            ("habla.voz_kokoro", "Voz de Kokoro", lambda: _opciones(VOCES_KOKORO, nombres={
                "em_alex": "Alex (hombre)", "ef_dora": "Dora (mujer)", "em_santa": "Santa (hombre, grave)"}),
             "Español neutro (Kokoro no trae acento chileno). Kokoro no cambia el tono, solo la velocidad."),
            ("habla.velocidad_pct", "Velocidad (%)", lambda: _entero(-50, 100), "Más alto = habla más rápido."),
            ("habla.tono_hz", "Tono (Hz)", lambda: _entero(-50, 50), "Más alto = voz más aguda."),
            ("habla.volumen_pct", "Volumen (%)", lambda: _entero(-50, 50), "Sube o baja lo que suena, sin tocar el del equipo."),
            ("Cámaras", None),
            ("camaras.vision", "Quién mira las cámaras", lambda: _opciones(("minicpm", "gemini"), nombres={
                "minicpm": "MiniCPM-o 4.5 · en tu GPU, la imagen no sale del PC",
                "gemini": "Gemini · online"}),
             "MiniCPM carga al primer uso y suelta su VRAM (~6,5 GB) tras 1 minuto sin preguntas. Con ComfyUI abierto "
             "mira Gemini (y lo dice). Las cámaras IP se agregan en config/ajustes.yaml (camaras.ip, ver axiom.yaml)."),
        ]),
        ("Personalidad", [
            ("Modo", None),
            ("personalidad.modo", "Modo activo", lambda: _opciones(("axi", "axiom"), nombres={
                "axi": "Axi · relajado, cálido y bromista (recreación, navegar)",
                "axiom": "AXIOM · asertivo y enfocado (trabajo, concentración)"}),
             "También cambia al llamarlo: «Axi, …» lo pone relajado y «AXIOM, …» enfocado. O di «modo Axi» / «modo AXIOM»."),
            ("Barra de humor", None),
            ("personalidad.humor_axi", "Humor de Axi", lambda: _barra(0, 10),
             "0 = sin bromas, 10 = muy bromista. Por voz: «más humor», «menos bromas», «sin bromas», «humor en 8»."),
            ("personalidad.humor_axiom", "Humor de AXIOM", lambda: _barra(0, 10), "Por voz cambias el humor del modo activo."),
            ("Orbe", None),
            ("hud.reacciones", "El orbe se mueve según el modo y reacciona al tono", _si_no,
             "Axi lo mueve suelto y cálido; AXIOM, quieto y frío. Reacciona al saludo, al break, a tus gustos, a "
             "las bromas y a los errores. El color sigue siendo el del cerebro."),
            ("hud.intensidad_reacciones", "Intensidad de las reacciones", lambda: _barra(0, 10),
             "0 = apagadas, 6 = sutil, 10 = notoria. En modo AXIOM van a la mitad para no distraer."),
            ("Voz de cada modo", None),
            ("personalidad.voz_axi.velocidad_pct", "Axi: velocidad extra (%)", lambda: _entero(-30, 30),
             "Se suma a la velocidad y el tono de la pestaña General."),
            ("personalidad.voz_axi.tono_hz", "Axi: tono extra (Hz)", lambda: _entero(-20, 20), ""),
            ("personalidad.voz_axiom.velocidad_pct", "AXIOM: velocidad extra (%)", lambda: _entero(-30, 30), ""),
            ("personalidad.voz_axiom.tono_hz", "AXIOM: tono extra (Hz)", lambda: _entero(-20, 20), ""),
            ("Bienestar", None),
            ("personalidad.saludo_manana", "Saludarme en la mañana", _si_no,
             "La primera vez que usas el PC entre las 5 y las 12, con el día y una frase de ánimo."),
            ("personalidad.pausa_cada_min", "Proponer un break tras (minutos de uso seguido)", lambda: _entero(0, 480),
             "0 = nunca. Suena una campanita y te avisa. Si dejas el PC 10 minutos, eso cuenta como pausa y el "
             "conteo vuelve a cero. Las frases propias están en config/frases.yaml."),
        ]),
        ("Voz", [
            ("Micrófono", None),
            ("voz.microfono", "Micrófono", "microfono", ""),
            ("Palmadas", None),
            ("voz.palmadas.pico_min", "Fuerza mínima", lambda: _decimal(0.02, 1.0, 0.01),
             "Más bajo = basta una palmada más suave. Usa «Calibrar palmadas»."),
            ("voz.palmadas.sobre_ruido", "Sobre el ruido (veces)", lambda: _decimal(1, 30, 0.5, 1), ""),
            ("voz.palmadas.agudos_min", "Agudos mínimos", lambda: _decimal(0, 1, 0.05),
             "Súbelo si la música o la tele lo disparan."),
            ("voz.palmadas.intervalo_max", "Pausa máxima entre palmadas (s)", lambda: _decimal(0.3, 1.5, 0.05), ""),
            ("Grabación", None),
            ("voz.grabacion.espera_max", "Segundos para empezar a hablar", lambda: _decimal(1, 15, 0.5, 1), ""),
            ("voz.grabacion.silencio_fin", "Silencio que cierra el pedido (s)", lambda: _decimal(0.3, 3, 0.1, 1),
             "Súbelo si te corta cuando haces una pausa."),
            ("voz.grabacion.duracion_max", "Duración máxima (s)", lambda: _entero(5, 60), ""),
            ("voz.grabacion.vad", "Filtro de voz (0 suave, 3 estricto)", lambda: _entero(0, 3), ""),
            ("Transcripción", None),
            ("voz.stt.motor", "Quién transcribe tu voz", "transcripcion",
             "Con audífonos Bluetooth el audio llega como de teléfono: medido, Whisper turbo erró 17 % de las palabras, "
             "large-v3 15 % y Gemini 5 %. Con un micrófono con cable o USB, Whisper anda bien y es privado. "
             "Si Gemini falla, transcribe el último Whisper que elegiste. "
             "Gemma 4 puede escuchar el audio (en tu GPU) o corregir el texto de Whisper (con el modelo local encendido)."),
            ("voz.stt.dispositivo", "Whisper corre en", lambda: _opciones(("cuda", "cpu"), nombres={"cuda": "GPU (cuda)", "cpu": "CPU"}), ""),
            ("voz.stt.computo", "Precisión de Whisper", lambda: _opciones(("int8_float16", "float16", "int8")),
             "GPU: int8_float16 o float16. CPU: int8."),
        ]),
        ("Cerebros", [
            ("Uso de los últimos 30 días", None),
            ("_uso_cerebros", "Pedidos por cerebro", "uso_cerebros", ""),
            ("Local (llama.cpp)", None),
            ("cerebros.local.modelo", "Modelo", lambda: _opciones(modelos_locales or ["qwen4"], nombres=MODELOS_LOCALES),
             "35B: hace bien lo que pides, pero ocupa ~14 GB de VRAM (choca con ComfyUI) y tarda ~1 min en cargar. "
             "4B: rápido y liviano, pero a veces dice que hizo algo sin hacerlo."),
            ("cerebros.local.plugins", "Herramientas", lambda: _varios(plugins),
             "Un modelo chico decide mejor con pocas: sistema y archivos."),
            ("cerebros.local.max_tokens", "Largo máximo de respuesta", lambda: _entero(128, 8192), ""),
            ("cerebros.local.extra_body.temperature", "Temperatura", lambda: _decimal(0, 1.5, 0.05),
             "Más baja = más estable al usar herramientas."),
            ("Gemini", None),
            ("cerebros.gemini.modelo", "Modelo (los de tu clave que sirven como cerebro)", "modelo_gemini",
             "Recomendado: gemini-3.1-flash-lite. Si el elegido se queda sin cuota, AXIOM sigue con flash-lite."),
            ("_uso_gemini", "Tus pedidos a Gemini por modelo", "uso_gemini", ""),
            ("_otros_google", "Otros modelos de tu clave (no sirven como cerebro de AXIOM)", "otros_google", ""),
            ("Claude", None),
            ("cerebros.claude.modelo", "Modelo", "modelo_claude", ""),
            ("_uso_claude", "Tus pedidos a Claude por modelo", "uso_claude", ""),
            ("cerebros.claude.directorio", "Carpeta de trabajo", _carpeta, ""),
            ("cerebros.claude.max_turnos", "Pasos máximos por pedido", lambda: _entero(1, 100), ""),
        ]),
        ("Herramientas", [
            ("Plugins", None),
            ("plugins", "Activos", lambda: _varios(plugins, todos="*"), "Se aplica al reiniciar AXIOM."),
            ("Pantalla y navegador", None),
            ("ajustes_plugins.AXIOM_VISION_MODELO", "Modelo de visión", lambda: _opciones(MODELOS_GEMINI, editable=True),
             "Ubica botones en la pantalla. Con Gemini la captura sale del PC."),
            ("ajustes_plugins.AXIOM_NAVEGADOR_MODELO", "Modelo que maneja Chrome", lambda: _opciones(MODELOS_GEMINI, editable=True), ""),
            ("ajustes_plugins.AXIOM_NAVEGADOR_OCULTO", "Chrome invisible al navegar", lambda: _si_no("1", "0"), ""),
            ("Carpetas", None),
            ("carpetas.raiz", "Carpeta de AXIOM", _carpeta,
             "Aquí guarda lo que hace para ti: Capturas, Telegram (Recibidos y Enviados), Cámara, Reuniones y Respaldos. "
             "Se aplica al reiniciar AXIOM; lo que ya estaba en la carpeta anterior no se mueve solo."),
            ("carpetas.telegram_enviados_dias", "Borrar la copia de lo enviado a Telegram tras (días)", lambda: _entero(1, 365),
             "Telegram/Enviados es un respaldo temporal de lo que AXIOM te mandó al celular."),
            ("carpetas.camara_dias", "Borrar las fotos de la cámara tras (días)", lambda: _entero(1, 365),
             "Las fotos que miró AXIOM con la cámara web (Cámara)."),
            ("Memoria", None),
            ("memoria.boveda", "Bóveda de Obsidian", _carpeta, "Se aplica al reiniciar AXIOM."),
            ("memoria.carpeta", "Carpeta de AXIOM en la bóveda", _texto, ""),
            ("memoria.diario", "Escribir diario de conversaciones", _si_no, ""),
        ]),
        ("Claves", [
            ("Cerebros", None),
            ("GEMINI_API_KEY", "Gemini", lambda: _clave("https://aistudio.google.com/apikey"),
             "Gratis con cuota diaria. Sirve para Gemini, navegar y ver la pantalla."),
            ("ANTHROPIC_API_KEY", "Anthropic (Claude)", lambda: _clave("https://console.anthropic.com/settings/keys"),
             "Déjala VACÍA: Claude usa tu suscripción de Claude Code. Con clave, cobra aparte por uso."),
            ("Telegram", None),
            ("TELEGRAM_BOT_TOKEN", "Token del bot", lambda: _clave("https://t.me/BotFather"), "Crea un bot con /newbot."),
            ("TELEGRAM_ALLOWED_CHAT_ID", "Tu chat_id", _texto, "Escríbele al bot: te responde tu chat_id."),
            ("Google (Gmail y Calendario)", None),
            ("GOOGLE_CLIENT_ID", "ID de cliente OAuth", _texto,
             "Credencial de tipo «App de escritorio». Termina en .apps.googleusercontent.com."),
            ("GOOGLE_CLIENT_SECRET", "Secreto del cliente", lambda: _clave("https://console.cloud.google.com/apis/credentials"),
             "Empieza con GOCSPX-. Está junto al ID en Google Cloud > Credenciales, o usa «Elegir JSON…» con el archivo descargado."),
            ("_google", "Conexión", "google",
             "AXIOM puede leer tu Gmail (no enviar ni borrar) y ver, crear, mover y borrar eventos de tu calendario. "
             "Crear, mover y borrar respetan tus permisos de la pestaña General."),
            ("Correo por IMAP (alternativa a Gmail)", None),
            ("EMAIL_ADDRESS", "Correo", _texto, ""),
            ("EMAIL_PASSWORD", "Contraseña de aplicación", lambda: _clave("https://myaccount.google.com/apppasswords"),
             "No es tu contraseña normal: Google genera una para apps."),
            ("EMAIL_IMAP_HOST", "Servidor IMAP", _texto, ""),
            ("EMAIL_SMTP_HOST", "Servidor SMTP", _texto, ""),
            ("GitHub", None),
            ("GITHUB_TOKEN", "Token", lambda: _clave("https://github.com/settings/tokens"), "Opcional: más cuota."),
        ]),
    ]


class VentanaAjustes(QWidget):
    guardado = pyqtSignal()
    lista_google = pyqtSignal(list)  # llega desde un hilo: Qt la entrega en el hilo de la ventana

    def __init__(self, raiz: Path):
        super().__init__(None, Qt.WindowType.Window)
        self.raiz = raiz
        self._cache_modelos = raiz / "data" / "modelos_gemini.json"
        self.setObjectName("ajustes")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(estilo.QSS_AJUSTES)
        self.setWindowTitle("AXIOM · Configuración")
        self.resize(940, 740)
        self.setMinimumSize(760, 520)
        self._campos: dict[str, tuple] = {}  # ruta -> (leer, poner)
        self._proceso: QProcess | None = None

        # Barra lateral con las páginas a la izquierda; cada sección de una página es una tarjeta.
        raiz_layout = QVBoxLayout(self)
        raiz_layout.setContentsMargins(0, 0, 0, 0)
        raiz_layout.setSpacing(0)
        centro = QHBoxLayout()
        centro.setSpacing(0)
        lateral = QFrame(objectName="lateral")
        lateral.setFixedWidth(208)
        lv = QVBoxLayout(lateral)
        lv.setContentsMargins(14, 20, 14, 14)
        lv.setSpacing(2)
        marca = QLabel("AXIOM", objectName="marcaAjustes")
        lv.addWidget(marca)
        lv.addWidget(QLabel("Configuración", objectName="subMarca"))
        lv.addSpacing(16)
        self.paginas = QStackedWidget()
        self._menu = QListWidget(objectName="menu")
        self._menu.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._menu.setIconSize(QSize(18, 18))
        self._menu.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        lv.addWidget(self._menu, 1)
        paginas = [(titulo, self._pestana(titulo, filas)) for titulo, filas in _secciones(raiz)]
        paginas.append(("Registro", self._pagina("Registro", self._pestana_registro())))
        for titulo, pagina in paginas:
            item = QListWidgetItem(_glifo(ICONOS_PAGINA.get(titulo, "")), titulo)
            item.setSizeHint(QSize(0, 38))
            self._menu.addItem(item)
            self.paginas.addWidget(pagina)
        indice_registro = len(paginas) - 1
        self._indicador = QFrame(self._menu.viewport(), objectName="indicador")
        self._indicador.lower()
        self._menu.currentRowChanged.connect(self._ir_a)
        # El registro se actualiza solo mientras lo miras.
        self._menu.currentRowChanged.connect(lambda i: (self._mostrar_registro(), self._reloj_registro.start())
                                             if i == indice_registro else self._reloj_registro.stop())
        self._menu.setCurrentRow(0)
        centro.addWidget(lateral)
        centro.addWidget(self.paginas, 1)
        raiz_layout.addLayout(centro, 1)

        barra = QFrame(objectName="pie")
        pie = QHBoxLayout(barra)
        pie.setContentsMargins(22, 12, 22, 12)
        self.inicio = QCheckBox("Arrancar AXIOM con Windows")
        pie.addWidget(self.inicio)
        pie.addStretch(1)
        self.estado = QLabel("", objectName="aviso")
        pie.addWidget(self.estado)
        cancelar = QPushButton("Cerrar", objectName="accion")
        cancelar.clicked.connect(self.close)
        guardar = QPushButton("Guardar", objectName="primario")
        guardar.clicked.connect(self._guardar)
        pie.addWidget(cancelar)
        pie.addWidget(guardar)
        raiz_layout.addWidget(barra)

    # ---------- movimiento ----------
    # Un solo gesto: el indicador cian se desliza hasta la página elegida y la página aparece con un fundido corto.
    # Con las animaciones de Windows apagadas (Accesibilidad > Efectos visuales) todo cambia al instante.

    def _ir_a(self, fila: int) -> None:
        self.paginas.setCurrentIndex(fila)
        destino = self._menu.visualItemRect(self._menu.item(fila))
        if not _animar():
            self._indicador.setGeometry(destino)
            self._indicador.show()
            return
        if not self._indicador.isVisible():
            self._indicador.setGeometry(destino)
            self._indicador.show()
        desliza = QPropertyAnimation(self._indicador, b"geometry", self)
        desliza.setDuration(240)
        desliza.setEasingCurve(QEasingCurve.Type.OutCubic)
        desliza.setEndValue(destino)
        desliza.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
        pagina = self.paginas.currentWidget()
        efecto = QGraphicsOpacityEffect(pagina)
        pagina.setGraphicsEffect(efecto)
        aparece = QPropertyAnimation(efecto, b"opacity", self)
        aparece.setDuration(180)
        aparece.setStartValue(0.35)
        aparece.setEndValue(1.0)
        aparece.setEasingCurve(QEasingCurve.Type.OutCubic)
        aparece.finished.connect(lambda: pagina.setGraphicsEffect(None))  # sin efecto el texto se dibuja nítido
        aparece.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def showEvent(self, e) -> None:
        super().showEvent(e)
        fila = max(self._menu.currentRow(), 0)
        self._indicador.setGeometry(self._menu.visualItemRect(self._menu.item(fila)))
        self._indicador.show()

    # ---------- construcción ----------

    def _pagina(self, titulo: str, cuerpo: QWidget) -> QWidget:
        """Una página: su título grande arriba y el contenido debajo."""
        pagina = QWidget()
        v = QVBoxLayout(pagina)
        v.setContentsMargins(28, 22, 16, 0)
        v.setSpacing(12)
        v.addWidget(QLabel(titulo, objectName="tituloPagina"))
        v.addWidget(cuerpo, 1)
        return pagina

    def _pestana(self, titulo: str, filas) -> QWidget:
        cuerpo = QWidget()
        columna = QVBoxLayout(cuerpo)
        columna.setContentsMargins(0, 0, 12, 18)
        columna.setSpacing(14)
        tarjeta = filas_tarjeta = None
        for fila in filas:
            if fila[1] is None or tarjeta is None:  # cada sección va en su tarjeta
                tarjeta = QFrame(objectName="tarjeta")
                filas_tarjeta = QVBoxLayout(tarjeta)
                filas_tarjeta.setContentsMargins(18, 14, 18, 8)
                filas_tarjeta.setSpacing(0)
                columna.addWidget(tarjeta)
                if fila[1] is None:
                    filas_tarjeta.addWidget(QLabel(fila[0], objectName="seccion"))
                    continue
            ruta, etiqueta, fabrica, ayuda = fila
            # Un texto = control propio de esta ventana (_w_microfono, _w_modelo_gemini...); si no, una fábrica.
            widget, leer, poner = getattr(self, "_w_" + fabrica)() if isinstance(fabrica, str) else fabrica()
            self._campos[ruta] = (leer, poner)
            filas_tarjeta.addWidget(self._fila(etiqueta, widget, ayuda, primera=filas_tarjeta.count() <= 1))
        columna.addStretch(1)
        desplazar = QScrollArea()
        desplazar.setWidgetResizable(True)
        desplazar.setWidget(cuerpo)
        desplazar.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        return self._pagina(titulo, desplazar)

    @staticmethod
    def _fila(etiqueta: str, widget: QWidget, ayuda: str, primera: bool) -> QWidget:
        """Etiqueta y ayuda a la izquierda; un control corto (número, lista, casilla) a la derecha. Los controles
        anchos (casillas en grilla, claves, micrófono, gráficos) van debajo, a todo el ancho."""
        fila = QFrame(objectName="fila" if not primera else "filaPrimera")
        textos = QVBoxLayout()
        textos.setSpacing(2)
        if etiqueta:
            nombre = QLabel(etiqueta, objectName="etiquetaCampo")
            nombre.setWordWrap(True)
            textos.addWidget(nombre)
        if ayuda:
            texto = QLabel(ayuda, objectName="ayuda")
            texto.setWordWrap(True)
            textos.addWidget(texto)
        if isinstance(widget, QCheckBox):
            widget.setText("")
        corto = isinstance(widget, (QAbstractSpinBox, QComboBox, QCheckBox))
        if corto:
            h = QHBoxLayout(fila)
            h.setContentsMargins(0, 11, 0, 11)
            h.setSpacing(20)
            h.addLayout(textos, 1)
            if isinstance(widget, QCheckBox):
                h.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignRight)
            else:
                widget.setFixedWidth(340 if isinstance(widget, QComboBox) else 130)
                h.addWidget(widget, 0, Qt.AlignmentFlag.AlignTop)
        else:
            v = QVBoxLayout(fila)
            v.setContentsMargins(0, 11, 0, 11)
            v.setSpacing(8)
            v.addLayout(textos)
            v.addWidget(widget)
        return fila

    def _pestana_registro(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 10, 4, 4)
        v.setSpacing(8)
        fila = QHBoxLayout()
        self.solo_errores = QCheckBox("Solo errores")
        self.solo_errores.toggled.connect(self._mostrar_registro)
        fila.addWidget(self.solo_errores)
        fila.addStretch(1)
        for texto, accion in (("Actualizar", self._mostrar_registro), ("Copiar", self._copiar_registro),
                              ("Abrir carpeta", lambda: os.startfile(self.raiz / "logs"))):
            b = QPushButton(texto, objectName="accion")
            b.clicked.connect(accion)
            fila.addWidget(b)
        v.addLayout(fila)
        self.texto_registro = QTextEdit(objectName="registro")
        self.texto_registro.setReadOnly(True)
        v.addWidget(self.texto_registro, 1)
        ayuda = QLabel("Archivo: logs/registro.log. Si algo falla, dile a Claude «revisa el registro de AXIOM» "
                       "o toca Copiar y pégaselo.", objectName="ayuda")
        ayuda.setWordWrap(True)
        v.addWidget(ayuda)
        self._reloj_registro = QTimer(self, interval=2000, timeout=self._mostrar_registro)
        self._registro_visto = None
        return w

    def _entradas_registro(self) -> list[tuple[bool, str]]:
        ruta = self.raiz / "logs" / "registro.log"
        if not ruta.exists():
            return []
        with open(ruta, "rb") as f:
            f.seek(max(0, ruta.stat().st_size - 300_000))  # basta con lo último
            texto = f.read().decode("utf-8", errors="replace")
        todas = entradas(texto)
        return [e for e in todas if e[0] or not self.solo_errores.isChecked()][-400:]

    def _mostrar_registro(self) -> None:
        mostradas = self._entradas_registro()
        if mostradas == self._registro_visto:
            return  # sin cambios: no mover el scroll
        self._registro_visto = mostradas
        barra = self.texto_registro.verticalScrollBar()
        al_final = barra.value() >= barra.maximum() - 4
        filas = [f'<div style="color:{estilo.ERROR.name() if error else estilo.TEXTO_2}; white-space:pre-wrap; '
                 f'margin-bottom:3px;">{html.escape(texto)}</div>' for error, texto in mostradas]
        self.texto_registro.setHtml("".join(filas) or f'<div style="color:{estilo.TEXTO_3}">Todavía no hay nada registrado.</div>')
        if al_final:
            barra.setValue(barra.maximum())

    def _copiar_registro(self) -> None:
        texto = "\n".join(t for _e, t in self._entradas_registro()[-150:])
        QApplication.clipboard().setText(texto)
        self.estado.setText("Registro copiado: pégalo en el chat.")

    # ---------- modelos y uso (Cerebros) ----------

    def _combo_descrito(self):
        """Lista + la explicación de lo elegido debajo (cada opción guarda su explicación como tooltip)."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        combo = QComboBox()
        combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        combo.setMinimumContentsLength(18)
        descripcion = QLabel(objectName="ayuda")
        descripcion.setWordWrap(True)
        combo.currentIndexChanged.connect(lambda _i: descripcion.setText(combo.currentData(Qt.ItemDataRole.ToolTipRole) or ""))
        v.addWidget(combo)
        v.addWidget(descripcion)
        return w, combo

    @staticmethod
    def _llenar(combo: QComboBox, opciones: list[tuple[str, str, str]], actual) -> None:
        combo.blockSignals(True)
        combo.clear()
        for ident, corto, largo in opciones:
            combo.addItem(f"{ident}  ·  {corto}", ident)
            combo.setItemData(combo.count() - 1, largo, Qt.ItemDataRole.ToolTipRole)
        if actual and combo.findData(actual) < 0:
            combo.addItem(f"{actual}  ·  no está en la lista", actual)
        combo.setCurrentIndex(max(0, combo.findData(actual)))
        combo.blockSignals(False)
        combo.currentIndexChanged.emit(combo.currentIndex())  # actualiza la explicación

    def _w_modelo_gemini(self):
        w, self.combo_gemini = self._combo_descrito()
        ver = QPushButton("Ver mi uso y cuota en Google ↗", objectName="accion")
        ver.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://aistudio.google.com/usage")))
        w.layout().addWidget(ver, alignment=Qt.AlignmentFlag.AlignLeft)
        self._gemini_actual = None
        self.combo_gemini.currentIndexChanged.connect(lambda _i: setattr(self, "_gemini_actual", self.combo_gemini.currentData()))
        self.lista_google.connect(self._mostrar_modelos_google)

        def poner(valor):
            self._gemini_actual = valor
            self._mostrar_modelos_google(modelos.guardados(self._cache_modelos))  # al instante, lo de la última vez
            self._pedir_modelos_google()  # y en vivo desde tu clave

        return w, self.combo_gemini.currentData, poner

    def _w_otros_google(self):
        self.lbl_otros = QLabel("Se cargan desde Google al abrir esta ventana.", objectName="ayuda")
        self.lbl_otros.setWordWrap(True)
        self.lbl_otros.setTextFormat(Qt.TextFormat.RichText)
        return self.lbl_otros, lambda: None, lambda _v: None

    def _mostrar_modelos_google(self, lista: list) -> None:
        cerebros = sorted((m["id"] for m in lista if modelos.sirve_de_cerebro(m)), key=modelos.orden) or list(MODELOS_GEMINI)
        self._llenar(self.combo_gemini, [(i, *modelos.para_que(i)) for i in cerebros], self._gemini_actual)
        grupos = modelos.otros_por_uso(lista)
        if grupos:
            self.lbl_otros.setText("<br>".join(f"<b>{html.escape(uso)}</b>: {html.escape(', '.join(ids))}"
                                               for uso, ids in sorted(grupos.items())))

    def _pedir_modelos_google(self) -> None:
        clave = dotenv_values(self.raiz / ".env").get("GEMINI_API_KEY")
        if not clave:
            return

        def traer():
            try:
                self.lista_google.emit(modelos.modelos_google(clave, self._cache_modelos))
            except Exception:
                pass  # sin internet: queda la lista guardada

        threading.Thread(target=traer, daemon=True, name="modelos-google").start()

    def _w_transcripcion(self):
        """Una sola lista: los Gemini de tu clave y los Whisper locales. Escribe tres claves de la config:
        voz.stt.motor (local | gemini), voz.stt.modelo (Whisper) y voz.stt.modelo_gemini."""
        w, self.combo_stt = self._combo_descrito()
        self._stt = {"motor": "local", "modelo": "large-v3-turbo", "modelo_gemini": "gemini-3.1-flash-lite",
                     "modelo_gemma_audio": "google/gemma-4-E2B-it"}
        # Cada opción del combo es tipo|modelo: whisper (Whisper), corregido (Whisper + Gemma corrige),
        # gemini (nube) y gemma-audio (Gemma escucha el audio). Lo que no está elegido conserva su valor.
        motor_de = {"whisper": "local", "corregido": "local-corregido", "gemini": "gemini", "gemma-audio": "gemma-audio"}

        def elegido() -> tuple[str, str]:
            tipo, _, modelo = (self.combo_stt.currentData() or "whisper|large-v3-turbo").partition("|")
            return tipo, modelo

        def guardar_en(clave):
            return lambda valor: self._stt.__setitem__(clave, valor or self._stt[clave])

        self._campos["voz.stt.modelo"] = (
            lambda: elegido()[1] if elegido()[0] in ("whisper", "corregido") else self._stt["modelo"], guardar_en("modelo"))
        self._campos["voz.stt.modelo_gemini"] = (lambda: elegido()[1] if elegido()[0] == "gemini" else self._stt["modelo_gemini"],
                                                 guardar_en("modelo_gemini"))
        self._campos["voz.stt.modelo_gemma_audio"] = (
            lambda: elegido()[1] if elegido()[0] == "gemma-audio" else self._stt["modelo_gemma_audio"],
            guardar_en("modelo_gemma_audio"))
        self.lista_google.connect(self._llenar_transcripcion)

        def poner_motor(valor):
            self._stt["motor"] = valor or "local"
            self.combo_stt.clear()  # al abrir manda la config, no lo que quedó de la vez anterior
            self._llenar_transcripcion(modelos.guardados(self._cache_modelos))

        return w, lambda: motor_de.get(elegido()[0], "local"), poner_motor

    def _llenar_transcripcion(self, lista: list) -> None:
        geminis = sorted((m["id"] for m in lista if modelos.sirve_de_cerebro(m)), key=modelos.orden) or list(MODELOS_GEMINI)
        opciones = [(f"gemini|{i}", f"Gemini {i}  ·  {modelos.para_que(i)[0]}",
                     "En la nube: el más preciso con audífonos Bluetooth (~2 s; tu voz va a Google). "
                     + modelos.para_que(i)[1]) for i in geminis]
        opciones += [(f"whisper|{m}", f"Whisper {m}  ·  {corto}", largo) for m, (corto, largo) in WHISPER.items()]
        opciones += [(f"corregido|{m}", f"Whisper {m} + corrección con Gemma  ·  {corto}",
                      "Whisper transcribe y Gemma 4 (tu modelo local) corrige el texto antes de ejecutarlo. "
                      "Necesita el modelo local encendido; si no, queda el texto de Whisper.")
                     for m, (corto, _) in WHISPER.items()]
        opciones += [(f"gemma-audio|{g}", f"Gemma 4 {nombre} · escucha el audio  ·  en tu GPU",
                      "Gemma 4 escucha tu voz directo, sin pasar por Whisper. Privado, pero ocupa VRAM "
                      "(E2B ~10 GB; E4B más) y tarda más que Whisper. Mientras escucha, apaga el modelo local "
                      "(llama-server) para liberar la GPU; el chat sigue igual y el local vuelve a levantarse al usarlo.")
                     for g, nombre in GEMMA_AUDIO.items()]
        actual = self.combo_stt.currentData() or {
            "gemini": f"gemini|{self._stt['modelo_gemini']}",
            "local-corregido": f"corregido|{self._stt['modelo']}",
            "gemma-audio": f"gemma-audio|{self._stt['modelo_gemma_audio']}",
        }.get(self._stt["motor"], f"whisper|{self._stt['modelo']}")
        self.combo_stt.blockSignals(True)
        self.combo_stt.clear()
        for ident, texto, largo in opciones:
            self.combo_stt.addItem(texto, ident)
            self.combo_stt.setItemData(self.combo_stt.count() - 1, largo, Qt.ItemDataRole.ToolTipRole)
        if self.combo_stt.findData(actual) < 0:
            self.combo_stt.addItem(f"{actual.partition('|')[2]}  ·  no está en la lista", actual)
        self.combo_stt.setCurrentIndex(max(0, self.combo_stt.findData(actual)))
        self.combo_stt.blockSignals(False)
        self.combo_stt.currentIndexChanged.emit(self.combo_stt.currentIndex())  # actualiza la explicación

    def _w_modelo_claude(self):
        w, combo = self._combo_descrito()
        opciones = [(k, corto, largo) for k, (corto, largo) in modelos.CLAUDE.items()]
        return w, combo.currentData, lambda valor: self._llenar(combo, opciones, valor)

    def _w_uso(self, cerebro: str | None):
        """Torta de pedidos de los últimos 30 días: por cerebro (cerebro=None) o por modelo de un cerebro."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        pastel = Pastel(estilo.color_cerebro(cerebro or "claude"))
        nota = QLabel(objectName="ayuda")
        nota.setWordWrap(True)
        v.addWidget(pastel)
        v.addWidget(nota)

        def poner(_valor):
            datos, costo = modelos.uso_por_modelo(self.raiz / "logs" / "axiom.jsonl", cerebro)
            colores = None
            if cerebro is None:  # por cerebro: con su color de siempre (verde, azul, coral)
                datos = {estilo.NOMBRE_CEREBRO[k]: v for k, v in datos.items()}
                colores = {estilo.NOMBRE_CEREBRO[k]: estilo.color_cerebro(k) for k in estilo.NOMBRE_CEREBRO}
            pastel.poner(datos, "Todavía no hay pedidos en los últimos 30 días.", colores)
            if cerebro == "claude" and costo:
                nota.setText(f"Costo equivalente en la API: US$ {costo:.2f}. Con tu suscripción no se cobra aparte: "
                             "cuenta para tu límite de uso de Claude.")
            elif cerebro == "gemini":
                nota.setText("Desde hoy se registra el modelo de cada respuesta; lo anterior sale como «sin dato de modelo».")
            nota.setVisible(bool(nota.text()))

        return w, lambda: None, poner

    def _w_rendimiento(self):
        """Lo medido por rendimiento.COSTOS desde que arrancó AXIOM. Se lee al abrir y con «Actualizar»."""
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        tabla = QLabel(objectName="ayuda")
        tabla.setWordWrap(True)
        tabla.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        actualizar = QPushButton("Actualizar", objectName="accion")
        v.addWidget(tabla)
        v.addWidget(actualizar, 0, Qt.AlignmentFlag.AlignLeft)

        def poner(_valor):
            costos = rendimiento.COSTOS
            filas = rendimiento.resumen(costos.foto(), time.time() - costos.desde)
            lineas = [f"<b>{html.escape(n)}</b>: {html.escape(t)}" for n, t in filas] or ["Todavía no se ha leído nada."]
            if rendimiento.pausado():
                lineas.append("<b>Windows está en modo ahorro</b>: las lecturas automáticas están en pausa.")
            tabla.setText("<br>".join(lineas))

        actualizar.clicked.connect(lambda: poner(None))
        return w, lambda: None, poner

    def _w_uso_cerebros(self):
        return self._w_uso(None)

    def _w_uso_gemini(self):
        return self._w_uso("gemini")

    def _w_uso_claude(self):
        return self._w_uso("claude")

    def _w_microfono(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(6)
        fila = QHBoxLayout()
        self.mic = QComboBox()
        self.mic.addItem("Predeterminado de Windows", None)
        self.mic.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.mic.setMinimumContentsLength(18)
        refrescar = QPushButton("↻", objectName="accion")
        refrescar.setToolTip("Buscar micrófonos recién conectados")
        refrescar.clicked.connect(self._listar_microfonos)
        fila.addWidget(self.mic, 1)
        fila.addWidget(refrescar)
        v.addLayout(fila)
        botones = QHBoxLayout()
        self.btn_probar = QPushButton("Probar (3 s)", objectName="accion")
        self.btn_probar.clicked.connect(lambda: self._prueba("nivel", 3))
        self.btn_calibrar = QPushButton("Calibrar palmadas (12 s)", objectName="accion")
        self.btn_calibrar.clicked.connect(lambda: self._prueba("calibrar", 12))
        botones.addWidget(self.btn_probar)
        botones.addWidget(self.btn_calibrar)
        botones.addStretch(1)
        v.addLayout(botones)
        self.nivel = QProgressBar()
        self.nivel.setRange(0, 100)
        self.nivel.setTextVisible(False)
        v.addWidget(self.nivel)
        self.lbl_mic = QLabel("Elige uno y pruébalo: habla y mira la barra.", objectName="ayuda")
        self.lbl_mic.setWordWrap(True)
        v.addWidget(self.lbl_mic)

        def poner(nombre):
            if nombre and self.mic.findData(nombre) < 0:
                self.mic.addItem(nombre, nombre)
            self.mic.setCurrentIndex(max(0, self.mic.findData(nombre)))

        return w, self.mic.currentData, poner

    # ---------- cuenta de Google (la conexión corre en otro proceso: espera a que aceptes en el navegador) ----------

    def _w_google(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        fila = QHBoxLayout()
        elegir = QPushButton("Elegir JSON…", objectName="accion")
        self.btn_google = QPushButton("Conectar con Google", objectName="accion")
        salir = QPushButton("Desconectar", objectName="accion")
        consola = QPushButton("Google Cloud ↗", objectName="accion")
        for boton in (elegir, self.btn_google, salir, consola):
            fila.addWidget(boton)
        fila.addStretch(1)
        self.lbl_google = QLabel(objectName="ayuda")
        self.lbl_google.setWordWrap(True)
        v.addLayout(fila)
        v.addWidget(self.lbl_google)
        elegir.clicked.connect(self._google_elegir_json)
        self.btn_google.clicked.connect(self._google_conectar)
        salir.clicked.connect(lambda: (google_cuenta.desconectar(), self._google_estado()))
        consola.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://console.cloud.google.com/apis/credentials")))
        return w, lambda: None, lambda _valor: self._google_estado()

    def _google_estado(self) -> None:
        self.lbl_google.setText(google_cuenta.estado())

    def _google_elegir_json(self) -> None:
        ruta, _filtro = QFileDialog.getOpenFileName(self, "Credencial OAuth de Google (JSON)", str(Path.home() / "Downloads"),
                                                    "JSON (*.json)")
        if not ruta:
            return
        try:
            datos = json.loads(Path(ruta).read_text(encoding="utf-8"))
            if "installed" not in datos:
                raise ValueError("no es de tipo «App de escritorio». Crea una así en Google Cloud > Credenciales.")
        except (OSError, ValueError) as e:
            self.lbl_google.setText(f"Ese archivo no sirve: {e}")
            return
        google_cuenta.SECRETO.write_text(json.dumps(datos), encoding="utf-8")
        self._google_estado()

    def _google_conectar(self) -> None:
        if getattr(self, "_proceso_google", None) and self._proceso_google.state() != QProcess.ProcessState.NotRunning:
            return
        p = QProcess(self)
        p.setWorkingDirectory(str(self.raiz))
        p.setProgram(sys.executable)
        p.setArguments(["-m", "axiom.google_cuenta", "conectar"])
        entorno = QProcessEnvironment.systemEnvironment()
        entorno.insert("PYTHONIOENCODING", "utf-8")
        for clave in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):  # lo escrito aquí sirve aunque no hayas guardado
            if self._campos[clave][0]():
                entorno.insert(clave, self._campos[clave][0]())
        p.setProcessEnvironment(entorno)

        def listo(codigo, _estado):
            lineas = bytes(p.readAllStandardOutput()).decode("utf-8", errors="replace").strip().splitlines()
            self.lbl_google.setText(lineas[-1] if lineas else ("Listo." if codigo == 0 else "No se pudo conectar."))
            self.btn_google.setEnabled(True)

        p.finished.connect(listo)
        self.btn_google.setEnabled(False)
        self.lbl_google.setText("Se abrió el navegador: elige tu cuenta y acepta (tienes 5 minutos). "
                                "Si dice «Google no verificó esta app», entra en Configuración avanzada > Ir a….")
        p.start()
        self._proceso_google = p

    # ---------- abrir / guardar ----------

    def cargar(self) -> None:
        """Valores actuales: se recargan cada vez que se abre (pudieron cambiar a mano)."""
        cfg = config.cargar(self.raiz)
        env = dotenv_values(self.raiz / ".env")
        for ruta, (_leer, poner) in self._campos.items():
            if ruta.startswith("_"):  # solo para mirar (gráficos, listas): se refresca
                poner(None)
            else:
                poner(env.get(ruta) or "" if ruta.isupper() else _valor(cfg, ruta))
        self.inicio.setChecked(ACCESO_INICIO.exists())
        self.estado.setText("")
        self._listar_microfonos()

    def abrir(self) -> None:
        self.cargar()
        self.show()
        _barra_oscura(self)
        self.raise_()
        self.activateWindow()

    def _guardar(self) -> None:
        antes = config.cargar(self.raiz)
        valores = {ruta: leer() for ruta, (leer, _p) in self._campos.items() if not ruta.isupper() and not ruta.startswith("_")}
        config.guardar_ajustes(self.raiz, valores)
        ruta_env = self.raiz / ".env"
        env = dotenv_values(ruta_env) if ruta_env.exists() else {}
        ruta_env.touch()
        for ruta, (leer, _p) in self._campos.items():
            if ruta.isupper() and (env.get(ruta) or "") != leer():
                set_key(str(ruta_env), ruta, leer(), quote_mode="never")
        if self.inicio.isChecked() != ACCESO_INICIO.exists():
            inicio_windows(self.raiz, self.inicio.isChecked())
        reiniciar = any(r.startswith(REINICIO) and v != _valor(antes, r) for r, v in valores.items())
        self.estado.setText("Guardado." + (" Plugins y bóveda: al reiniciar AXIOM." if reiniciar else " Ya está aplicado."))
        self.guardado.emit()

    # ---------- micrófono (en otro proceso) ----------

    def _proceso_mic(self, *args) -> QProcess:
        if self._proceso and self._proceso.state() != QProcess.ProcessState.NotRunning:
            self._proceso.kill()
        p = QProcess(self)
        p.setWorkingDirectory(str(self.raiz))
        p.setProgram(sys.executable)
        p.setArguments(["-m", "axiom.voz.prueba_mic", *args])
        self._proceso = p
        return p

    def _listar_microfonos(self) -> None:
        p = self._proceso_mic("lista")

        def listo(_codigo, _estado):
            try:
                nombres = json.loads(bytes(p.readAllStandardOutput()).decode() or "[]")
            except ValueError:
                return
            actual = self.mic.currentData()
            self.mic.clear()
            self.mic.addItem("Predeterminado de Windows", None)
            for n in nombres:
                self.mic.addItem(n, n)
            if actual and self.mic.findData(actual) < 0:
                self.mic.addItem(f"{actual} (no conectado)", actual)
            self.mic.setCurrentIndex(max(0, self.mic.findData(actual)))

        p.finished.connect(listo)
        p.start()

    def _prueba(self, orden: str, segundos: int) -> None:
        self.btn_probar.setEnabled(False)
        self.btn_calibrar.setEnabled(False)
        self._maximo = 0.0
        self.lbl_mic.setText("Habla normal…" if orden == "nivel" else
                             "Aplaude dos veces, espera 2 s, repite 3-4 veces. Habla un poco también.")
        p = self._proceso_mic(orden, self.mic.currentData() or "", str(segundos))
        p.readyReadStandardOutput.connect(lambda: self._leer_prueba(p))
        p.finished.connect(lambda codigo, _e: self._fin_prueba(orden, codigo, p))
        p.start()

    def _leer_prueba(self, p: QProcess) -> None:
        while p.canReadLine():
            linea = bytes(p.readLine()).decode(errors="replace").strip()
            if linea.startswith("nivel "):
                rms = float(linea.split()[1])
                self._maximo = max(self._maximo, rms)
                self.nivel.setValue(min(100, int((rms / 0.2) ** 0.5 * 100)))  # raíz: la voz normal se ve a media barra
            elif linea.startswith("pico_min "):
                self._sugerido = linea.split()[1]

    def _fin_prueba(self, orden: str, codigo: int, p: QProcess) -> None:
        self._leer_prueba(p)
        self.nivel.setValue(0)
        self.btn_probar.setEnabled(True)
        self.btn_calibrar.setEnabled(True)
        if codigo != 0:
            error = bytes(p.readAllStandardError()).decode(errors="replace").strip().splitlines()
            self.lbl_mic.setText(f"No pude abrir ese micrófono: {error[-1] if error else 'error desconocido'}")
        elif self._maximo < 0.003:
            self.lbl_mic.setText("No llega sonido. ¿Está conectado y sin silenciar? (Windows > Sonido > Entrada)")
        elif orden == "nivel":
            self.lbl_mic.setText("Te escucho bien." if self._maximo > 0.02 else "Llega muy bajito: acércate o sube su volumen en Windows.")
        elif getattr(self, "_sugerido", "-") != "-":
            self._campos["voz.palmadas.pico_min"][1](float(self._sugerido))
            self.lbl_mic.setText(f"Listo: fuerza mínima {self._sugerido}. Pulsa Guardar para usarla.")
        else:
            self.lbl_mic.setText("No oí palmadas claras. Acércate al micrófono y repite.")
        self._sugerido = "-"

    def closeEvent(self, e) -> None:
        self._reloj_registro.stop()
        if self._proceso and self._proceso.state() != QProcess.ProcessState.NotRunning:
            self._proceso.kill()
        super().closeEvent(e)


def _animar() -> bool:
    """¿Windows tiene las animaciones encendidas? (SPI_GETCLIENTAREAANIMATION; fuera de Windows, sí)."""
    try:
        valor = ctypes.c_bool(True)
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(valor), 0)
        return bool(valor.value)
    except (AttributeError, OSError):
        return True


def _glifo(caracter: str, color: str = estilo.TEXTO_2) -> QIcon:
    """Un ícono de Segoe MDL2 Assets (viene con Windows) dibujado en un pixmap: sin archivos de imagen."""
    pixmap = QPixmap(36, 36)
    pixmap.fill(Qt.GlobalColor.transparent)
    pintor = QPainter(pixmap)
    pintor.setPen(QColor(color))
    pintor.setFont(estilo.iconos(17))
    pintor.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, caracter)
    pintor.end()
    return QIcon(pixmap)


def _valor(cfg: dict, ruta: str):
    return config.obtener(cfg, ruta)


def _barra_oscura(ventana: QWidget) -> None:
    """Barra de título oscura en Windows 10/11 (atributo 20 de DWM)."""
    try:
        si = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(int(ventana.winId()), 20, ctypes.byref(si), ctypes.sizeof(si))
    except (AttributeError, OSError):
        pass
