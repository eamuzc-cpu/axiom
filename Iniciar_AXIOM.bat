@echo off
rem AXIOM: doble clic. Aparece el orbe abajo a la derecha y el icono en la bandeja.
rem Sin ventana de consola; lo que se imprimiria queda en logs\salida.log.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m axiom %*
