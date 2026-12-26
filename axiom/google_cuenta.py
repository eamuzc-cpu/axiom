"""Cuenta de Google para AXIOM: Gmail (solo leer) y Calendario (ver y manejar la agenda), con OAuth de escritorio.

Una sola vez:
  1. Credencial de Google Cloud de tipo «ID de cliente OAuth · App de escritorio». AXIOM la toma de
     config/google_client_secret.json (el JSON que descarga Google) o de GOOGLE_CLIENT_ID y GOOGLE_CLIENT_SECRET en .env.
  2. Conectar: Configuración > Claves > Google > «Conectar con Google» (o `python -m axiom.google_cuenta conectar`).
     Se abre el navegador, aceptas, y queda data/google_token.json. Ese archivo es secreto: da acceso a tu correo.
Después el permiso se renueva solo. Si la app sigue en modo «Prueba» en Google Cloud, Google vence el permiso a los
7 días y hay que volver a conectar."""
import json
import os
import sys
from pathlib import Path

from axiom import disco

RAIZ = Path(__file__).resolve().parents[1]
SECRETO = RAIZ / "config" / "google_client_secret.json"
TOKEN = RAIZ / "data" / "google_token.json"
CUENTA = RAIZ / "data" / "google_cuenta.json"  # solo el correo conectado, para mostrarlo sin llamar a Google
ENVIAR = "https://www.googleapis.com/auth/gmail.send"
PERMISOS = ["https://www.googleapis.com/auth/gmail.readonly",  # leer correos; no puede borrar ni marcar
            ENVIAR,  # solo enviar: no puede leer, archivar ni borrar con este permiso
            "https://www.googleapis.com/auth/calendar.events"]  # ver, crear, mover y borrar eventos
COMO_CONECTAR = "En AXIOM: Configuración > Claves > Google > «Conectar con Google»."


class SinConectar(RuntimeError):
    """Falta la credencial o el permiso: el mensaje dice qué hacer."""


def config_cliente() -> dict:
    """La credencial OAuth: el JSON descargado de Google o el ID y el secreto del .env."""
    if SECRETO.exists():
        return json.loads(SECRETO.read_text(encoding="utf-8"))
    cliente, secreto = os.environ.get("GOOGLE_CLIENT_ID", "").strip(), os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    if cliente and secreto:
        return {"installed": {"client_id": cliente, "client_secret": secreto, "redirect_uris": ["http://localhost"],
                              "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                              "token_uri": "https://oauth2.googleapis.com/token"}}
    falta = "el secreto del cliente (GOOGLE_CLIENT_SECRET, empieza con GOCSPX-)" if cliente else "la credencial OAuth"
    raise SinConectar(f"Falta {falta}. Configuración > Claves > Google: pégalo o elige el JSON descargado de Google Cloud.")


def credenciales():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    if not TOKEN.exists():
        raise SinConectar(f"Google no está conectado. {COMO_CONECTAR}")
    # Con los permisos que la conexión YA tiene (los guardados en el token), no con PERMISOS: pedir al renovar uno que
    # no se concedió (gmail.send, agregado después) hace que Google rechace la renovación entera y se caían el
    # calendario y la lectura de correo (visto 2026-10-27). Lo que falte se avisa aparte (faltan_permisos).
    cred = Credentials.from_authorized_user_file(str(TOKEN))
    if not cred.valid:
        if not (cred.expired and cred.refresh_token):
            raise SinConectar(f"El permiso de Google no sirve. {COMO_CONECTAR}")
        try:
            cred.refresh(Request())
        except Exception as e:
            raise SinConectar(f"Google venció o revocó el permiso ({e}). {COMO_CONECTAR}") from e
        disco.escribir(TOKEN, cred.to_json())
    return cred


def faltan_permisos() -> list[str]:
    """Permisos que AXIOM pide ahora y la conexión guardada no tiene (ej. enviar correos, agregado después)."""
    try:
        concedidos = json.loads(TOKEN.read_text(encoding="utf-8")).get("scopes")
    except (OSError, ValueError):
        return []
    return [p for p in PERMISOS if p not in concedidos] if concedidos else []


def exigir_envio() -> None:
    if ENVIAR in faltan_permisos():
        raise SinConectar("Para enviar correos hace falta un permiso nuevo: vuelve a conectar Google una vez. "
                          + COMO_CONECTAR)


_servicios: dict = {}


def servicio(nombre: str, version: str):
    """El cliente de una API (gmail v1, calendar v3), uno por proceso, para el núcleo. Renueva el permiso solo."""
    if (nombre, version) not in _servicios:
        _servicios[(nombre, version)] = nuevo_servicio(nombre, version)
    return _servicios[(nombre, version)]


def nuevo_servicio(nombre: str, version: str):
    """Un cliente propio, para las ventanas que leen en su propio hilo: el de la API no se comparte entre hilos."""
    from googleapiclient.discovery import build

    return build(nombre, version, credentials=credenciales(), cache_discovery=False)


def conectar() -> str:
    """Abre el navegador para que aceptes (5 min de plazo), guarda el permiso y devuelve el correo conectado."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    flujo = InstalledAppFlow.from_client_config(config_cliente(), PERMISOS)
    cred = flujo.run_local_server(port=0, timeout_seconds=300, prompt="consent", open_browser=True,
                                  authorization_prompt_message="Abriendo el navegador para conectar AXIOM con Google…",
                                  success_message="Listo: AXIOM ya puede leer tu Gmail y manejar tu calendario. "
                                                  "Puedes cerrar esta pestaña.")
    if cred is None:
        raise SinConectar("No aceptaste en el navegador a tiempo (5 minutos). Vuelve a intentarlo.")
    TOKEN.parent.mkdir(parents=True, exist_ok=True)
    TOKEN.write_text(cred.to_json(), encoding="utf-8")
    correo = build("gmail", "v1", credentials=cred, cache_discovery=False).users().getProfile(userId="me").execute()["emailAddress"]
    CUENTA.write_text(json.dumps({"correo": correo}), encoding="utf-8")
    _servicios.clear()
    return correo


def desconectar() -> None:
    """Borra el permiso guardado. Para revocarlo también en Google: myaccount.google.com/permissions."""
    for archivo in (TOKEN, CUENTA):
        archivo.unlink(missing_ok=True)
    _servicios.clear()


def estado() -> str:
    """Una línea para Configuración: conectado (con qué correo), listo para conectar, o qué falta."""
    if TOKEN.exists():
        try:
            correo = json.loads(CUENTA.read_text(encoding="utf-8"))["correo"]
        except (OSError, ValueError, KeyError):
            correo = "tu cuenta"
        if faltan_permisos():
            return (f"Conectado como {correo}: leer correo y el calendario funcionan. Para ENVIAR correos falta un "
                    "permiso nuevo: aprieta «Conectar con Google» otra vez y acepta.")
        return f"Conectado como {correo}."
    try:
        config_cliente()
    except SinConectar as e:
        return str(e)
    except (OSError, ValueError) as e:
        return f"El archivo de credenciales no se pudo leer: {e}"
    return "Credencial lista. Falta conectar: aprieta «Conectar con Google» y acepta en el navegador."


if __name__ == "__main__":  # Configuración lo corre en otro proceso: una línea de resultado por la salida
    from dotenv import load_dotenv

    load_dotenv(RAIZ / ".env")
    orden = sys.argv[1] if len(sys.argv) > 1 else "estado"
    try:
        if orden == "conectar":
            print(f"Conectado como {conectar()}.")
        elif orden == "desconectar":
            desconectar()
            print("Desconectado. Para revocarlo también en Google: myaccount.google.com/permissions")
        else:
            print(estado())
    except Exception as e:  # el mensaje llega tal cual a la ventana
        print(f"No se pudo: {e}")
        sys.exit(1)
