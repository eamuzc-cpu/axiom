@echo off
rem AXIOM 2: doble clic. Aparece el orbe abajo a la derecha y el icono en la bandeja.
rem Sin ventana de consola; lo que se imprimiria queda en logs\salida.log.
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" -m axiom %*
