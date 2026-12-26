"""Redactar y enviar correos con la ventana de correo a la vista.

Un solo borrador, compartido: el cerebro lo escribe (redactar_correo), la ventana lo muestra y tú lo editas ahí
(cada cambio se guarda aquí). Para enviarlo: el botón «Enviar» de la ventana, o pedirle a AXIOM «envíalo»
(enviar_borrador), que envía lo que esté en la ventana, con tus cambios. Enviar pasa por los permisos (Centinela)."""
import threading
from dataclasses import replace
from typing import Annotated

from axiom import google_cuenta
from axiom.gmail_api import Borrador, destinatarios_validos, enviar, leer, respuesta_a
from axiom.herramientas import herramienta


class Redaccion:
    def __init__(self, bus):
        self._bus = bus
        self._candado = threading.Lock()  # la ventana (hilo de Qt) y el núcleo lo tocan a la vez
        self._actual: Borrador | None = None

    def actual(self) -> Borrador | None:
        with self._candado:
            return replace(self._actual) if self._actual else None

    def poner(self, borrador: Borrador | None) -> None:
        with self._candado:
            self._actual = replace(borrador) if borrador else None

    def editar(self, **cambios) -> None:
        """La ventana guarda aquí cada cambio que escribes."""
        with self._candado:
            self._actual = replace(self._actual or Borrador(), **cambios)

    @herramienta(riesgo="seguro")
    def redactar_correo(self, para: Annotated[str, "Dirección o direcciones de correo, separadas por coma"],
                        asunto: Annotated[str, "Asunto del correo"],
                        cuerpo: Annotated[str, "El texto completo del correo, listo para enviar"],
                        cc: Annotated[str, "Con copia (opcional)"] = "",
                        en_respuesta_a: Annotated[str, "Id del correo que se responde (de buscar_gmail), si es "
                                                       "una respuesta; vacío si es nuevo"] = "") -> str:
        """Escribe un correo y lo pone en la ventana de correo para que el usuario lo revise y edite. No lo envía:
        se envía con el botón Enviar de la ventana o, si el usuario lo pide, con enviar_borrador."""
        if en_respuesta_a:
            original = leer(google_cuenta.servicio("gmail", "v1"), en_respuesta_a)
            borrador = replace(respuesta_a(original, cuerpo), **({"para": para} if para else {}),
                               **({"asunto": asunto} if asunto else {}), cc=cc)
        else:
            borrador = Borrador(para, asunto, cuerpo, cc)
        self.poner(borrador)
        self._bus.emitir("ventana", nombre="correo", accion="redactar")
        aviso = "" if destinatarios_validos(borrador.para) else " Ojo: falta una dirección de correo válida en «Para»."
        return ("Borrador listo en la ventana de correo: el usuario puede editarlo y apretar Enviar, o pedirte que "
                "lo envíes." + aviso)

    @herramienta(riesgo="preguntar")
    def enviar_borrador(self) -> str:
        """Envía el borrador que está en la ventana de correo, con los cambios que el usuario le haya hecho.
        Úsala solo cuando el usuario pida enviarlo."""
        borrador = self.actual()
        if borrador is None or not (borrador.para or borrador.cuerpo):
            return "No hay ningún borrador para enviar. Primero redáctalo con redactar_correo."
        google_cuenta.exigir_envio()
        enviar(google_cuenta.servicio("gmail", "v1"), borrador)
        self.poner(None)
        self._bus.emitir("ventana", nombre="correo", accion="enviado", para=borrador.para)
        return f"Enviado a {borrador.para}: «{borrador.asunto}»."
