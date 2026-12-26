"""PLANTILLA DE PLUGIN (los archivos que empiezan con _ no se cargan).

Para instalar una herramienta nueva:
  1. Copia este archivo a plugins/<nombre>.py (sin el _ inicial).
  2. Escribe funciones normales con @herramienta. El docstring es lo que el
     modelo lee para decidir cuándo usarla: una frase clara.
  3. Tipa los parámetros (str, int, float, bool, list[str]) y descríbelos con
     Annotated. Los que tienen valor por defecto son opcionales.
  4. Elige el riesgo: seguro | vigilar | preguntar | bloquear, o una función
     (args, centinela) -> nivel si depende de los argumentos.
  5. Devuelve texto. Si falla, lanza una excepción: AXIOM se la muestra al
     modelo para que se corrija.
  6. Reinicia AXIOM. Si usas plugins: [lista] en config/axiom.yaml, agrégalo.

Las dependencias pesadas se importan DENTRO de la función: si faltan, solo
falla esa herramienta y no el arranque."""
from typing import Annotated

from axiom.herramientas import herramienta


@herramienta(riesgo="seguro")
def saludar(nombre: Annotated[str, "A quién saludar"], efusivo: bool = False) -> str:
    """Saluda a alguien por su nombre."""
    return f"¡¡Hola, {nombre}!!" if efusivo else f"Hola, {nombre}."
