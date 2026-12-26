@echo off
rem Guarda los cambios en git y copia un respaldo (codigo + claves + ajustes) a Documents\respaldos.
cd /d "%~dp0"
git add -A
git -c user.name=AXIOM -c user.email=axiom@local commit -m "respaldo %date% %time%" >nul 2>&1
if not exist "%USERPROFILE%\Documents\respaldos" mkdir "%USERPROFILE%\Documents\respaldos"
git bundle create "%USERPROFILE%\Documents\respaldos\axiom2-%date:~-4%%date:~3,2%%date:~0,2%.bundle" --all
copy /y .env "%USERPROFILE%\Documents\respaldos\" >nul
copy /y config\ajustes.yaml "%USERPROFILE%\Documents\respaldos\" >nul
echo Listo: respaldo en %USERPROFILE%\Documents\respaldos
pause
