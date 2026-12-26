---
name: resumen-del-dia
description: Resumen hablado para empezar o cerrar el día (pendientes, recordatorios, correos, lo conversado).
---
# Resumen del día

Junta solo lo que exista; si una herramienta falla o no está configurada, sáltala sin comentarlo.

1. `fecha_hora`.
2. `tareas_programadas`: qué recordatorios quedan hoy.
3. `recordar` con dias=1 y palabras como "pendiente, recordar, mañana, después" para ver qué quedó abierto ayer.
4. `listar_correos` con cantidad=8, si el correo está configurado: solo remitente y asunto de lo importante.
5. `estado_gpu` solo si el usuario trabaja con ComfyUI o modelos locales.

Respuesta: máximo 5 frases, para decir en voz alta. Primero lo urgente. Termina con UNA sugerencia concreta de por dónde empezar.
Si el usuario lo pide, guárdalo con `anotar` en una nota titulada "Resumen AAAA-MM-DD".
