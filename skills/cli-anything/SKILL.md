---
name: cli-anything
description: Usar programas de escritorio (GIMP, Blender, LibreOffice, Inkscape, Audacity, OBS, Obsidian...) por línea de comandos con los CLIs de CLI-Anything.
---
# Programas de escritorio vía CLI-Anything

CLI-Anything (github.com/HKUDS/CLI-Anything) da a cada programa un comando
`cli-anything-<programa>` con salida JSON, pensado para agentes. Usa el
software real por debajo, así que el resultado es el mismo que hacerlo a mano.

1. ¿Ya está instalado? `powershell` con `Get-Command cli-anything-* | Select-Object Name`.
2. Si no está: busca en el hub con `cli-anything-hub search <programa>`. Si el
   hub no existe, propón instalarlo (`pip install cli-anything-hub`) y espera el sí
   del usuario: instalar paquetes siempre pasa por confirmación.
3. Aprende el comando antes de usarlo: `cli-anything-<programa> --help` y el
   `--help` del subcomando que necesites. No adivines opciones.
4. Ejecuta siempre con `--json` y lee el resultado antes del siguiente paso.
5. Los comandos que crean o modifican archivos piden confirmación (Centinela).
   Dile al usuario qué archivo se va a tocar.

Ejemplo: `cli-anything-gimp --json layer add -n "Fondo" --type solid --color "#1a1a2e"`
