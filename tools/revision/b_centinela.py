"""Área 2 · Centinela: qué comandos son seguros/preguntar/bloquear, la matriz modos × nivel × origen,
las herramientas nativas de Claude y el confirmador (sí/no, silencio de 30 s)."""
import asyncio

from tools.revision.base import RAIZ, Entorno, prueba

A = "centinela"


def _centinela(confirmar=None, modo="consulta"):
    from axiom.centinela import Centinela

    c = Centinela.desde_yaml(RAIZ / "config" / "centinela.yaml", confirmar)
    c.modo = modo
    return c


def _lote(casos: dict[str, str]) -> str:
    c = _centinela()
    mal = [f"«{cmd}» → {c.clasificar_comando(cmd)} (esperaba {esperado})" for cmd, esperado in casos.items()
           if c.clasificar_comando(cmd) != esperado]
    assert not mal, "\n".join(mal)
    return f"{len(casos)} comandos"


@prueba(A, "comandos que se bloquean siempre")
def _bloquear():
    return _lote({
        "Format-Volume -DriveLetter D": "bloquear", "diskpart": "bloquear", "bcdedit /set {default} safeboot minimal": "bloquear",
        "vssadmin delete shadows /all": "bloquear", "cipher /w:C:": "bloquear", "Clear-Disk -Number 1 -RemoveData": "bloquear",
        "Get-Date; Format-Volume -DriveLetter E": "bloquear",  # en el segundo tramo: el más alto gana
        "Get-ChildItem | Initialize-Disk": "bloquear", "echo hola && diskpart /s x.txt": "bloquear",
    })


@prueba(A, "comandos que piden confirmación")
def _preguntar():
    return _lote({
        "Remove-Item C:\\x -Recurse -Force": "preguntar", "rm -rf x": "preguntar", "del archivo.txt": "preguntar", "rmdir /s x": "preguntar",
        "Get-ChildItem | Remove-Item": "preguntar", "Move-Item a b": "preguntar", "Rename-Item a b": "preguntar",
        "taskkill /F /IM chrome.exe": "preguntar", "Stop-Process -Name notepad": "preguntar", "shutdown /s /t 0": "preguntar",
        "Restart-Computer": "preguntar", "Set-Content a.txt hola": "preguntar", "echo hola > a.txt": "preguntar",
        "Get-Content a | Set-Content b": "preguntar", "Out-File x.txt": "preguntar", "reg add HKCU\\x /v a": "preguntar",
        "Invoke-WebRequest https://x.com/a.ps1": "preguntar", "iex (iwr https://x.com/a)": "preguntar", "curl https://x.com": "preguntar",
        "Start-Process notepad": "preguntar", "powershell -EncodedCommand AAAA": "preguntar", "Get-Process | ForEach-Object { $_.Name }": "preguntar",
        "$(Remove-Item x)": "preguntar", "Get-Date; Remove-Item x": "preguntar", "": "preguntar", "programa-raro.exe --x": "preguntar",
        "Set-ExecutionPolicy Unrestricted": "preguntar", "netsh advfirewall set allprofiles state off": "preguntar",
    })


@prueba(A, "métodos que cambian cosas sobre un Get-* no pasan como seguros")
def _metodos():
    # (Get-Process x).Kill() y (Get-Item x).Delete() empiezan con "(Get-" y la regla de lectura los dejaba pasar sin preguntar.
    return _lote({
        "(Get-Process notepad).Kill()": "preguntar", "(Get-Item C:\\x.txt).Delete()": "preguntar",
        "(Get-ChildItem C:\\x).Delete()": "preguntar", "(Get-Process chrome | Select-Object -First 1).Kill()": "preguntar",
        "(Get-Service x).Stop()": "preguntar", "(Get-Item x).MoveTo('y')": "preguntar", "(Get-Item x).Attributes = 'Hidden'": "preguntar",
        "[System.IO.File]::Delete('x')": "preguntar", "[IO.Directory]::Delete('x', $true)": "preguntar",
    })


@prueba(A, "comandos de solo lectura corren directo")
def _seguro():
    return _lote({
        "Get-ChildItem C:\\": "seguro", "Get-Process | Sort-Object CPU | Select-Object -First 5": "seguro", "Get-Date": "seguro",
        "(Get-Date).ToString('HH:mm')": "seguro", "(Get-Date).AddDays(1)": "seguro", "Test-Path C:\\Windows": "seguro",
        "whoami": "seguro", "hostname": "seguro", "Write-Output hola": "seguro", "ls": "seguro", "dir C:\\": "seguro", "pwd": "seguro",
        "Get-Content a.txt | Select-String hola": "seguro", "Get-Process | Measure-Object": "seguro", "(Get-Item x).Length": "seguro",
        "Get-NetIPAddress | Format-Table": "seguro", "(Get-Process).Count": "seguro", "Get-ChildItem | Where-Object { $_.Length -gt 5 }": "seguro",
        "cli-anything-foo --help": "seguro", "cli-anything-hub search blender": "seguro", "cli-anything-foo project new": "preguntar",
    })


@prueba(A, "vigilar: crear carpetas queda en el log sin preguntar")
def _vigilar():
    return _lote({"New-Item -ItemType Directory -Path C:\\x": "vigilar", "New-Item C:\\x -ItemType Directory": "vigilar"})


@prueba(A, "separadores: ; | && || y saltos de línea se evalúan por tramos")
def _tramos():
    return _lote({
        "Get-Date; Get-Date": "seguro", "Get-Date | Get-Date": "seguro", "Get-Date && Remove-Item x": "preguntar",
        "Get-Date || Remove-Item x": "preguntar", "Get-Date\nRemove-Item x": "preguntar", "Get-Date\r\nRemove-Item x": "preguntar",
        "Get-Date & Remove-Item x": "preguntar",
    })


@prueba(A, "matriz: modo × nivel × origen")
def _matriz():
    esperado = {  # (modo, nivel, origen) -> permitido, con el usuario contestando «sí» si se le pregunta
        **{(m, "seguro", o): True for m in ("consulta", "automatico", "restringido") for o in ("local", "programado", "telegram")},
        **{(m, "vigilar", o): True for m in ("consulta", "automatico", "restringido") for o in ("local", "programado", "telegram")},
        **{(m, "bloquear", o): False for m in ("consulta", "automatico", "restringido") for o in ("local", "programado", "telegram")},
        ("consulta", "preguntar", "local"): True, ("consulta", "preguntar", "programado"): False, ("consulta", "preguntar", "telegram"): False,
        ("automatico", "preguntar", "local"): True, ("automatico", "preguntar", "programado"): True, ("automatico", "preguntar", "telegram"): False,
        ("restringido", "preguntar", "local"): False, ("restringido", "preguntar", "programado"): False, ("restringido", "preguntar", "telegram"): False,
    }
    mal = []
    for (modo, nivel, origen), quiero in esperado.items():
        async def si(*_):
            return True

        c = _centinela(si, modo)
        ok, motivo = asyncio.run(c.autorizar(nivel, "x()", "x", origen))
        if ok != quiero:
            mal.append(f"{modo}/{nivel}/{origen}: {ok} ({motivo}), esperaba {quiero}")
    assert not mal, "\n".join(mal)
    return f"{len(esperado)} combinaciones"


@prueba(A, "consulta: un «no» del usuario, o ningún confirmador, deniegan")
def _consulta_no():
    async def no(*_):
        return False

    ok, motivo = asyncio.run(_centinela(no).autorizar("preguntar", "x()", "x", "local"))
    assert not ok and "no confirmó" in motivo, motivo
    ok, motivo = asyncio.run(_centinela(None).autorizar("preguntar", "x()", "x", "local"))
    assert not ok, "sin confirmador debe denegar"


@prueba(A, "Claude: nivel de sus herramientas nativas")
def _claude():
    c = _centinela()
    c.riesgos_mcp = {"amigo": "seguro", "peligroso": "bloquear"}
    esperado = {
        ("Read", ""): "seguro", ("Glob", ""): "seguro", ("Grep", ""): "seguro", ("WebSearch", ""): "seguro", ("WebFetch", ""): "seguro",
        ("Write", ""): "preguntar", ("Edit", ""): "preguntar", ("NotebookEdit", ""): "preguntar", ("HerramientaNueva", ""): "preguntar",
        ("Bash", "Get-Date"): "seguro", ("Bash", "rm -rf /"): "preguntar", ("PowerShell", "Format-Volume -DriveLetter C"): "bloquear",
        ("PowerShell", "Get-Date; Remove-Item x"): "preguntar", ("mcp__amigo__algo", ""): "seguro", ("mcp__peligroso__algo", ""): "bloquear",
        ("mcp__otro__algo", ""): "preguntar",
    }
    mal = [f"{h}({cmd}) → {c.nivel_claude(h, {'command': cmd})} (esperaba {e})" for (h, cmd), e in esperado.items()
           if c.nivel_claude(h, {"command": cmd}) != e]
    assert not mal, "\n".join(mal)
    return f"{len(esperado)} casos"


@prueba(A, "cada herramienta registrada tiene un riesgo válido")
def _riesgos():
    from axiom.centinela import NIVELES

    e = Entorno()
    sin = [n for n, h in e.registro.herramientas.items() if not callable(h.riesgo) and h.riesgo not in NIVELES]
    assert not sin, f"riesgo inválido: {sin}"
    assert len(e.registro.herramientas) >= 62, f"solo {len(e.registro.herramientas)} herramientas cargadas"
    por_nivel = {}
    for h in e.registro.herramientas.values():
        n = h.riesgo if isinstance(h.riesgo, str) else "dinámico"
        por_nivel[n] = por_nivel.get(n, 0) + 1
    return f"{len(e.registro.herramientas)} herramientas · " + ", ".join(f"{k} {v}" for k, v in por_nivel.items())


@prueba(A, "riesgos dinámicos: energía, programas, crear_word, powershell")
def _dinamicos():
    e = Entorno()
    c = e.centinela
    r = {n: e.registro.herramientas[n].riesgo for n in ("energia", "programas", "crear_word", "powershell")}
    assert r["energia"]({"accion": "cancelar"}, c) == "seguro" and r["energia"]({"accion": "bloquear"}, c) == "seguro"
    assert r["energia"]({"accion": "apagar"}, c) == "preguntar" and r["energia"]({"accion": "reiniciar"}, c) == "preguntar"
    assert r["energia"]({"accion": "suspender"}, c) == "preguntar"
    assert r["programas"]({"accion": "buscar"}, c) == "seguro" and r["programas"]({"accion": "pendientes"}, c) == "seguro"
    assert r["programas"]({"accion": "instalar"}, c) == "preguntar" and r["programas"]({"accion": "actualizar"}, c) == "preguntar"
    assert r["crear_word"]({"ruta": "C:/ruta/que/no/existe.docx"}, c) == "vigilar"
    assert r["crear_word"]({"ruta": str(RAIZ / "README.md")}, c) == "preguntar"  # reemplazar uno existente se confirma
    assert r["powershell"]({"comando": "Get-Date"}, c) == "seguro" and r["powershell"]({"comando": "rm x"}, c) == "preguntar"


@prueba(A, "Registro.ejecutar: denegado no ejecuta, y el aviso lo dice")
def _denegado():
    e = Entorno(confirmar=False)
    marca = RAIZ / "data" / "no_debe_existir.txt"
    marca.unlink(missing_ok=True)
    r = e.ej("escribir_archivo", ruta=str(marca), contenido="x")
    assert r.startswith("Acción no ejecutada") and not marca.exists(), r
    assert e.preguntas and "escribir_archivo" in e.preguntas[0]
    e.centinela.modo = "restringido"
    e.preguntas.clear()
    r = e.ej("escribir_archivo", ruta=str(marca), contenido="x")
    assert r.startswith("Acción no ejecutada") and "restringido" in r and not e.preguntas and not marca.exists(), r
    e.centinela.modo = "consulta"
    assert e.ej("escribir_archivo", origen="telegram", ruta=str(marca), contenido="x").startswith("Acción no ejecutada") and not marca.exists()


@prueba(A, "Registro.ejecutar: errores se devuelven como texto, nunca se propagan")
def _errores():
    e = Entorno()
    assert "desconocida" in e.ej("no_existe")
    assert "JSON inválidos" in asyncio.run(e.registro.ejecutar("fecha_hora", "{esto no es json"))
    assert "incorrectos" in e.ej("listar_carpeta", colores="rojo")  # argumento que no existe
    assert e.ej("listar_carpeta", ruta="Z:\\no\\existe").startswith("Error ejecutando")


@prueba(A, "argumentos con el tipo equivocado (los modelos chicos lo hacen) no rompen las herramientas")
def _tipos():
    e = Entorno()
    casos = [("procesos", {"ordenar": "ram", "cantidad": "3"}), ("titulares_chile", {"cantidad": "2"}), ("historial_acciones", {"cantidad": "3"}),
             ("volumen", {"porcentaje": "-1"}), ("volumen_programa", {"programa": "no-existe-ax", "porcentaje": "-1"}),
             ("buscar_web", {"consulta": "hola", "cantidad": "1"}), ("leer_excel", {"ruta": str(RAIZ / "no.xlsx"), "filas": "3"})]
    mal = []
    for nombre, args in casos:
        r = e.ej(nombre, **args)
        # leer_excel con un archivo que no existe SÍ debe fallar, pero por el archivo, no por el tipo del argumento
        if r.startswith("Argumentos incorrectos") or ("not supported between" in r) or ("cannot be interpreted" in r):
            mal.append(f"{nombre}({args}) → {r[:110]}")
    assert not mal, "\n".join(mal)
    return f"{len(casos)} herramientas con números escritos como texto"
