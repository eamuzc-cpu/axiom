---
name: agent-desktop
description: Lee y maneja apps de Windows por su árbol de accesibilidad (botones, campos, menús) con ver_app y actuar_app. Úsala cuando buscar_elemento no encuentra un botón por nombre y hace falta mirar la app sin captura de pantalla.
---
# Escritorio por árbol de accesibilidad

Dos herramientas, en este orden:

1. `ver_app(app)` lee la ventana. Devuelve elementos con su `ref`, por ejemplo `@s8f3k2p9:e12`. Si ya sabes el nombre del elemento, usa `ver_app(app, buscar="Guardar")`.
2. `actuar_app(ref, accion, texto)` actúa sobre un elemento. Acciones: `click`, `toggle`, `expand`, `collapse`, `set-value`, `type`. `set-value` y `type` necesitan `texto`.

## Reglas

- Las refs valen solo para la lectura que las produjo. Si cambió la pantalla, vuelve a llamar `ver_app` antes de actuar.
- Después de cada acción, llama `ver_app` para confirmar el resultado.
- Si el resultado trae `retry` distinto de `safe`, la acción pudo ocurrir. No la repitas: lee primero el estado real.
- `AMBIGUOUS_TARGET`: hay varios elementos idénticos. No insistas con la misma ref; usa `ver_app` con `buscar` para afinar, o pregunta al usuario.
- `STALE_REF`: la ref ya no existe. Vuelve a leer la app.
- Una ventana minimizada no responde a acciones. Dile al usuario que la restaure; no la cambies de primer plano sin pedirlo.
- Para una app que AXIOM ya maneja con `buscar_elemento`, usa ese camino: es más rápido.
