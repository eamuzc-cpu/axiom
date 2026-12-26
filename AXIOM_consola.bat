@echo off
rem AXIOM en modo consola (sin HUD): util para ver todo lo que pasa o depurar.
cd /d "%~dp0"
title AXIOM - consola
".venv\Scripts\python.exe" -m axiom --consola %*
pause
