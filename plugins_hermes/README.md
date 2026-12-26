# Plugins de Hermes Agent

Copia aquí la carpeta de un plugin general de Hermes (`plugin.yaml` + `__init__.py` con `register(ctx)`) y reinicia
AXIOM. Sus herramientas pasan por el Centinela con el riesgo `axiom_riesgo` del `plugin.yaml` (si no lo trae:
«preguntar»). Corren dentro de AXIOM: instala solo los que hayas leído. Detalle en `axiom/plugins_hermes.py` y en la
sección 15 de `FUNCIONES_AXIOM.md`.
