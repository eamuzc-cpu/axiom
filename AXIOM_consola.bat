@echo off
rem AXIOM 2 en modo consola (sin HUD): util para ver todo lo que pasa o depurar.
cd /d "%~dp0"
title AXIOM 2 - consola
".venv\Scripts\python.exe" -m axiom --consola %*
pause
