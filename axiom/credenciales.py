"""Contraseñas de sitios para «navegar», aisladas del modelo (patrón de Meta Muse y ChatGPT Dots).

- Viven en el Administrador de credenciales de Windows (cifradas con tu cuenta de Windows) como «AXIOM:<dominio>».
- Se guardan con el diálogo de Windows, nunca por el chat (lo que escribes en el chat pasa por el modelo y la nube).
- Al navegar, browser-use recibe marcadores (x_falabella_com_usuario / x_falabella_com_clave): el modelo escribe el
  marcador y browser-use pone la clave real, y solo en ese dominio. El modelo nunca ve la clave."""
import re
from typing import Annotated
from urllib.parse import urlparse

from axiom.herramientas import herramienta

PREFIJO = "AXIOM:"
_NO_ENCONTRADA = 1168  # ERROR_NOT_FOUND
_CANCELADO = 1223  # ERROR_CANCELLED: cerraste el diálogo


def dominio(sitio: str) -> str:
    """«https://www.Falabella.com/cl/login» -> «falabella.com». Sin punto no es un dominio: «» (se pregunta)."""
    sitio = (sitio or "").strip().lower()
    host = urlparse(sitio if "//" in sitio else f"//{sitio}").hostname or ""
    host = host.removeprefix("www.")
    return host if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host) else ""


def marcador(dom: str) -> str:
    return "x_" + re.sub(r"\W", "_", dom)


def guardar(sitio: str, usuario: str, clave: str) -> str:
    import win32cred

    dom = dominio(sitio)
    win32cred.CredWrite({"Type": win32cred.CRED_TYPE_GENERIC, "TargetName": PREFIJO + dom, "UserName": usuario,
                         "CredentialBlob": clave, "Persist": win32cred.CRED_PERSIST_LOCAL_MACHINE,
                         "Comment": "Guardada por AXIOM para navegar"}, 0)
    return dom


def leer(sitio: str) -> tuple[str, str] | None:
    import pywintypes
    import win32cred

    try:
        cred = win32cred.CredRead(PREFIJO + dominio(sitio), win32cred.CRED_TYPE_GENERIC)
    except pywintypes.error as e:
        if e.winerror == _NO_ENCONTRADA:
            return None
        raise
    blob = cred["CredentialBlob"]
    return cred["UserName"] or "", blob.decode("utf-16-le") if isinstance(blob, bytes) else str(blob)


def sitios() -> list[str]:
    import pywintypes
    import win32cred

    try:
        todas = win32cred.CredEnumerate(PREFIJO + "*", 0)
    except pywintypes.error as e:
        if e.winerror == _NO_ENCONTRADA:
            return []
        raise
    return sorted(c["TargetName"].removeprefix(PREFIJO) for c in todas)


def borrar(sitio: str) -> bool:
    import pywintypes
    import win32cred

    try:
        win32cred.CredDelete(PREFIJO + dominio(sitio), win32cred.CRED_TYPE_GENERIC, 0)
        return True
    except pywintypes.error as e:
        if e.winerror == _NO_ENCONTRADA:
            return False
        raise


def pedir(sitio: str) -> bool:
    """El diálogo de Windows para escribir usuario y contraseña (se guardan directo, sin pasar por AXIOM ni el modelo).
    False si lo cerraste."""
    import pywintypes
    import win32cred

    dom = dominio(sitio)
    banderas = (win32cred.CREDUI_FLAGS_GENERIC_CREDENTIALS | win32cred.CREDUI_FLAGS_ALWAYS_SHOW_UI
                | win32cred.CREDUI_FLAGS_DO_NOT_PERSIST)
    info = {"CaptionText": f"AXIOM · {dom}",
            "MessageText": f"Tu usuario y contraseña de {dom}. Quedan en el Administrador de credenciales de Windows; "
                           "el modelo de IA nunca los ve."}
    try:
        usuario, clave, _guardar = win32cred.CredUIPromptForCredentials(dom, 0, None, None, False, banderas, info)
    except pywintypes.error as e:
        if e.winerror == _CANCELADO:
            return False
        raise
    if not clave:
        return False
    guardar(dom, usuario, clave)
    return True


def para_navegar(tarea: str, guardados: list[str] | None = None, leer=leer) -> tuple[dict, str]:
    """(sensitive_data para browser-use, instrucción para la tarea) con las claves de los sitios que la tarea nombra.
    Solo esos: una tarea sobre Falabella no lleva tu clave del banco."""
    texto = (tarea or "").lower()
    datos, pistas = {}, []
    for dom in sitios() if guardados is None else guardados:
        if dom not in texto and dom.split(".")[0] not in texto:
            continue
        cred = leer(dom)
        if not cred:
            continue
        m = marcador(dom)
        valores = {f"{m}_usuario": cred[0], f"{m}_clave": cred[1]}
        datos[f"https://{dom}"] = datos[f"https://*.{dom}"] = valores
        pistas.append(f"en {dom} usa {m}_usuario como usuario y {m}_clave como contraseña")
    if not pistas:
        return {}, ""
    return datos, ("\n\nSi tienes que iniciar sesión: " + "; ".join(pistas) + ". Son marcadores: escríbelos tal cual en "
                   "los campos y el sistema pone el valor real.")


class Credenciales:
    def __init__(self, origen=lambda: "local"):
        self._origen = origen  # el diálogo sale en el PC: desde Telegram no hay nadie para escribir

    @herramienta(riesgo="seguro")
    def guardar_contrasena(self, sitio: Annotated[str, "Dominio del sitio, ej. falabella.com o bancoestado.cl"]) -> str:
        """Abre el diálogo de Windows para que el usuario escriba su usuario y contraseña de un sitio. Quedan en el
        Administrador de credenciales de Windows y navegar los usa para iniciar sesión sin que el modelo los vea.
        Nunca le pidas al usuario que te escriba una contraseña en el chat: usa esto."""
        dom = dominio(sitio)
        if not dom:
            return "Dime el sitio con su dominio (por ejemplo falabella.com o bancoestado.cl)."
        if self._origen() != "local":
            return "La contraseña se escribe en un diálogo de Windows en el PC: pídemelo cuando estés frente a él."
        return (f"Listo: guardé tu usuario y contraseña de {dom} en Windows. Al navegar los uso sin verlos."
                if pedir(dom) else f"No guardé nada para {dom} (cerraste el diálogo).")

    @herramienta(riesgo="seguro")
    def contrasenas_guardadas(self) -> str:
        """Los sitios con usuario y contraseña guardados para navegar (solo los nombres; las claves nunca se muestran)."""
        guardados = sitios()
        return ("Tengo claves guardadas de: " + ", ".join(guardados) + ".") if guardados else \
            "No hay contraseñas guardadas. Se guardan con guardar_contrasena (diálogo de Windows)."

    @herramienta(riesgo="preguntar")
    def olvidar_contrasena(self, sitio: Annotated[str, "Dominio del sitio, ej. falabella.com"]) -> str:
        """Borra del Administrador de credenciales de Windows el usuario y la contraseña guardados de un sitio."""
        return f"Borré la clave de {dominio(sitio)}." if borrar(sitio) else f"No había clave guardada de {sitio}."
