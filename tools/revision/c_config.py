"""Área 3 · Configuración: axiom.yaml + ajustes.yaml, guardado de diferencias y coherencia de lo que hay."""
import copy
import shutil
import tempfile
from pathlib import Path

import yaml

from tools.revision.base import RAIZ, prueba

A = "config"


def _claves(d: dict, prefijo: str = "") -> set[str]:
    salida = set()
    for k, v in d.items():
        ruta = f"{prefijo}{k}"
        salida.add(ruta)
        if isinstance(v, dict):
            salida |= _claves(v, ruta + ".")
    return salida


@prueba(A, "la configuración real carga y tiene lo necesario")
def _carga():
    from axiom import config
    from axiom.centinela import MODOS

    cfg = config.cargar(RAIZ)
    for k in ("cerebro", "permisos", "respaldo", "cerebros", "plugins", "hud", "memoria", "voz", "habla"):
        assert k in cfg, f"falta la sección {k}"
    assert set(cfg["cerebros"]) >= {"local", "gemini", "claude"}
    assert cfg["cerebro"] in cfg["cerebros"], f"cerebro inicial inexistente: {cfg['cerebro']}"
    assert cfg["permisos"] in MODOS, f"permisos inválidos: {cfg['permisos']}"
    assert all(n in cfg["cerebros"] for n in cfg["respaldo"]), f"respaldo con cerebros inexistentes: {cfg['respaldo']}"
    return f"cerebro {cfg['cerebro']} · permisos {cfg['permisos']} · respaldo {cfg['respaldo']}"


@prueba(A, "ajustes.yaml solo tiene claves que existen en axiom.yaml")
def _claves_validas():
    from axiom import config

    base = config.leer_yaml(RAIZ / "config" / "axiom.yaml")
    ajustes = config.leer_yaml(RAIZ / "config" / "ajustes.yaml")
    # Los diccionarios libres (extra_body, ajustes_plugins, mcp_riesgo) aceptan cualquier clave.
    libres = ("cerebros.local.extra_body", "cerebros.gemini.extra_body", "ajustes_plugins", "mcp_riesgo")
    raras = [k for k in sorted(_claves(ajustes)) if k not in _claves(base) and not any(k.startswith(l + ".") for l in libres)]
    assert not raras, "claves que ya no existen (un error de tipeo o un ajuste viejo): " + ", ".join(raras)
    return f"{len(_claves(ajustes))} ajustes tuyos, todos válidos"


@prueba(A, "los archivos que la configuración nombra existen (prompts, plugins, acciones)")
def _referencias():
    from axiom import config
    from axiom.hud.acciones import ACCIONES

    cfg = config.cargar(RAIZ)
    faltan = []
    for nombre, c in cfg["cerebros"].items():
        if c.get("prompt_extra") and not (RAIZ / c["prompt_extra"]).exists():
            faltan.append(f"{nombre}.prompt_extra → {c['prompt_extra']}")
        plugins = c.get("plugins", "*")
        for p in ([] if plugins == "*" else plugins):
            if not (RAIZ / "plugins" / f"{p}.py").exists() and not (RAIZ / "plugins" / p / "__init__.py").exists():
                faltan.append(f"{nombre}.plugins → {p}")
    if cfg["plugins"] != "*":
        faltan += [f"plugins → {p}" for p in cfg["plugins"] if not (RAIZ / "plugins" / f"{p}.py").exists() and not (RAIZ / "plugins" / p).exists()]
    desconocidas = [a for a in cfg["hud"]["acciones"] if a not in ACCIONES]
    assert not faltan and not desconocidas, f"faltan {faltan} · acciones desconocidas {desconocidas}"
    return f"acciones del chat: {', '.join(cfg['hud']['acciones'])}"


@prueba(A, "valores dentro de rango (tokens, temperatura, palmadas, grabación)")
def _rangos():
    from axiom import config

    cfg = config.cargar(RAIZ)
    mal = []
    local = cfg["cerebros"]["local"]
    if not 128 <= local.get("max_tokens", 1024) <= 8192:
        mal.append(f"max_tokens {local.get('max_tokens')}")
    t = (local.get("extra_body") or {}).get("temperature", 0.4)
    if not 0 <= t <= 1.5:
        mal.append(f"temperatura {t}")
    p = cfg["voz"]["palmadas"]
    if not 0.01 <= p["pico_min"] <= 1 or p["intervalo_max"] <= 0.12 or not 0 <= p["agudos_min"] <= 1:
        mal.append(f"palmadas {p}")
    g = cfg["voz"]["grabacion"]
    if not (0.3 <= g["silencio_fin"] <= 3 and 1 <= g["espera_max"] <= 15 and 3 <= g["duracion_max"] <= 60 and 0 <= g["vad"] <= 3):
        mal.append(f"grabación {g}")
    assert cfg["voz"]["stt"]["motor"] in ("local", "gemini"), f"motor de voz {cfg['voz']['stt']['motor']}"
    assert not mal, "; ".join(mal)


@prueba(A, "guardar_ajustes: solo guarda diferencias y volver al valor de fábrica las borra")
def _guardado():
    from axiom import config

    with tempfile.TemporaryDirectory() as d:
        raiz = Path(d)
        (raiz / "config").mkdir()
        shutil.copy(RAIZ / "config" / "axiom.yaml", raiz / "config" / "axiom.yaml")
        ajustes = raiz / "config" / "ajustes.yaml"
        base = config.leer_yaml(raiz / "config" / "axiom.yaml")
        # 1) guardar exactamente lo que ya hay no crea ajustes
        config.guardar_ajustes(raiz, {"voz.stt.modelo": base["voz"]["stt"]["modelo"], "permisos": base["permisos"], "habla.activa": base["habla"]["activa"]})
        assert config.leer_yaml(ajustes) == {}, f"guardar lo mismo creó ajustes: {config.leer_yaml(ajustes)}"
        # 2) un cambio real queda; los vecinos no se tocan
        config.guardar_ajustes(raiz, {"voz.stt.motor": "gemini", "cerebros.local.extra_body.temperature": 0.9})
        assert config.leer_yaml(ajustes) == {"voz": {"stt": {"motor": "gemini"}}, "cerebros": {"local": {"extra_body": {"temperature": 0.9}}}}
        efectiva = config.cargar(raiz)
        assert efectiva["voz"]["stt"]["modelo"] == base["voz"]["stt"]["modelo"] and efectiva["cerebros"]["local"]["extra_body"]["repeat_penalty"] == 1.1
        # 3) devolver al valor de fábrica borra el ajuste (y deja el archivo sin ramas vacías)
        config.guardar_ajustes(raiz, {"voz.stt.motor": base["voz"]["stt"]["motor"], "cerebros.local.extra_body.temperature": base["cerebros"]["local"]["extra_body"]["temperature"]})
        assert config.leer_yaml(ajustes) == {}, config.leer_yaml(ajustes)
        # 4) idempotente
        antes = copy.deepcopy(config.leer_yaml(ajustes))
        config.guardar_ajustes(raiz, {"permisos": "automatico"})
        config.guardar_ajustes(raiz, {"permisos": "automatico"})
        assert config.leer_yaml(ajustes) == {**antes, "permisos": "automatico"}
        # 5) listas y textos con tildes sobreviven el viaje
        config.guardar_ajustes(raiz, {"hud.acciones": ["captura", "modos"], "voz.microfono": "Micrófono (Realtek) — ñandú"})
        leido = config.cargar(raiz)
        assert leido["hud"]["acciones"] == ["captura", "modos"] and leido["voz"]["microfono"] == "Micrófono (Realtek) — ñandú"


@prueba(A, "los .bat y el lanzador usan rutas relativas al proyecto")
def _bats():
    for nombre in ("Iniciar_AXIOM.bat", "AXIOM_consola.bat", "Respaldar_AXIOM.bat"):
        t = (RAIZ / nombre).read_text(encoding="utf-8", errors="replace")
        assert "%~dp0" in t or "cd /d" in t.lower(), f"{nombre} no se mueve a su carpeta"


@prueba(A, "prompts: sin marcadores sin rellenar y con las reglas clave")
def _prompts():
    sistema = (RAIZ / "prompts" / "sistema.md").read_text(encoding="utf-8")
    for p in sorted((RAIZ / "prompts").glob("*.md")):
        t = p.read_text(encoding="utf-8")
        assert "TODO" not in t and "{{" not in t, f"{p.name} tiene marcadores sin rellenar"
        assert len(t) > 80, f"{p.name} casi vacío"
    for palabra in ("herramienta", "confirm"):
        assert palabra in sistema.lower(), f"el prompt del sistema no menciona «{palabra}»"
    return f"{len(list((RAIZ / 'prompts').glob('*.md')))} prompts, sistema.md de {len(sistema)} caracteres"
