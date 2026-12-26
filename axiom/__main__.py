"""python -m axiom              HUD (orbe + panel + bandeja); por defecto
   python -m axiom --consola    solo terminal
   python -m axiom --una "..."  un pedido de texto y termina (pruebas)
   python -m axiom --doctor     revisa que todo esté instalado y configurado"""
import argparse
import asyncio
import os
import sys
from pathlib import Path

from axiom import EVENTO_MOSTRAR

RAIZ = Path(__file__).resolve().parents[1]


def _salida_a_log() -> None:
    """Con pythonw no hay consola: lo que se imprime y los errores van a logs/salida.log."""
    if sys.stdout is None or sys.stderr is None:
        (RAIZ / "logs").mkdir(exist_ok=True)
        sys.stdout = sys.stderr = open(RAIZ / "logs" / "salida.log", "a", encoding="utf-8", buffering=1)
        _sin_ventanas_de_consola()
    else:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if sys.stdin:
            sys.stdin.reconfigure(encoding="utf-8-sig", errors="replace")  # sin esto, un BOM ensucia el primer comando
        os.system("")  # activa colores ANSI en la consola clásica de Windows


def _sin_ventanas_de_consola() -> None:
    """Sin consola propia, Windows abre una ventana negra para cada programa de consola que AXIOM
    lanza: claude.exe (el SDK de Claude no lo oculta), ffmpeg al hablar, PowerShell, nvidia-smi.
    Todo pasa por subprocess.Popen (también anyio/asyncio), así que se oculta ahí, una vez."""
    import subprocess

    original = subprocess.Popen.__init__
    propia = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_CONSOLE

    def iniciar(self, *args, creationflags=0, **kwargs):
        if not creationflags & propia:  # quien pide su propia consola la conserva
            creationflags |= subprocess.CREATE_NO_WINDOW
        original(self, *args, creationflags=creationflags, **kwargs)

    subprocess.Popen.__init__ = iniciar


_CANDADO = None


def _ya_corriendo() -> bool:
    """Mutex con nombre de Windows: dos AXIOM pelearían por el micrófono y el atajo."""
    global _CANDADO
    import ctypes

    _CANDADO = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\AXIOM2")
    return ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS


def main() -> None:
    _salida_a_log()
    p = argparse.ArgumentParser(prog="axiom")
    p.add_argument("--cerebro", help="local | gemini | claude (por defecto, el de config/axiom.yaml)")
    p.add_argument("--consola", action="store_true", help="sin HUD: solo terminal")
    p.add_argument("--sin-voz", action="store_true", help="sin micrófono ni habla")
    p.add_argument("--una", metavar="PEDIDO", help="procesa un pedido de texto y termina (pruebas)")
    p.add_argument("--doctor", action="store_true", help="diagnóstico de instalación y configuración")
    p.add_argument("--inicio-windows", choices=["si", "no"], help="arrancar AXIOM al iniciar sesión en Windows")
    args = p.parse_args()

    if args.doctor:
        from axiom.doctor import doctor

        sys.exit(doctor(RAIZ))
    if args.inicio_windows:
        from axiom.doctor import inicio_windows

        print(inicio_windows(RAIZ, args.inicio_windows == "si"))
        return

    from axiom.app import Axiom
    from axiom.consola import consola

    if not args.una and _ya_corriendo():
        import ctypes

        # El lanzador abierto otra vez muestra el orbe del AXIOM que ya corre (aunque esté oculto).
        evento = ctypes.windll.kernel32.OpenEventW(0x0002, False, EVENTO_MOSTRAR)  # EVENT_MODIFY_STATE
        if evento:
            ctypes.windll.kernel32.SetEvent(evento)
        else:
            ctypes.windll.user32.MessageBoxW(None, "AXIOM ya está abierto (en una consola).", "AXIOM", 0x40)
        return
    con_voz = not (args.sin_voz or args.una)
    if args.una:
        app = Axiom(RAIZ, cerebro=args.cerebro, con_voz=False, oyentes=[consola])

        async def una_vez():
            await app.iniciar_servicios()
            try:
                await app.procesar(args.una)
            finally:
                await app.cerrar_servicios()

        asyncio.run(una_vez())
    elif args.consola:
        asyncio.run(Axiom(RAIZ, cerebro=args.cerebro, con_voz=con_voz, oyentes=[consola]).correr())
    else:
        from axiom.hud.hud import correr_hud

        sys.exit(correr_hud(lambda oyentes: Axiom(RAIZ, cerebro=args.cerebro, con_voz=con_voz, oyentes=[consola, *oyentes])))


if __name__ == "__main__":
    main()
