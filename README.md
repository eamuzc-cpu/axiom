<div align="center">

<img src="docs/axiom-orbe.webp" alt="El orbe de AXIOM: escucha, piensa, responde y pide permiso" width="860">

# AXIOM

**Tu asistente de escritorio para Windows, en español. Aplaude dos veces, habla, y lo hace.**

![Windows](https://img.shields.io/badge/Windows-10_y_11-60A5FA?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.12-5EEAD4?style=flat-square)
![Cerebros](https://img.shields.io/badge/cerebros-local_·_Gemini_·_Claude-F0956A?style=flat-square)
[![Licencia](https://img.shields.io/badge/licencia-MIT-FBBF24?style=flat-square)](LICENSE)

[Video en HD](docs/axiom-orbe.mp4) · [Instalar](#instalar) · [Uso diario](#uso-diario) · [Todas las funciones](FUNCIONES_AXIOM.md) · [AXIOM para Android](https://github.com/eamuzc-cpu/axiom-android)

</div>

## Qué hace por ti

| | |
|---|---|
| 🎙️ **Te escucha** | Aplausos, la palabra «AXIOM», un atajo o el chat. La voz se transcribe en tu PC. |
| 🧠 **Piensa con el cerebro que elijas** | Un modelo local, Gemini o Claude. Se cambia hablando: «usa Claude». |
| 🖥️ **Maneja Windows** | Abre apps, mueve ventanas, controla la música, busca archivos y hace clics. |
| 📬 **Se ocupa de lo cotidiano** | Correo, calendario, noticias, recordatorios, rutinas y tus notas de Obsidian. |
| 🎨 **Crea** | Imágenes, videos y música con ComfyUI, en tu propia tarjeta gráfica. |
| 🛡️ **Pregunta antes** | Lo riesgoso (borrar, enviar, instalar) espera tu «sí». |

<div align="center">
<img src="docs/chat-pc.png" alt="Chat de AXIOM: pantalla de inicio, una acción que espera confirmación y la ventana del clima" width="860">
<br><sub>El chat, una acción esperando tu permiso y la ventana del clima. Conversación y datos de ejemplo.</sub>
</div>

## Cómo funciona

```mermaid
flowchart LR
    V["🎙️ Voz, chat o Telegram"] --> T["Transcripción<br>en tu PC"]
    T --> C["🧠 Cerebro<br>local · Gemini · Claude"]
    C --> S{"🛡️ Centinela"}
    S -->|seguro| H["Herramientas de Windows"]
    S -->|riesgoso| P["Te pregunta"]
    P -->|sí| H
    H --> R["🔊 Te responde"]
```

## Instalar

Necesitas Windows 10 u 11 y [uv](https://docs.astral.sh/uv/). Una tarjeta NVIDIA acelera la voz y los modelos locales.

```powershell
git clone https://github.com/eamuzc-cpu/axiom
cd axiom
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
copy .env.example .env   # y completa las claves que uses
.venv\Scripts\python -m axiom --doctor
```

El doctor te dice qué falta. Después abre `Iniciar_AXIOM.bat`. Las rutas de los modelos locales están en
`config/axiom.yaml`: cámbialas por las tuyas.

## También en tu teléfono

<div align="center">
<a href="https://github.com/eamuzc-cpu/axiom-android"><img src="docs/android.png" alt="AXIOM para Android: el orbe, escuchando, escribiendo un pedido y en tema claro" width="860"></a>
<br><sub><a href="https://github.com/eamuzc-cpu/axiom-android">AXIOM para Android</a>, en pruebas. Todavía no se sincroniza con el PC.</sub>
</div>

## Uso diario

1. Abre **AXIOM** desde el menú Inicio (o la barra de tareas si lo anclaste, o `Iniciar_AXIOM.bat`). Aparece un orbe abajo a la derecha y un ícono en la bandeja.
2. Aplaude dos veces. Suena un pitido y el orbe se pone cian.
3. Habla. Cuando te callas ~1 s, transcribe y responde: lo verás en una burbuja junto al orbe y lo oirás.

| Para… | Haz… |
|---|---|
| Abrir el chat | clic en el orbe o **Alt+Espacio** |
| Cambiar de cerebro | selector del panel, menú de la bandeja, o di "Axi, modo local / usa Claude / cámbiate a Gemini" |
| Hablar sin aplaudir | botón del micrófono en el panel |
| Que no reaccione a palmadas (reuniones, música) | botón de pausa del panel o "Pausar micrófono" en la bandeja |
| Confirmar una acción riesgosa | botones Sí/No de la burbuja o el panel, o di "sí" / "no" |
| Mover el orbe | arrástralo; recuerda la posición |
| Acciones de un toque (captura, silenciar, pausa, modos de trabajo, bloquear) | fila de íconos sobre el cuadro de escribir del chat; cuáles se ven se elige en Configuración → General → Botones rápidos. **Modos:** dile «guarda el modo trabajo con Chrome, Obsidian y Steam» y el botón del maletín lo abre de una vez |
| Agrandar o achicar el chat | arrastra cualquier borde o esquina (la marca de puntos está en la esquina lejos del orbe); recuerda el tamaño |
| Esconder el orbe (sigue escuchando) | clic derecho en el orbe → Ocultar orbe. Vuelve con doble clic en el ícono de la bandeja o abriendo AXIOM otra vez |
| Cambiar micrófono, voz, modelos, claves… | engranaje del panel, o bandeja → Configuración… |
| Que pregunte, lo haga solo o no haga nada riesgoso | ícono junto a enviar en el panel (**?** ámbar = Consulta, **rayo** rojo = Automático, **candado** gris = Restringido), bandeja → Permisos, o Configuración → General |
| Ver qué modelos tienes y cuánto usaste cada uno | Configuración → Cerebros (lista en vivo de tu clave de Google y gráficos de uso) |
| Salir | bandeja → Salir |

**El orbe** es un enjambre de 600 partículas: verde = local, azul = Gemini, coral = Claude.
Ondas cian = escuchando, anillo girando = transcribiendo, partículas orbitando = pensando, superficie que late = hablando,
disco ámbar = espera tu confirmación, estallido rojo = error, gris y caído = micrófono en pausa.
Al abrir se arma volando; al ocultarlo se apaga hacia afuera. El puntero aparta las partículas.
¿Prefieres la esfera de antes? Configuración → General → Orbe → Clásico.

## Primera vez (10 minutos)

1. Crea el lanzador: `.venv\Scripts\python tools\crear_lanzador.py`. Se abre una carpeta: clic derecho en AXIOM → Anclar a la barra de tareas.
2. Abre AXIOM → engranaje → **Voz**: elige tu micrófono, pulsa **Probar** (habla y mira la barra) y luego **Calibrar palmadas** (aplaude dos veces, espera, repite 3-4 veces). **Guardar**.
3. Opcional, en la misma ventana: "Arrancar AXIOM con Windows".
4. Si algo no anda: `.venv\Scripts\python -m axiom --doctor`

## Qué puede hacer

Controlar Windows (apps, volumen, ventanas, PowerShell), archivos, buscar y leer
la web, manejar Chrome (`navegar`), ver la pantalla y hacer clics, generar
imágenes en ComfyUI (Z-Image), leer PDF/Word/Excel, correo, GitHub, recordar
conversaciones pasadas, buscar en tus notas de Obsidian y anotar, y programar
recordatorios ("todos los días a las 9 recuérdame…"). Con el cerebro Claude,
además todo lo de Claude Code.

Toda acción riesgosa (borrar, escribir, clics, enviar correo, navegar) pide tu
confirmación. Las reglas están en `config/centinela.yaml`.

### Claude Code y modo centinela (por Telegram)

Una vez: `.venv\Scripts\python.exe -m axiom.claude_code instalar` (agrega los
ganchos de AXIOM a `~/.claude/settings.json`, con respaldo
`settings.json.antes-de-axiom`; valen para las sesiones que abras después).

- **Te avisa** cuando Claude Code termina, pide permiso o se detiene por un error
  (límite de uso, sin conexión): captura de pantalla + frase de AXIOM + la
  respuesta. Por Telegram si estás lejos (3 min sin teclado ni mouse), en modo
  centinela o si el pedido vino de Telegram; si estás al frente, burbuja del HUD.
- **Le escribe**: «dile a Claude que corra los tests», `/claude <texto>` o
  responder (reply) a un aviso: AXIOM lo escribe en su terminal y aprieta Enter,
  aunque la ventana esté minimizada. Permisos con botones Sí / No.
  `/claude` (sesiones), `/progreso`, `/ver` (pantalla), `/tecla esc`, `/usar 2`.
  Si no sabe a qué sesión, pregunta: contesta «2», «la dos», «nueva» o «no».
  Un número suelto sin contexto ya no va al cerebro: AXIOM pregunta a qué te refieres.
- **Abre sesiones nuevas**: `/nueva`, `/nueva ventas: haz una lista de…` o
  «abre Claude Code en ventas y dile que…». Se abre en su propia ventana (no se
  cierra con AXIOM), acepta la pregunta de confianza de la carpeta y queda como
  la sesión actual. Sin carpeta va a `Documentos\AXIOM\Encargos`. Si los ganchos
  globales no están instalados, la sesión trae los suyos (`--settings`).
- **Modo centinela**: «me voy» / «ya volví», `/centinela on|off` o bandeja >
  Modo centinela. Un panel en Telegram que se actualiza solo: Claude Code,
  descargas, copias del Explorador, Steam, ComfyUI (con la imagen) y el PC.
  `/vigilar D:\Juegos` o `/vigilar setup` avisa cuando termina. `/estado` = el panel.

- **Imágenes y videos con ComfyUI** (tu texto va tal cual): `imagen con qwen: …`,
  foto + `edita con flux: …`, `video con ltx: …`, foto + `video con minimax: …`,
  `/flujos` (numerados). Corre tus flujos de ComfyUI tal como los guardas (los
  convierte `npx comfyui-mcp`); un flujo que pide foto no corre sin ella. Si
  ComfyUI está cerrado lo abre; antes suelta la GPU de AXIOM y no usa el modelo
  local mientras ComfyUI esté abierto; después libera VRAM/RAM. Lo que sale
  llega solo a Telegram (videos incluidos).

Todo lo que hace AXIOM, en una lista: `FUNCIONES_AXIOM.md`.

Quitar los ganchos: `python -m axiom.claude_code desinstalar`. Ajustes en
Configuración > General > Claude Code y modo centinela.

## Agregar capacidades

| Qué | Cómo |
|---|---|
| Herramienta Python | copia `plugins/_plantilla.py` a `plugins/mi_cosa.py` y reinicia |
| Habilidad (instrucciones) | carpeta `skills/<nombre>/SKILL.md` con `name` y `description` |
| Servidor MCP | agrégalo a `config/mcp.json` (formato de Claude Code; hay ejemplos en `config/mcp.ejemplo.json`); su riesgo en `mcp_riesgo` |
| Flujo de ComfyUI | expórtalo en formato API, pon `"{{prompt}}"`, `"{{ancho}}"`, `"{{alto}}"`, `"{{seed}}"` y guárdalo en `plugins/comfyui/flujos/` |

## Claves (Configuración → Claves, se guardan en `.env`)

| Clave | Para | Dónde se saca |
|---|---|---|
| Gemini | cerebro Gemini, `navegar` y visión de pantalla | https://aistudio.google.com/apikey (gratis, con cuota diaria) |
| Anthropic | **déjala vacía**: Claude usa tu suscripción de Claude Code. Con clave cobra aparte por uso | https://console.anthropic.com/settings/keys |
| Telegram | control remoto | @BotFather en Telegram (`/newbot`) |
| Correo | leer y enviar correo | contraseña de aplicación: https://myaccount.google.com/apppasswords |
| GitHub | más cuota y comentar | https://github.com/settings/tokens |

Lo que cambias en Configuración queda en `config/ajustes.yaml` y manda sobre `config/axiom.yaml` (los valores por defecto). Borrar `ajustes.yaml` vuelve todo a fábrica.

## Problemas

- **No detecta las palmadas / se dispara solo:** recalibra (paso 2). Si se dispara con música, sube "Agudos mínimos".
- **Transcribe mal:** elige un micrófono más cercano y pruébalo (Configuración → Voz). La transcripción usa la GPU; si ves `small (cpu, respaldo)` en el registro, la GPU falló: corre `--doctor`.
- **Con audífonos Bluetooth la música suena como llamada:** es Windows al abrir su micrófono. Usa otro micrófono para AXIOM o pausa el micrófono.
- **Apagaste los audífonos:** AXIOM reintenta el micrófono cada 5 s. Si quedó en otro, pulsa Guardar en Configuración.
- **Algo falló o AXIOM se cerró:** Configuración → **Registro** (marca "Solo errores"). Toca Copiar y pégaselo a Claude, o dile «revisa el registro de AXIOM» (`logs\registro.log`; ahí quedan también las caídas, con dónde estaba cada parte).
- **No pasa nada al abrir:** `AXIOM_consola.bat` muestra todo en pantalla; también `logs\salida.log`.
- **Alt+Espacio no abre:** otra app lo usa (ej. PowerToys Run). Usa el orbe o la bandeja.
- **Algo raro en general:** `.venv\Scripts\python -m axiom --doctor`

## Pruebas

```powershell
.venv\Scripts\python -m pytest -q                                
.venv\Scripts\python -m axiom --cerebro local --una "¿qué hora es?"  # un pedido sin voz
```

## Licencia

El código propio de AXIOM es libre, con licencia [MIT](LICENSE). El código de terceros conserva la suya: ver
[`licencias/`](licencias/LEEME.md) y [`skills/hermes/`](skills/hermes/README.md). PyQt6 se instala aparte y es GPL v3:
si distribuyes AXIOM empaquetado junto con PyQt6, ese paquete debe cumplir la GPL.
