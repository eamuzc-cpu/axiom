"""Controlador del HUD: une el orbe, el panel, la burbuja, las tarjetas, la bandeja y los atajos.

Qt vive en el hilo principal; el núcleo de AXIOM (asyncio) corre en otro hilo. Las piezas del HUD:
  - puente.py: cómo se hablan los dos hilos;
  - geometria.py y estado.py: cálculos y persistencia, sin widgets;
  - botones_chat.py, tarjetas.py, bandeja.py: cada uno una parte de la interfaz;
  - panel.py, burbuja.py, orbe.py: las ventanas en sí.
Aquí solo se conectan y se decide qué hacer con cada evento del bus."""
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QPoint, QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from axiom import config
from axiom.centinela import MODOS
from axiom.hud import estilo
from axiom.hud import puente as nucleo
from axiom.hud.acciones import POR_DEFECTO
from axiom.hud.atajo import AtajoGlobal, leer_combinacion
from axiom.hud.bandeja import Bandeja, icono_cerebro
from axiom.hud.botones_chat import BotonesChat
from axiom.hud.burbuja import Burbuja
from axiom.hud.escritorio import WidgetsEscritorio
from axiom.hud.estado import EstadoHud
from axiom.hud.componentes import SOMBRA
from axiom.hud.geometria import al_lado, alrededor, destino_panel, lugar_libre, posicion_orbe, repartir
from axiom.hud.orbe import LADO, Orbe
from axiom.hud.panel import Panel
from axiom.hud.puente import Puente
from axiom.hud.tarjetas import Tarjetas
from axiom.seleccion import texto_seleccionado
from axiom.ventanas import VENTANA_DE_HERRAMIENTA, ventanas_de

# Atajos globales extra: (clave de config, por defecto, id de RegisterHotKey, para qué). La señal del Puente se llama igual.
ATAJOS_EXTRA = {"leer": ("hud.atajo_leer", "ctrl+alt+l", 4, "leer en voz alta lo seleccionado"),
                "dictar": ("hud.atajo_dictar", "ctrl+alt+d", 5, "dictar donde está el cursor")}
ESC_GLOBAL_MS = 60_000  # cuánto dura el Esc global tras la bienvenida (id 6 de RegisterHotKey)


class _AlEsconder(QObject):
    """Avisa cuando la ventana se esconde, la cierre quien la cierre (cada ventana tiene su propio hideEvent)."""

    def __init__(self, ventana, avisar):
        super().__init__(ventana)
        self._avisar = avisar

    def eventFilter(self, _objeto, evento) -> bool:
        if evento.type() == QEvent.Type.Hide:
            self._avisar()
        return False


class Hud:
    def __init__(self, qt: QApplication, app):
        self.qt = qt
        self.app = app
        self.puente = Puente()
        self.puente.evento.connect(self._evento)
        self.puente.terminado.connect(self._salir_qt)
        self.puente.atajo.connect(self.alternar)
        self.puente.mostrar.connect(lambda: (self.mostrar_orbe(), self.abrir()))
        self.estado = EstadoHud(app.raiz / "data" / "hud.json")
        self.orbe_oculto = False
        self._avisado_oculto = False

        self.orbe = Orbe(lambda: self.app.mic.nivel if self.app.mic else 0.0,
                         lambda: self.app.voz.nivel if self.app.voz else 0.0, app.cfg.get("hud", {}))
        self.orbe.set_cerebro(app.activo)
        self.orbe.set_temperamento(app._modo(), app._humor())
        self.orbe.clic.connect(self.alternar)
        self.orbe.clic_derecho.connect(lambda: self.bandeja.menu.popup(self.orbe.mapToGlobal(self.orbe.rect().center())))
        self.orbe.movido.connect(lambda x, y: self.estado.guardar(orbe=[x, y]))
        area = qt.primaryScreen().availableGeometry()
        defecto = (area.right() - LADO - 24, area.bottom() - LADO - 24)
        pantallas = [s.availableGeometry() for s in qt.screens()]
        self.orbe.move(*posicion_orbe(self.estado.leer(), defecto, pantallas, LADO))

        self.burbuja = Burbuja()
        self.burbuja.clic.connect(self.abrir)
        self.burbuja.respuesta.connect(self.responder)

        self.panel = Panel(app.activo, app.disponibles(), app.cfg.get("hud", {}).get("acciones", POR_DEFECTO))
        self.botones = BotonesChat(self)
        self.panel.accion.connect(self.botones.accion_rapida)
        self.puente.accion_lista.connect(self.botones.accion_lista)
        self.panel.enviar.connect(lambda t: nucleo.llamar(app, app.entrada(t)))
        self.panel.elegir_cerebro.connect(lambda n: self.en_nucleo(app.activar, n))
        self.panel.escuchar.connect(lambda: self.en_nucleo(app.escuchar))
        self.panel.detener.connect(lambda: self.en_nucleo(app.cancelar))
        self.panel.pausar.connect(lambda p: self.en_nucleo(app.pausar_microfono, p))
        self.panel.responder.connect(self.responder)
        self.panel.cerrar.connect(self.cerrar)
        self.panel.ajustes.connect(self.abrir_ajustes)
        self.panel.elegir_permisos.connect(self.cambiar_permisos)
        self.panel.set_permisos(app.centinela.modo)
        tamano = self.estado.leer().get("panel")
        if isinstance(tamano, list) and len(tamano) == 2:
            self.panel.set_tamano(*tamano)  # el último tamaño que le diste arrastrando el borde
        self.panel.redimensionado.connect(lambda ancho, alto: self.estado.guardar(panel=[ancho, alto]))
        self.panel.ver_en_grande.connect(self.ver_en_grande)
        self.marcas = None  # los números de «muestra números»: se crean la primera vez
        self.visor = None  # lo de ComfyUI en grande (axiom/hud/medios.py): se crea la primera vez
        self.ventana_ajustes = None

        self.tarjetas = Tarjetas(self)  # antes de la bandeja: su menú alterna las tarjetas
        self.escritorio = WidgetsEscritorio(self.estado, qt)  # reloj y red pegados al fondo (el reemplazo de Rainmeter)
        self.bandeja = Bandeja(self)
        self.orbe.show()
        self.atajo = AtajoGlobal(self.puente.atajo.emit)  # emitir una señal Qt es seguro desde otro hilo
        if self.atajo.iniciar():
            app.bus.emitir("estado", valor="atajo Alt+Espacio registrado")
        else:
            self.panel.mostrar_estado("Alt+Espacio está tomado por otra app; usa el orbe o la bandeja")
            app.bus.emitir("error", texto="no pude registrar Alt+Espacio (otra app lo usa, ej. PowerToys Run)")
        # F9 = hablar sin palmadas (una vez: empieza a grabar; termina solo cuando te callas).
        self.puente.hablar.connect(lambda: self.en_nucleo(app.escuchar))
        self.atajo_hablar = AtajoGlobal(self.puente.hablar.emit, 0, 0x78, 2)
        if self.atajo_hablar.iniciar():
            app.bus.emitir("estado", valor="F9 = hablar sin aplaudir")
        self.atajo_escuchar: AtajoGlobal | None = None  # Ctrl+Espacio (configurable): solo con el orbe a la vista
        self._configurar_atajo_escuchar()
        # Leer en voz alta lo seleccionado y dictar al cursor, en cualquier programa; valen también con el orbe oculto.
        self.puente.leer.connect(self._leer_seleccion)
        self.puente.dictar.connect(lambda: self.en_nucleo(app.dictar))
        self.atajos: dict[str, AtajoGlobal] = {}
        self._combos: dict[str, str] = {}
        for cual in ATAJOS_EXTRA:
            self._configurar_atajo(cual)
        self.orbe.archivos.connect(self.adjuntar)
        self.panel.archivos.connect(self.adjuntar)
        self.ventanas: dict = {}  # calendario, correo, clima…: se crean la primera vez que las pides
        self._ventanas_pedido: set[str] = set()  # las que el pedido en curso pide por contexto
        # Esc global solo mientras están los widgets de la bienvenida (no se le quita Esc a las demás apps mucho rato).
        self.puente.esc.connect(lambda: self.cerrar_ventana("todas"))
        self.atajo_esc = AtajoGlobal(self.puente.esc.emit, 0, 0x1B, 6)
        self._soltar_esc = QTimer(singleShot=True, interval=ESC_GLOBAL_MS, timeout=self.atajo_esc.detener)
        self._esperar_relanzamiento()

    @property
    def calendario(self):
        return self.ventanas.get("calendario")

    def _configurar_atajo_escuchar(self, combinacion: str | None = None) -> None:
        """hud.atajo_escuchar (por defecto ctrl+space) = escuchar sin aplaudir. Se registra solo con el orbe a la
        vista; al ocultarlo se suelta y la combinación vuelve a las otras apps (en VS Code es el autocompletado)."""
        if self.atajo_escuchar:
            self.atajo_escuchar.detener()
            self.atajo_escuchar = None
        if combinacion is None:
            combinacion = config.obtener(self.app.cfg, "hud.atajo_escuchar", "ctrl+space")
        self._combo_escuchar = combinacion = str(combinacion or "").strip()
        if not combinacion:
            return
        try:
            modificador, tecla = leer_combinacion(combinacion)
        except ValueError as e:
            self.app.bus.emitir("error", texto=str(e))
            return
        self.atajo_escuchar = AtajoGlobal(self.puente.hablar.emit, modificador, tecla, 3)
        self._activar_atajo_escuchar(not self.orbe_oculto)

    def _activar_atajo_escuchar(self, activo: bool) -> None:
        if self.atajo_escuchar is None:
            return
        if not activo:
            self.atajo_escuchar.detener()
        elif self.atajo_escuchar.iniciar():
            self.app.bus.emitir("estado", valor=f"{self._combo_escuchar} = escuchar")
        else:
            self.app.bus.emitir("error", texto="no pude registrar el atajo para escuchar: otra app ya lo usa. "
                                               "Cámbialo en Configuración > General > Orbe.")

    def _configurar_atajo(self, cual: str, combinacion: str | None = None) -> None:
        """Atajos globales extra (ATAJOS_EXTRA): se vuelven a registrar si cambian en Configuración."""
        clave, defecto, ident, para = ATAJOS_EXTRA[cual]
        anterior = self.atajos.pop(cual, None)
        if anterior:
            anterior.detener()
        if combinacion is None:
            combinacion = config.obtener(self.app.cfg, clave, defecto)
        self._combos[cual] = combinacion = str(combinacion or "").strip()
        if not combinacion:
            return
        try:
            modificador, tecla = leer_combinacion(combinacion)
        except ValueError as e:
            self.app.bus.emitir("error", texto=str(e))
            return
        atajo = AtajoGlobal(getattr(self.puente, cual).emit, modificador, tecla, ident)
        if atajo.iniciar():
            self.atajos[cual] = atajo
        else:
            self.app.bus.emitir("error", texto=f"no pude registrar {combinacion} para {para}: otra app ya lo usa. "
                                               "Cámbialo en Configuración > General > Orbe.")

    def _leer_seleccion(self) -> None:
        """Atajo de leer: si AXIOM está hablando, lo calla; si no, copia lo seleccionado y lo lee (sin cerebro)."""
        voz = self.app.voz
        if voz and voz.hablando.is_set():
            voz.callar()
            return
        app = self.app
        threading.Thread(target=lambda: nucleo.llamar(app, app.leer_en_voz(texto_seleccionado())),
                         daemon=True, name="leer-seleccion").start()  # espera que sueltes las teclas: fuera de Qt

    def adjuntar(self, rutas: list[str]) -> None:
        """Archivos soltados sobre el orbe o el chat: el chat se abre para que digas qué hacer con ellos."""
        self.abrir()
        nucleo.llamar(self.app, self.app.adjuntos.adjuntar(rutas))

    # ---------- núcleo en su hilo ----------

    def oyente(self, evento: dict) -> None:
        """Se suscribe al bus. Puede llamarse desde cualquier hilo."""
        self.puente.evento.emit(evento)

    def iniciar_nucleo(self) -> None:
        nucleo.iniciar_nucleo(self.app, self.puente.terminado.emit)

    def en_nucleo(self, funcion, *args) -> None:
        nucleo.en_nucleo(self.app, funcion, *args)

    def responder(self, si: bool) -> None:
        self.en_nucleo(self.app.responder_confirmacion, si)

    def cambiar_permisos(self, modo: str) -> None:
        """Bandeja > Permisos: se guarda como si fuera la ventana Configuración y se aplica al tiro."""
        config.guardar_ajustes(self.app.raiz, {"permisos": modo})
        nucleo.llamar(self.app, self.app.aplicar_ajustes())

    def _esperar_relanzamiento(self) -> None:
        """Abrir el lanzador con AXIOM ya corriendo activa este evento (ver __main__): se muestra el orbe."""
        import ctypes
        import threading

        from axiom import EVENTO_MOSTRAR

        k32 = ctypes.windll.kernel32
        evento = k32.CreateEventW(None, False, False, EVENTO_MOSTRAR)

        def esperar():
            while k32.WaitForSingleObject(evento, 0xFFFFFFFF) == 0:
                self.puente.mostrar.emit()

        threading.Thread(target=esperar, daemon=True, name="relanzar").start()

    # ---------- eventos del bus (hilo de Qt) ----------

    def _evento(self, e: dict) -> None:
        tipo = e["tipo"]
        visible = self.panel.isVisible()
        if tipo == "fase":
            self.orbe.set_fase(e["valor"])
            self.panel.set_fase(e["valor"])
            self.bandeja.icono.setToolTip(f"AXIOM · {estilo.NOMBRE_CEREBRO.get(self.app.activo, '')} · {e['valor']}")
        elif tipo == "cerebro":
            self.orbe.set_cerebro(e["nombre"])
            self.panel.set_cerebro(e["nombre"])
            if e["nombre"] in self.bandeja.acciones_cerebro:
                self.bandeja.acciones_cerebro[e["nombre"]].setChecked(True)
            self.bandeja.icono.setIcon(icono_cerebro(e["nombre"]))
        elif tipo == "pedido":
            self.panel.agregar_usuario(e["texto"], e.get("origen", "local"))
            self.tarjetas.nuevo_pedido(e["texto"])
            self._ventanas_pedido = ventanas_de(e["texto"]) if self.por_contexto else set()
        elif tipo == "transcripcion" and not visible:
            self._burbuja("Tú", e["texto"] or "No te entendí. Aplaude dos veces y repite.", estilo.ESCUCHA)
        elif tipo in ("herramienta", "uso"):
            if e.get("via") == "boton":
                return  # lo apretó el usuario: ya se ve en el aviso del botón, no es ficha de ninguna respuesta
            self.panel.agregar_herramienta(e["nombre"], e.get("nivel", ""), e.get("resultado", ""))
            self.tarjetas.herramienta_usada(e["nombre"])
            if e["nombre"].endswith("anotar_gusto") and str(e.get("resultado", "")).startswith("Anotado"):
                self.orbe.reaccionar("gusto")
            if e["nombre"] in ("crear_evento", "editar_evento", "borrar_evento") and self.calendario \
                    and self.calendario.isVisible():
                self.calendario.refrescar()  # el cambio se ve al tiro en el calendario abierto
            if self.por_contexto and e["nombre"] in VENTANA_DE_HERRAMIENTA:
                self._ventanas_pedido.add(VENTANA_DE_HERRAMIENTA[e["nombre"]])
        elif tipo == "confirmar":
            self.panel.mostrar_confirmacion(e["texto"])
            if not visible:
                self._burbuja("¿Confirmas?", e["texto"], estilo.ALERTA, confirmar=True)
        elif tipo == "confirmado":
            self.panel.ocultar_confirmacion()
            if self.burbuja.botones.isVisible():
                self.burbuja.hide()
        elif tipo == "delta":  # la respuesta llegando en vivo (streaming)
            self.panel.escribir_en_vivo(e["texto"], e.get("cerebro", ""))
        elif tipo == "respuesta":
            self.panel.agregar_axiom(e["texto"], e["cerebro"])
            self.panel.mostrar_tiempos(e)
            self.tarjetas.al_responder()  # la tarjeta sale junto con la respuesta
            pendientes, self._ventanas_pedido = self._ventanas_pedido, set()
            for nombre in sorted(pendientes):  # y las ventanas del tema, si no estaban ya abiertas
                if not self.orbe_oculto and not (nombre in self.ventanas and self.ventanas[nombre].isVisible()):
                    self.mostrar_ventana(nombre)
            if not visible:
                c = estilo.color_cerebro(e["cerebro"])
                self._burbuja(f"AXIOM · {estilo.NOMBRE_CEREBRO.get(e['cerebro'], e['cerebro'])}", e["texto"], c)
        elif tipo == "error":
            self.panel.agregar_error(e["texto"])
            self.orbe.destello_error()
        elif tipo == "costo":
            self.panel.sumar_costo(e["usd"])
        elif tipo == "microfono":
            self.orbe.set_pausado(e["pausado"])
            self.panel.set_pausado(e["pausado"])
            self.bandeja.accion_pausa.setChecked(e["pausado"])
        elif tipo == "estado":
            self.panel.mostrar_estado(e["valor"])
        elif tipo == "personalidad":  # modo y humor: cómo se mueve el orbe
            self.orbe.set_temperamento(e["modo"], e["humor"])
        elif tipo == "tono":  # lo que acaba de pasar: saludo, break, gusto, broma, error…
            self.orbe.reaccionar(e["valor"], e.get("fuerza", 1.0))
        elif tipo == "marcas":  # «muestra números» (axiom/numeros.py): una capa con números sobre los botones
            if self.marcas is None:
                from axiom.hud.marcas import Marcas

                self.marcas = Marcas(self.qt)
            self.marcas.mostrar(e.get("marcas") or [], e.get("dura_s", 45))
        elif tipo == "ventana":
            nombre, accion = e.get("nombre", ""), e.get("accion", "mostrar")
            if accion == "cerrar":
                self.cerrar_ventana(nombre)
            elif accion == "redactar":  # AXIOM escribió un correo: aparece listo para revisar
                ventana = self._ventana("correo")
                self._ubicar(ventana, "correo")
                ventana.mostrar_borrador()
            elif accion == "enviado":
                if "correo" in self.ventanas:
                    self.ventanas["correo"].borrador_enviado(e.get("para", ""))
            elif accion == "repartir":  # la bienvenida: todas a la vez, parejas por la pantalla
                self.repartir_ventanas(e.get("nombres") or [], e.get("imagen") or "")
            else:
                self.mostrar_ventana(nombre, e.get("fecha") or e.get("filtro") or e.get("nota") or "")
        elif tipo == "adjunto":
            self.panel.agregar_adjunto(e["nombre"], e["detalle"])
        elif tipo == "recibido":  # un archivo que mandaste desde el celular por Telegram
            self.panel.agregar_recibido(e["nombre"], e["ruta"], e["detalle"])
            if not visible:
                self._burbuja("Llegó desde Telegram", f"{e['nombre']} · {e['detalle']}", estilo.ESCUCHA)
        elif tipo == "propuesta":  # lo leído con el atajo: en gris, por si quieres pedirle algo con eso
            self.panel.agregar_propuesta(e["texto"])
        elif tipo == "modo_juego":  # el perfil gamer: el orbe y sus ventanas fuera de la pantalla mientras juegas
            self.ocultar_orbe() if e["activo"] else self.mostrar_orbe()
        elif tipo == "captura":  # la captura sale sin AXIOM encima
            self.botones.esconder() if e["fase"] == "antes" else self.botones.reaparecer()
        elif tipo == "claude_code":  # una sesión de Claude Code terminó, pidió permiso o se detuvo por un error
            titulo = {"termino": f"Claude Code terminó · {e['sesion']}", "permiso": f"Claude Code pide permiso · {e['sesion']}",
                      "error": f"Claude Code se detuvo · {e['sesion']}"}.get(e.get("evento"), "Claude Code")
            self.panel.mostrar_estado(titulo)
            if not visible:
                self._burbuja(titulo, e.get("texto") or "", estilo.ESCUCHA if e.get("evento") == "termino" else estilo.ALERTA)
        elif tipo == "centinela":  # modo centinela: encendido/apagado o algo que terminó
            if e.get("evento") == "modo":
                self.bandeja.accion_centinela.setChecked(e["activo"])
                self.panel.mostrar_estado("Modo centinela activo: te aviso por Telegram" if e["activo"]
                                          else "Modo centinela apagado")
                return
            hay_medios = bool(e.get("archivos")) and self.panel.agregar_medios(e["archivos"],
                                                                               e.get("texto", "").split("\n")[0])
            if not visible:
                texto = e.get("texto", "") + ("\nTócame para verla en el chat." if hay_medios else "")
                self._burbuja(e.get("titulo", "Modo centinela"), texto, estilo.ESCUCHA)
        elif tipo == "mostrar":  # mostrar_en_pantalla: al chat y en grande (o cerrarlo)
            if e.get("cerrar"):
                if self.visor is not None:
                    self.visor.cerrar()
                self.panel.detener_medios()
                return
            self.abrir()
            self.panel.agregar_medios(e["archivos"], "En pantalla")
            if e.get("grande"):
                self.ver_en_grande(e["archivos"], 0)
        elif tipo == "permisos":
            self.bandeja.acciones_permiso[e["modo"]].setChecked(True)
            self.panel.set_permisos(e["modo"])
            self.panel.mostrar_estado(f"Permisos: {MODOS[e['modo']]}")

    def ver_en_grande(self, rutas: list[str], indice: int = 0) -> None:
        """El visor de imágenes, videos y audios, en la pantalla del orbe."""
        if self.visor is None:
            from axiom.hud.medios import Visor

            self.visor = Visor()
        pantalla = self.qt.screenAt(self.orbe.geometry().center()) or self.qt.primaryScreen()
        self.visor.abrir(rutas, indice, pantalla)

    def _burbuja(self, titulo: str, texto: str, color, confirmar: bool = False) -> None:
        if self.orbe_oculto and not confirmar:
            return  # en segundo plano solo habla; una confirmación sí aparece (o responde «sí» / «no» con la voz)
        self.burbuja.mostrar(titulo, texto, color, self.orbe.geometry(), confirmar)

    # ---------- orbe en segundo plano ----------

    def ocultar_orbe(self) -> None:
        self.orbe_oculto = True
        self.cerrar()
        self.burbuja.hide()
        self.orbe.desvanecer_y_ocultar()  # las partículas se apagan hacia afuera
        self.tarjetas.widgets.hide()
        for ventana in self.ventanas.values():
            ventana.hide()
        self._activar_atajo_escuchar(False)  # sin orbe no se escucha con el atajo (F9 y las palmadas siguen)
        self.bandeja.accion_orbe.setText("Mostrar orbe")
        self.bandeja.icono.setToolTip("AXIOM · en segundo plano (doble clic para mostrar el orbe)")
        if not self._avisado_oculto:
            self._avisado_oculto = True
            self.bandeja.icono.showMessage("AXIOM sigue funcionando", "Aplaude dos veces para hablarle. "
                                           "Doble clic en este ícono para volver a ver el orbe.",
                                           icono_cerebro(self.app.activo), 6000)

    def mostrar_orbe(self) -> None:
        self.orbe_oculto = False
        self.orbe.aparecer()  # llegan volando y lo arman
        self.tarjetas.mostrar()
        self._activar_atajo_escuchar(True)
        self.bandeja.accion_orbe.setText("Ocultar orbe")
        self.bandeja.icono.setToolTip("AXIOM")

    def al_tocar_bandeja(self, motivo) -> None:
        if motivo == QSystemTrayIcon.ActivationReason.DoubleClick:
            self.mostrar_orbe()
        elif motivo == QSystemTrayIcon.ActivationReason.Trigger and not self.orbe_oculto:
            self.alternar()

    # ---------- panel ----------

    def abrir(self) -> None:
        if not self.burbuja.botones.isVisible():
            self.burbuja.hide()
        if not self.panel.isVisible():
            self.panel.abrir_desde(self.orbe.geometry())
        self.panel.raise_()
        self.panel.activateWindow()

    def cerrar(self) -> None:
        self.panel.cerrar_animado()
        QTimer.singleShot(250, self.tarjetas.mostrar)  # cuando termina de cerrarse

    def alternar(self) -> None:
        if self.panel.isVisible() and self.panel.windowOpacity() > 0.5:
            self.cerrar()
        else:
            self.abrir()

    # ---------- ventanas que aparecen según lo que pides (calendario, correo, clima…) ----------

    @property
    def por_contexto(self) -> bool:
        """hud.ventanas_por_contexto: si preguntas por un tema, su ventana aparece junto con la respuesta."""
        return bool(config.obtener(self.app.cfg, "hud.ventanas_por_contexto", True))

    def temas_con_ventana(self) -> set[str]:
        """Temas de las tarjetas que ya tienen ventana propia: con ventanas por contexto, la tarjeta no se repite."""
        return {"clima", "pc"} if self.por_contexto else set()

    def _ventana(self, nombre: str):
        """La ventana, creada la primera vez que la pides (no retrasa el arranque). None si no existe."""
        if nombre not in self.ventanas:
            if nombre == "calendario":
                from axiom.hud.calendario import VentanaCalendario

                ventana = VentanaCalendario()
            elif nombre == "correo":
                from axiom.hud.correo import VentanaCorreo

                ventana = VentanaCorreo(self.app.redaccion)
            elif nombre == "clima":
                from axiom.hud.clima import VentanaClima

                ventana = VentanaClima(lambda: config.obtener(self.app.cfg, "hud.ciudad", "Santiago"))
            elif nombre in ("pc", "discos", "procesos"):
                from axiom.hud.sistema import VentanaDiscos, VentanaPC, VentanaProcesos

                ventana = {"pc": VentanaPC, "discos": VentanaDiscos, "procesos": VentanaProcesos}[nombre]()
            elif nombre == "modelo":
                from axiom.hud.sistema import VentanaModelo

                ventana = VentanaModelo(lambda: (self.app._cerebros.get("local"), self.app.cfg["cerebros"].get("local", {})),
                                        lambda: self.en_nucleo(self.app._precalentar, "local"), self._apagar_local)
            elif nombre == "pomodoro":
                from axiom.hud.pomodoro import VentanaPomodoro

                ventana = VentanaPomodoro(self.app.pomodoro)
            elif nombre == "camara":
                from axiom.hud.camara import VentanaCamara

                ventana = VentanaCamara(self.app.camara)
            elif nombre == "noticias":
                from axiom.hud.noticias import VentanaNoticias

                ventana = VentanaNoticias(lambda: self.app.noticias.titulares(cantidad=14))
            elif nombre == "mercado":
                from axiom.hud.ventana import VentanaImagen

                ventana = VentanaImagen("Mercado")
            else:
                return None
            ventana.movido.connect(lambda x, y, n=nombre: self.estado.guardar(**{n: [x, y]}))
            # Al cerrarla (Esc, la X o por voz) también queda guardado dónde estaba: vuelve a abrirse ahí.
            ventana.installEventFilter(_AlEsconder(ventana, lambda v=ventana, n=nombre: (
                self.estado.guardar(**{n: [v.x(), v.y()]}), QTimer.singleShot(0, self._esc_si_quedan))))
            if hasattr(ventana, "escape"):  # el pomodoro no es una Ventana: su Esc solo lo cierra a él
                ventana.escape.connect(lambda: self.cerrar_ventana("todas"))
            self.ventanas[nombre] = ventana
        return self.ventanas[nombre]

    def mostrar_ventana(self, nombre: str, dato: str = "", lugar: tuple[int, int] | None = None) -> None:
        """dato: el mes del calendario («AAAA-MM»), el filtro del correo («no_leidos» o «todos»), la imagen del
        mercado. lugar: dónde ponerla (la bienvenida las reparte); sin lugar, donde la dejaste la última vez."""
        ventana = self._ventana(nombre)
        if ventana is None:
            return
        if lugar is not None:
            ventana.move(*lugar)
        else:
            self._ubicar(ventana, nombre)
        if nombre == "calendario":
            from axiom.hud.calendario_datos import fecha_pedida

            ventana.mostrar(fecha_pedida(dato))
        elif nombre in ("correo", "camara", "mercado"):  # cámara: dato = lo que AXIOM dijo de la foto
            ventana.mostrar(dato)
        else:
            ventana.mostrar()

    def repartir_ventanas(self, nombres: list[str], imagen: str = "") -> None:
        """La bienvenida: sus ventanas (y el gráfico del mercado) parejas por la pantalla del orbe, sin la franja del
        orbe (geometria.repartir). Antes cada una buscaba hueco por su cuenta y, sin espacio, caían todas juntas."""
        if imagen:
            self._ventana("mercado").cargar(imagen)
            nombres = [*nombres, "mercado"]
        ventanas = [(n, v) for n in nombres if (v := self._ventana(n)) is not None]
        pantalla = self.qt.screenAt(self.orbe.geometry().center()) or self.qt.primaryScreen()
        area = pantalla.availableGeometry()
        esfera = self.orbe.geometry().adjusted(35, 35, -35, -35)
        if self.orbe.isVisible() and area.intersects(esfera):
            libre = area.adjusted(0, 0, esfera.left() - 16 - area.right(), 0) if esfera.center().x() > area.center().x() \
                else area.adjusted(esfera.right() + 16 - area.left(), 0, 0, 0)
            area = libre if libre.width() > area.width() * 0.6 else area
        lugares = repartir([(v.width(), v.height()) for _, v in ventanas], area, SOMBRA)
        for (nombre, _v), lugar in zip(ventanas, lugares):
            self.mostrar_ventana(nombre, "", lugar)
        if ventanas and self.atajo_esc.iniciar():  # aparecen sin quitarte el teclado: Esc las cierra sin hacerles clic
            self._soltar_esc.start()

    def _esc_si_quedan(self) -> None:
        """Sin widgets a la vista, Esc vuelve a ser de las demás apps."""
        if not any(v.isVisible() for v in self.ventanas.values()):
            self._soltar_esc.stop()
            self.atajo_esc.detener()

    def _apagar_local(self) -> None:
        """Botón «Apagar ahora» de la ventana del modelo: igual que el apagado automático (el chat no se pierde)."""
        import threading

        cerebro = self.app._cerebros.get("local")
        if cerebro is not None and hasattr(cerebro, "detener_servidor"):
            threading.Thread(target=cerebro.detener_servidor, daemon=True, name="apagar-local").start()

    def cerrar_ventana(self, nombre: str) -> None:
        for n in (list(self.ventanas) if nombre == "todas" else [nombre]):  # «todas»: cierra los widgets (axiom/ventanas.py)
            if n in self.ventanas:
                self.ventanas[n].hide()

    def mostrar_calendario(self, fecha: str = "") -> None:
        self.mostrar_ventana("calendario", fecha)

    def cerrar_calendario(self) -> None:
        self.cerrar_ventana("calendario")

    def _ubicar(self, ventana, nombre: str) -> None:
        if not ventana.isVisible():
            ventana.move(*self._lugar(ventana, nombre))

    @staticmethod
    def _visible(ventana):
        """Lo que se ve de una ventana: sin el margen transparente de la sombra."""
        m = getattr(ventana, "margen", SOMBRA)
        return ventana.geometry().adjusted(m, m, -m, -m)

    def _lugar(self, ventana, nombre: str) -> tuple[int, int]:
        """Donde la dejaste la última vez, siempre (pedido 2026-10-30), si ese monitor sigue conectado. La primera
        vez: un lugar que no pise nada (chat, orbe, tarjetas ni otras ventanas), pegada a lo que ya está abierto o
        junto al orbe; si nada sirve, busca un hueco (geometria.lugar_libre)."""
        ancho, alto = ventana.width(), ventana.height()
        guardado = self.estado.leer().get(nombre)
        guardado = tuple(guardado) if isinstance(guardado, list) and len(guardado) == 2 and all(
            isinstance(v, int) for v in guardado) else None
        if guardado and self.qt.screenAt(QPoint(guardado[0] + ancho // 2, guardado[1] + 40)):
            return guardado
        pantalla = self.qt.screenAt(self.orbe.geometry().center()) or self.qt.primaryScreen()
        vecinos = ([self.panel] if self.panel.isVisible() else []) + [
            v for n, v in self.ventanas.items() if n != nombre and v.isVisible()]
        ocupados = [self._visible(v) for v in vecinos]
        if self.orbe.isVisible():
            ocupados.append(self.orbe.geometry().adjusted(35, 35, -35, -35))  # la esfera, no su ventana de 160 px
        if self.tarjetas.widgets.isVisible():
            ocupados.append(self._visible(self.tarjetas.widgets))
        area = pantalla.availableGeometry()
        candidatos = []
        for vecino in vecinos:
            candidatos += [al_lado(vecino.geometry(), area, ancho, alto), *alrededor(vecino.geometry(), ancho, alto)]
        destino = destino_panel(self.orbe.geometry(), area, ancho, alto)
        candidatos.append((destino.x(), destino.y()))
        return lugar_libre(ancho, alto, ocupados, area, candidatos, getattr(ventana, "margen", SOMBRA))

    def abrir_ajustes(self) -> None:
        if self.ventana_ajustes is None:
            from axiom.hud.ajustes import VentanaAjustes

            self.ventana_ajustes = VentanaAjustes(self.app.raiz)
            self.ventana_ajustes.guardado.connect(lambda: nucleo.llamar(self.app, self.app.aplicar_ajustes()))
            self.ventana_ajustes.guardado.connect(lambda: self.orbe.configurar(config.cargar(self.app.raiz).get("hud", {})))
            self.ventana_ajustes.guardado.connect(self.tarjetas.aplicar)
            self.ventana_ajustes.guardado.connect(self.botones.aplicar_acciones)
            self.ventana_ajustes.guardado.connect(self._atajo_tras_guardar)
        self.cerrar()  # el panel va siempre encima: taparía la ventana
        self.ventana_ajustes.abrir()

    # ---------- salir ----------

    def salir(self) -> None:
        """Salir (menú del orbe o bandeja) cierra TODO al instante, aunque esté pensando o hablando:
        antes esperaba a que terminara el pedido en curso."""
        for ventana in (self.orbe, self.panel, self.burbuja, self.ventana_ajustes):
            if ventana is not None:
                ventana.hide()
        self.escritorio.ocultar()
        self.bandeja.ocultar()
        self.atajo.detener()
        self.atajo_hablar.detener()
        self.atajo_esc.detener()
        self._activar_atajo_escuchar(False)
        for atajo in self.atajos.values():
            atajo.detener()
        self.app.cerrar_ya()

    def _atajo_tras_guardar(self) -> None:
        """Si cambiaste el atajo en Configuración, se vuelve a registrar al tiro (la config la relee el núcleo)."""
        cfg = config.cargar(self.app.raiz)
        nuevo = str(config.obtener(cfg, "hud.atajo_escuchar", "ctrl+space") or "").strip()
        if nuevo != self._combo_escuchar:  # contra lo registrado: el núcleo relee app.cfg en su hilo y puede ganar
            self._configurar_atajo_escuchar(nuevo)
        for cual, (clave, defecto, _i, _p) in ATAJOS_EXTRA.items():
            combinacion = str(config.obtener(cfg, clave, defecto) or "").strip()
            if combinacion != self._combos.get(cual):
                self._configurar_atajo(cual, combinacion)

    def _salir_qt(self) -> None:
        self.atajo.detener()
        self.atajo_esc.detener()
        self._activar_atajo_escuchar(False)
        self.bandeja.ocultar()
        self.qt.quit()


def correr_hud(app_factory) -> int:
    """app_factory(oyentes) -> Axiom. El HUD se suscribe antes de que el núcleo arranque."""
    qt = QApplication(sys.argv)
    qt.setQuitOnLastWindowClosed(False)
    qt.setApplicationName("AXIOM")
    icono = Path(__file__).resolve().parents[2] / "assets" / "axiom.ico"  # lo crea tools/crear_lanzador.py
    if icono.exists():
        qt.setWindowIcon(QIcon(str(icono)))
    hud_ref = {}
    app = app_factory([lambda e: hud_ref["hud"].oyente(e) if "hud" in hud_ref else None])
    hud = Hud(qt, app)
    hud_ref["hud"] = hud
    hud.iniciar_nucleo()
    return qt.exec()
