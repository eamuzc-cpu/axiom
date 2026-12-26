"""Perfiles de rendimiento del PC: plan de energía de Windows + límite de potencia de la GPU NVIDIA, y el modo gamer.

    silencioso   plan Economizador · GPU al mínimo (en este PC 150 W): para dormir o trabajar callado
    equilibrado  plan Equilibrado · GPU a su valor normal (180 W) · sale del modo gamer y devuelve todo como estaba
    maximo       plan Máximo rendimiento · GPU al máximo (198 W): para entrenar o renderizar
    gamer        lo de máximo, y además libera el PC para el juego: apaga el modelo local de AXIOM y suelta Gemma y
                 Whisper (~10 GB de VRAM; mientras juegas la voz la transcribe Gemini), esconde el orbe y sus
                 ventanas, pausa las tarjetas y los avisos de bienestar, apaga los globos de Windows y cierra las apps
                 de fondo de hud.cerrar_en_juego (OneDrive…). Al volver a «equilibrado», todo vuelve como estaba.

El plan de energía se cambia sin permisos. El límite de la GPU necesita administrador: Windows pregunta (UAC) cada
vez; si dices que no, cambia solo el plan. El límite vuelve al normal al reiniciar el PC."""
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Annotated, Literal

from axiom import rendimiento
from axiom.herramientas import herramienta

ECONOMIZADOR, EQUILIBRADO = "a1841308-3541-4fab-bc81-f71556f20b4a", "381b4222-f694-41f0-9685-ff5bb260df2e"
ALTO, MAXIMO = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c", "e9a42b02-d5df-448d-aa00-03f14749eb61"
PLAN = {"silencioso": ECONOMIZADOR, "equilibrado": EQUILIBRADO, "maximo": MAXIMO, "gamer": MAXIMO}
_NOMBRE = {"silencioso": "silencioso", "equilibrado": "equilibrado", "maximo": "máximo", "gamer": "gamer"}
_TOAST = r"Software\Microsoft\Windows\CurrentVersion\PushNotifications"


def _ocultos(args: list[str], segundos: int = 15) -> subprocess.CompletedProcess:
    # «oem»: powercfg escribe en la página de códigos de la consola (con utf-8, «Máximo» salía «M�ximo»).
    return subprocess.run(args, capture_output=True, text=True, encoding="oem", errors="replace", timeout=segundos,
                          creationflags=subprocess.CREATE_NO_WINDOW)


def leer_planes(salida: str) -> tuple[dict[str, str], str | None]:
    """powercfg /list -> ({guid: nombre}, guid activo)."""
    planes, activo = {}, None
    for m in re.finditer(r"([0-9a-f]{8}-[0-9a-f-]{27})\s+\(([^)]+)\)(\s*\*)?", salida, re.I):
        planes[m.group(1).lower()] = m.group(2)
        if m.group(3):
            activo = m.group(1).lower()
    return planes, activo


def plan_para(perfil: str, planes: dict[str, str]) -> str | None:
    """El plan de ese perfil; si «Máximo rendimiento» no está (Windows lo esconde en muchos PC), «Alto rendimiento»."""
    guid = PLAN[perfil]
    if guid in planes:
        return guid
    if guid == MAXIMO and ALTO in planes:
        return ALTO
    return EQUILIBRADO if EQUILIBRADO in planes else None


def watts_para(perfil: str, minimo: float, normal: float, maximo: float) -> int:
    return round({"silencioso": minimo, "equilibrado": normal}.get(perfil, maximo))


def _limites_gpu() -> tuple[float, float, float] | None:
    try:
        salida = _ocultos(["nvidia-smi", "--query-gpu=power.min_limit,power.default_limit,power.max_limit",
                           "--format=csv,noheader,nounits"]).stdout
        minimo, normal, maximo = (float(v) for v in salida.strip().splitlines()[0].split(","))
        return minimo, normal, maximo
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def _como_admin(exe: str, parametros: str, espera_s: int = 30) -> int:
    """Corre un programa como administrador (Windows muestra el UAC) y devuelve su código de salida."""
    import ctypes

    if ctypes.windll.shell32.IsUserAnAdmin():
        return _ocultos([exe, *parametros.split()]).returncode
    import win32event
    import win32process
    from win32com.shell import shell, shellcon

    info = shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS, lpVerb="runas", lpFile=exe,
                                lpParameters=parametros, nShow=0)
    win32event.WaitForSingleObject(info["hProcess"], espera_s * 1000)
    return win32process.GetExitCodeProcess(info["hProcess"])


def poner_limite_gpu(watts: int) -> str:
    import shutil

    exe = shutil.which("nvidia-smi")
    if exe is None:
        return "no encontré nvidia-smi: la GPU quedó igual"
    try:
        codigo = _como_admin(exe, f"-pl {watts}")
    except Exception as e:  # 1223 = el usuario dijo «No» en el UAC
        return "la GPU quedó igual (no diste permiso de administrador)" if "1223" in str(e) else f"la GPU quedó igual ({e})"
    return f"GPU a {watts} W" if codigo == 0 else f"la GPU quedó igual (nvidia-smi devolvió {codigo})"


def _globos_de_windows(activos: int | None = None) -> int:
    """Los avisos emergentes de Windows (ToastEnabled): devuelve cómo estaban; con activos, los cambia."""
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _TOAST) as clave:
        try:
            antes = int(winreg.QueryValueEx(clave, "ToastEnabled")[0])
        except OSError:
            antes = 1
        if activos is not None:
            winreg.SetValueEx(clave, "ToastEnabled", 0, winreg.REG_DWORD, int(activos))
    return antes


class PerfilPC:
    def __init__(self, app, estado: Path | None = None):
        self._app = app
        self._ruta = estado or app.raiz / "data" / "perfil_pc.json"

    def _leer(self) -> dict:
        try:
            return json.loads(self._ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _guardar(self, estado: dict) -> None:
        self._ruta.parent.mkdir(parents=True, exist_ok=True)
        self._ruta.write_text(json.dumps(estado, ensure_ascii=False, indent=1), encoding="utf-8")

    @property
    def en_juego(self) -> bool:
        return self._leer().get("perfil") == "gamer"

    @herramienta(riesgo="vigilar")
    async def perfil_rendimiento(self, perfil: Annotated[Literal["silencioso", "equilibrado", "maximo", "gamer"],
                                                         "silencioso (dormir), equilibrado (normal), maximo (entrenar o "
                                                         "renderizar) o gamer (jugar: libera CPU, VRAM y pantalla)"]) -> str:
        """Cambia el perfil de rendimiento del PC: plan de energía de Windows y límite de potencia de la GPU NVIDIA.
        «gamer» además libera VRAM (apaga los modelos de AXIOM), esconde el orbe, pausa avisos y cierra apps de fondo;
        «equilibrado» lo deshace todo. La GPU pide permiso de administrador (Windows lo pregunta)."""
        import asyncio

        estado = self._leer()
        hechos = []
        planes, activo = leer_planes(_ocultos(["powercfg", "/list"]).stdout)
        guid = plan_para(perfil, planes)
        if guid and guid != activo:
            _ocultos(["powercfg", "/setactive", guid])
        if guid:
            hechos.append(f"plan «{planes.get(guid, guid)}»")
        limites = _limites_gpu()
        if limites:
            hechos.append(await asyncio.to_thread(poner_limite_gpu, watts_para(perfil, *limites)))
        if perfil == "gamer" and estado.get("perfil") != "gamer":
            hechos += await self._entrar_al_juego(estado)
        elif perfil != "gamer" and estado.get("perfil") == "gamer":
            hechos += await self._salir_del_juego(estado)
        estado["perfil"] = perfil
        self._guardar(estado)
        return f"Modo {_NOMBRE[perfil]}: " + "; ".join(hechos) + "."

    async def _entrar_al_juego(self, estado: dict) -> list[str]:
        import asyncio

        import psutil

        app, hechos = self._app, []
        local = app._cerebros.get("local")
        if local is not None and hasattr(local, "detener_servidor"):
            await asyncio.to_thread(local.detener_servidor)  # el chat no se pierde (vive en AXIOM)
            hechos.append("apagué el modelo local")
        if app.stt is not None:
            estado["motor_antes"] = app.stt.motor
            if app.stt.motor == "gemma-audio":
                app.stt.soltar_gemma()
                app.stt.motor = "gemini" if os.environ.get("GEMINI_API_KEY") else "local"
            app.stt.soltar_whisper()
            hechos.append("solté la VRAM de la voz (mientras juegas transcribe Gemini)")
        if getattr(app, "voz", None) is not None:
            app.voz.sin_gpu = True
            if app.voz.soltar_gpu():
                hechos.append("la voz de AXIOM pasa a la CPU mientras juegas")
        if getattr(app, "vision_local", None) is not None and app.vision_local.soltar():
            hechos.append("apagué MiniCPM (cámaras)")
        cerrados = []
        nombres = {n.lower() for n in (app.cfg.get("hud", {}).get("cerrar_en_juego") or [])}
        for proceso in psutil.process_iter(["name", "exe"]):
            if (proceso.info["name"] or "").lower() in nombres:
                try:
                    cerrados.append(proceso.info["exe"])
                    proceso.terminate()
                except psutil.Error:
                    pass
        estado["cerrados"] = sorted({c for c in cerrados if c})
        if estado["cerrados"]:
            hechos.append(f"cerré {', '.join(Path(c).stem for c in estado['cerrados'])}")
        estado["globos_antes"] = _globos_de_windows(0)
        rendimiento.modo_juego = True  # tarjetas y ventanas en vivo sin leer nada
        app.bus.emitir("modo_juego", activo=True)  # el HUD esconde el orbe y sus ventanas
        hechos.append("escondí el orbe y pausé avisos (F9 y las palmadas siguen escuchando)")
        return hechos

    async def _salir_del_juego(self, estado: dict) -> list[str]:
        import asyncio

        app, hechos = self._app, []
        rendimiento.modo_juego = False
        app.bus.emitir("modo_juego", activo=False)
        if "globos_antes" in estado:
            _globos_de_windows(estado.pop("globos_antes"))
        motor = estado.pop("motor_antes", None)
        if app.stt is not None and motor and motor != app.stt.motor:
            app.stt.motor = motor
            if motor == "gemma-audio":
                await asyncio.to_thread(app._gpu_para_gemma)
                app.stt.precargar_gemma()  # vuelve a cargar en segundo plano
        if getattr(app, "voz", None) is not None:
            app.voz.sin_gpu = False  # Kokoro o Qwen vuelven a la GPU en el próximo pedido (regla de la VRAM)
        for exe in estado.pop("cerrados", []):
            try:
                os.startfile(exe)
            except OSError:
                pass
        hechos.append("volví a mostrar el orbe y la voz quedó como estaba")
        return hechos
