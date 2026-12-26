"""Revisión completa de AXIOM. Uso (desde la carpeta del proyecto):

    .venv\\Scripts\\python -m tools.revision                       todas las áreas
    .venv\\Scripts\\python -m tools.revision --areas entorno,centinela
    .venv\\Scripts\\python -m tools.revision --filtro "portapapeles"
    .venv\\Scripts\\python -m tools.revision --lista

Cada prueba termina en ✓ (bien), ✗ (falla), · (omitida: falta algo en este PC) o ☝ (solo una persona puede
probarla). Mira base.py para saber qué NO hace nunca (apagar, bloquear, mandar mensajes...)."""
import argparse
import importlib
import sys

from tools.revision import base

AREAS = ["entorno", "centinela", "config", "archivos", "escritorio", "sistema", "web", "pantalla",
         "nucleo", "cerebros", "voz", "hud", "proceso"]
MODULOS = {"entorno": "a_entorno", "centinela": "b_centinela", "config": "c_config", "archivos": "d_archivos",
           "escritorio": "e_escritorio", "sistema": "f_sistema", "web": "g_web", "pantalla": "h_pantalla",
           "nucleo": "i_nucleo", "cerebros": "j_cerebros", "voz": "k_voz", "hud": "l_hud", "proceso": "m_proceso"}


def main() -> int:
    p = argparse.ArgumentParser(prog="revision")
    p.add_argument("--areas", help=f"coma-separadas: {', '.join(AREAS)}")
    p.add_argument("--filtro", default="", help="solo las pruebas cuyo nombre contenga este texto")
    p.add_argument("--lista", action="store_true", help="solo listar las pruebas")
    args = p.parse_args()
    pedidas = [a.strip() for a in args.areas.split(",")] if args.areas else AREAS
    for a in pedidas:
        if a not in MODULOS:
            print(f"Área desconocida: {a}. Áreas: {', '.join(AREAS)}")
            return 2
        importlib.import_module(f"tools.revision.{MODULOS[a]}")
    if args.lista:
        for area, nombre, _f in base.PRUEBAS:
            if area in pedidas:
                print(f"[{area}] {nombre}")
        return 0
    resultados = base.correr(pedidas, args.filtro)
    print(base.resumen(resultados))
    # Acumula el informe de cada corrida parcial en un solo archivo (una área nueva reemplaza a la anterior).
    base.guardar(resultados)
    return 1 if any(r.estado == "falla" for r in resultados) else 0


if __name__ == "__main__":
    sys.exit(main())
