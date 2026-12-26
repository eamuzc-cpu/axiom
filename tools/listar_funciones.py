"""Reescribe la lista de acciones de FUNCIONES_AXIOM.md (entre <!-- acciones:inicio --> y <!-- acciones:fin -->) desde
el registro real de herramientas: todas, por plugin, con su descripción. Correr tras agregar o cambiar herramientas:
  .venv\\Scripts\\python.exe tools\\listar_funciones.py"""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from axiom.app import Axiom  # noqa: E402

INICIO, FIN = "<!-- acciones:inicio -->", "<!-- acciones:fin -->"
RONDA = "2026-10-29"
NUEVAS = {  # las del 2026-10-29 (🆕): Telegram y carpetas, Muse/Dots/Duet e informe de mejoras; renovadas con ✨
    "archivos_seleccionados": "🆕", "crear_rutina": "🆕", "rutinas": "🆕", "borrar_rutina": "🆕",
    "guardar_contrasena": "🆕", "contrasenas_guardadas": "🆕", "olvidar_contrasena": "🆕", "iniciar_dueto": "🆕",
    "terminar_dueto": "🆕", "listar_carpeta": "✨", "buscar_archivos": "✨", "enviar_a_telegram": "✨", "navegar": "✨",
    "crear_encargo": "🆕", "encargos_en_curso": "🆕", "controlar_encargo": "🆕", "anotar_recuerdo": "🆕",
    "buscar_recuerdos": "🆕", "corregir_recuerdo": "🆕", "olvidar_recuerdo": "🆕", "salud_pc": "🆕",
    "armar_automatizacion": "🆕", "probar_rutina": "🆕", "activar_rutina": "🆕", "laboratorio": "🆕",
    "laboratorios": "🆕", "diff_laboratorio": "🆕", "integrar_laboratorio": "🆕", "descartar_laboratorio": "🆕",
    "abrir_panel": "🆕", "mostrar_en_pantalla": "🆕", "generar_imagen": "✨", "flujos_comfyui": "✨",
    "generar_audio": "🆕", "usar_habilidad": "✨", "listar_habilidades": "🆕", "gestionar_habilidad": "🆕",
    "delegar_tareas": "🆕", "lista_de_tareas": "🆕", "comando_hermes": "🆕", "instalar_habilidad_hermes": "🆕",
    "noticias": "🆕", "portales_de_noticias": "🆕", "configurar_bienvenida": "🆕", "bienvenida_ahora": "🆕",
    "titulares_chile": "✨", "mostrar_ventana": "✨",
}
GRUPOS = {"nucleo": "Núcleo (voz, memoria, Claude Code, centinela, correo, pomodoro…)", "boveda": "Obsidian",
          "comfyui": "ComfyUI (imágenes y videos)", "escritorio": "Escritorio y Windows", "sistema": "Sistema",
          "pantalla": "Pantalla, teclado y ratón", "telegram_salida": "Telegram"}


def lista() -> str:
    app = Axiom(RAIZ, con_voz=False)
    por_plugin: dict[str, list] = {}
    for h in app.registro.herramientas.values():
        por_plugin.setdefault(h.plugin, []).append(h)
    partes = [f"**{len(app.registro.herramientas)} acciones** · 🆕 nueva · ✨ renovada ({RONDA}). Riesgo: "
              "seguro (hace sin preguntar) · vigilar (hace y queda anotado) · preguntar (según tus permisos).\n"]
    for plugin in sorted(por_plugin, key=lambda p: (p != "nucleo", p)):
        herramientas = sorted(por_plugin[plugin], key=lambda h: h.nombre)
        partes.append(f"\n### {GRUPOS.get(plugin, plugin.capitalize())} ({len(herramientas)})\n")
        for h in herramientas:
            riesgo = h.riesgo if isinstance(h.riesgo, str) else "según lo que haga"
            descripcion = " ".join(h.descripcion.split())
            partes.append(f"- {NUEVAS.get(h.nombre, '')}{' ' if h.nombre in NUEVAS else ''}`{h.nombre}` · "
                          f"{descripcion} *({riesgo})*")
    return "\n".join(partes)


if __name__ == "__main__":
    archivo = RAIZ / "FUNCIONES_AXIOM.md"
    texto = archivo.read_text(encoding="utf-8")
    nuevo = f"{INICIO}\n{lista()}\n{FIN}"
    if INICIO in texto:
        texto = texto[:texto.index(INICIO)] + nuevo + texto[texto.index(FIN) + len(FIN):]
    else:
        texto = texto.rstrip() + "\n\n---\n\n## Todas las acciones (herramientas)\n\n" + nuevo + "\n"
    archivo.write_text(texto, encoding="utf-8")
    print("listo:", archivo)
