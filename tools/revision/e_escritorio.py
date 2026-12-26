"""Área 5 · Escritorio: las 27 herramientas de plugins/escritorio.py contra el Windows real, con recursos propios
(un Bloc de notas, un Chrome con perfil temporal, un `ping` de relleno, carpetas temporales). Lo que cambia se restaura.

Lo que NO se prueba en vivo (por seguridad): pausa/siguiente/anterior de música (cambiarían lo que estés oyendo),
bloquear, suspender, apagar de verdad, instalar programas."""
import contextlib
import os
import subprocess
import tempfile
import time
from pathlib import Path

from tools.revision.base import (Entorno, Manual, Omitir, RAIZ, bloc_de_notas, buscar_ventana, chrome_de_prueba, entorno, esperar,
                                 esperar_ventana, prueba, titulos)

A = "escritorio"


def _ps(comando: str, segundos: int = 20) -> str:
    r = subprocess.run(["powershell", "-NoProfile", "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + comando],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=segundos)
    return (r.stdout + r.stderr).strip()


def _sin_aviso_de_error(r: str) -> str:
    assert not r.startswith(("Error ejecutando", "Argumentos incorrectos", "Herramienta desconocida", "Acción no ejecutada")), r
    return r


@contextlib.contextmanager
def _solo_ventanas_de_prueba(marca: str = "prueba-ax"):
    """Hace que las herramientas de ventanas solo vean las de la prueba (títulos con `marca`, o del Chrome de prueba)
    y nunca las tuyas. Reemplaza las funciones de enumeración, no toca nada del sistema."""
    import win32gui

    original = win32gui.EnumWindows
    permitidos: set[int] = set()

    def enumerar(cb, extra):
        for h, t in [(h, win32gui.GetWindowText(h)) for h in _todas()]:
            if marca in t.lower() or h in permitidos:
                if cb(h, extra) is False:
                    break

    def _todas():
        lista = []
        original(lambda h, _: lista.append(h), None)
        return lista

    win32gui.EnumWindows = enumerar
    try:
        yield permitidos
    finally:
        win32gui.EnumWindows = original


# ---------- ventanas ----------

@prueba(A, "estado_ventana: minimizar, maximizar y restaurar el Bloc de notas de prueba")
def _estado_ventana():
    import win32gui

    e = entorno()
    with bloc_de_notas() as (h, nombre):
        assert "Minimizar" in _sin_aviso_de_error(e.ej("estado_ventana", titulo=nombre, accion="minimizar"))
        assert esperar(lambda: win32gui.IsIconic(h), 3), "no se minimizó"
        _sin_aviso_de_error(e.ej("estado_ventana", titulo=nombre, accion="restaurar"))
        assert esperar(lambda: not win32gui.IsIconic(h), 3), "no se restauró"
        _sin_aviso_de_error(e.ej("estado_ventana", titulo=nombre, accion="maximizar"))
        assert esperar(lambda: win32gui.GetWindowPlacement(h)[1] == 3, 3), "no se maximizó"
        assert "debe ser" in e.ej("estado_ventana", titulo=nombre, accion="volar")
        assert "No hay ninguna ventana" in e.ej("estado_ventana", titulo="zzz-no-existe-ax", accion="minimizar")


@prueba(A, "ordenar_ventana: izquierda, derecha, arriba, abajo, completa (comprobando la posición real)")
def _ordenar_ventana():
    import win32api
    import win32con
    import win32gui

    e = entorno()
    with bloc_de_notas() as (h, nombre):
        trabajo = win32api.GetMonitorInfo(win32api.MonitorFromWindow(h, win32con.MONITOR_DEFAULTTONEAREST))["Work"]
        l, t, r, b = trabajo
        mx, my = (l + r) // 2, (t + b) // 2
        esperado = {"izquierda": (l, t, mx, b), "derecha": (mx, t, r, b), "arriba": (l, t, r, my), "abajo": (l, my, r, b), "completa": (l, t, r, b)}
        mal = []
        for pos, caja in esperado.items():
            _sin_aviso_de_error(e.ej("ordenar_ventana", titulo=nombre, posicion=pos))
            time.sleep(0.4)
            rect = win32gui.GetWindowRect(h)
            # Windows suma un borde invisible de ~7 px a cada lado en ventanas con marco: se tolera 16 px.
            if max(abs(a - b_) for a, b_ in zip(rect, caja)) > 16:
                mal.append(f"{pos}: pidió {caja}, quedó {rect}")
        assert not mal, "; ".join(mal)
        assert "debe ser" in e.ej("ordenar_ventana", titulo=nombre, posicion="en diagonal")
        monitores = len(win32api.EnumDisplayMonitors(None, None))
        r = e.ej("ordenar_ventana", titulo=nombre, posicion="otro_monitor")
        assert ("Solo hay un monitor" in r) if monitores == 1 else ("otro monitor" in r), r
        return f"{monitores} monitor(es)"


@prueba(A, "las herramientas de ventana no tocan las ventanas de AXIOM")
def _no_toca_axiom():
    g = entorno().modulo("estado_ventana")
    original = g["_ventanas"]
    g["_ventanas"] = lambda: [(1, "AXIOM"), (2, "AXIOM · Configuración"), (3, "Otro programa")]  # ventanas inventadas: no toca las tuyas
    try:
        assert g["_buscar"]("axiom") is None, "las ventanas del propio AXIOM no deben ser objetivo"
        assert g["_buscar"]("otro")[0] == 3
    finally:
        g["_ventanas"] = original


# ---------- pestañas ----------

@prueba(A, "pestana: siguiente, anterior, ir por número y por nombre, nueva y recargar (Chrome de prueba)")
def _pestanas():
    import win32gui

    e = entorno()
    marcas = ["Prueba-ax-uno", "Prueba-ax-dos", "Prueba-ax-tres"]
    with chrome_de_prueba(marcas) as perfil, _solo_ventanas_de_prueba() as permitidos:
        h = buscar_ventana("prueba-ax")[0]
        permitidos.add(h)
        # el modulo escritorio llama a su propio _ventanas() con win32gui.EnumWindows, que ya está limitado a lo permitido

        def titulo():
            return win32gui.GetWindowText(h)

        _sin_aviso_de_error(e.ej("pestana", accion="ir", destino="1"))
        assert esperar(lambda: "uno" in titulo(), 4), titulo()
        _sin_aviso_de_error(e.ej("pestana", accion="siguiente"))
        assert esperar(lambda: "dos" in titulo(), 4), f"siguiente: {titulo()}"
        _sin_aviso_de_error(e.ej("pestana", accion="siguiente"))
        assert esperar(lambda: "tres" in titulo(), 4), f"siguiente: {titulo()}"
        _sin_aviso_de_error(e.ej("pestana", accion="anterior"))
        assert esperar(lambda: "dos" in titulo(), 4), f"anterior: {titulo()}"
        _sin_aviso_de_error(e.ej("pestana", accion="ir", destino="3"))
        assert esperar(lambda: "tres" in titulo(), 4), f"ir 3: {titulo()}"
        assert "Estoy en" in _sin_aviso_de_error(e.ej("pestana", accion="ir", destino="uno")), "ir por nombre"
        assert esperar(lambda: "uno" in titulo(), 4), titulo()
        assert "No encontré" in e.ej("pestana", accion="ir", destino="zzz-nada")
        _sin_aviso_de_error(e.ej("pestana", accion="ultima"))
        assert esperar(lambda: "tres" in titulo(), 4), f"última: {titulo()}"
        _sin_aviso_de_error(e.ej("pestana", accion="recargar"))
        _sin_aviso_de_error(e.ej("pestana", accion="nueva"))
        assert esperar(lambda: not any(m in titulo() for m in ("uno", "dos", "tres")), 5), f"nueva: {titulo()}"
        assert "accion:" in e.ej("pestana", accion="bailar")


@prueba(A, "pestana y velocidad_video sin navegador: avisan, no inventan")
def _sin_navegador():
    e = entorno()
    with _solo_ventanas_de_prueba():  # no se ve ningún Chrome/Edge
        assert "No hay ningún navegador" in e.ej("pestana", accion="siguiente")
        assert "No pude traer el navegador" in e.ej("velocidad_video", sentido="mas")


@prueba(A, "velocidad_video: manda Shift+> / Shift+< al navegador de prueba")
def _velocidad():
    import win32gui

    from tools.revision.base import pagina

    e = entorno()
    # La página anota en su título la tecla que recibe (código + si va con Shift): así se ve qué llegó de verdad al navegador.
    detector = pagina("Prueba-ax-video", script_en_body="onkeydown=\"document.title='Prueba-ax-tecla'+event.keyCode+(event.shiftKey?'S':'')\"")
    with chrome_de_prueba(["Prueba-ax-video"], urls=[detector]), _solo_ventanas_de_prueba() as permitidos:
        h = buscar_ventana("prueba-ax")[0]
        permitidos.add(h)
        r = _sin_aviso_de_error(e.ej("velocidad_video", sentido="mas"))
        assert "subida" in r, r
        assert esperar(lambda: "tecla190S" in win32gui.GetWindowText(h), 4), f"Shift+> no llegó a la página: {win32gui.GetWindowText(h)}"
        r = _sin_aviso_de_error(e.ej("velocidad_video", sentido="menos"))
        assert "bajada" in r, r
        assert esperar(lambda: "tecla188S" in win32gui.GetWindowText(h), 4), f"Shift+< no llegó a la página: {win32gui.GetWindowText(h)}"


# ---------- multimedia, volumen, energía ----------

@prueba(A, "multimedia: silenciar dos veces vuelve al estado de antes y dice en qué quedó")
def _silenciar():
    from pycaw.utils import AudioUtilities

    from axiom.com import com_inicializado

    def mudo() -> bool:
        with com_inicializado():
            return bool(AudioUtilities.GetSpeakers().EndpointVolume.GetMute())

    e = entorno()
    antes = mudo()
    try:
        r1 = _sin_aviso_de_error(e.ej("multimedia", accion="silenciar"))
        time.sleep(0.3)
        assert mudo() != antes, "la tecla de silencio no cambió el estado"
        assert ("silenciado" in r1.lower()) == (not antes) and (("activado" in r1.lower()) == antes), f"dijo «{r1}» y quedó {'mudo' if mudo() else 'con sonido'}"
    finally:
        if mudo() != antes:
            e.ej("multimedia", accion="silenciar")
            time.sleep(0.3)
    assert mudo() == antes, "no se restauró el silencio"
    assert "No conozco" in e.ej("multimedia", accion="bailar")


@prueba(A, "multimedia: cada acción manda la tecla correcta (sin pulsarla de verdad)")
def _multimedia_teclas():
    e = entorno()
    g = e.modulo("multimedia")
    enviadas = []
    original = g["_teclas"]
    g["_teclas"] = lambda *vks: enviadas.append(vks)
    try:
        for accion in ("pausa", "seguir", "siguiente", "anterior", "detener"):
            e.ej("multimedia", accion=accion)
    finally:
        g["_teclas"] = original
    assert enviadas == [(0xB3,), (0xB3,), (0xB0,), (0xB1,), (0xB2,)], enviadas


@prueba(A, "volumen_programa: consulta de un programa que no suena y de uno inexistente")
def _volumen_programa():
    e = entorno()
    r = _sin_aviso_de_error(e.ej("volumen_programa", programa="zzz-no-existe-ax"))
    assert "no está sonando" in r, r
    return "la parte de ajustar un programa que suene solo se prueba a mano (ver lista final)"


@prueba(A, "energia: apagar con cuenta regresiva y cancelar, sin apagar nada")
def _energia():
    import types

    e = entorno()
    # 1) De verdad, una vez: apagar con la cuenta regresiva más larga (600 s) y cancelarla de inmediato.
    try:
        r = _sin_aviso_de_error(e.ej("energia", accion="apagar", segundos=600))
        assert "600 segundos" in r, r
        assert _sin_aviso_de_error(e.ej("energia", accion="cancelar")) == "Cancelado."
    finally:
        subprocess.run(["shutdown", "/a"], capture_output=True)  # por si falló el cancelar: nunca dejar un apagado en marcha
    pendiente = subprocess.run(["shutdown", "/a"], capture_output=True)
    assert pendiente.returncode != 0, "quedó un apagado pendiente en el sistema"
    # 2) Los topes (5 s mínimo, 600 s máximo) y las acciones peligrosas con el comando falso: nada se ejecuta.
    g = e.modulo("energia")
    real = g["subprocess"]
    llamadas = []
    g["subprocess"] = types.SimpleNamespace(run=lambda args, **kw: llamadas.append(args), Popen=lambda args, **kw: llamadas.append(args))
    try:
        assert "600 segundos" in e.ej("energia", accion="apagar", segundos=99999)
        assert "5 segundos" in e.ej("energia", accion="reiniciar", segundos=1)
        assert "Suspendiendo" in e.ej("energia", accion="suspender")
    finally:
        g["subprocess"] = real
    assert llamadas[0] == ["shutdown", "/s", "/t", "600"] and llamadas[1] == ["shutdown", "/r", "/t", "5"], llamadas
    assert llamadas[2][0] == "rundll32.exe", llamadas
    assert "accion:" in e.ej("energia", accion="bailar")
    return "apagar programa y cancelar lo detiene; topes 5-600 s correctos; nada quedó pendiente"


@prueba(A, "energia: bloquear y suspender NO se prueban (bloquearían tu PC)")
def _energia_manual():
    raise Manual("bloquear y suspender se prueban a mano: botón del candado en el chat y «suspende el PC»")


# ---------- procesos, red, disco ----------

@prueba(A, "procesos: ordena por RAM y por CPU y respeta la cantidad")
def _procesos():
    e = entorno()
    for orden in ("ram", "cpu"):
        r = _sin_aviso_de_error(e.ej("procesos", ordenar=orden, cantidad=5))
        lineas = r.splitlines()
        assert lineas[0].startswith("CPU ") and "RAM" in lineas[0] and len(lineas) == 6, r
    mb = [float(l.split(", ")[1].split(" MB")[0]) for l in e.ej("procesos", ordenar="ram", cantidad=6).splitlines()[1:]]
    assert mb == sorted(mb, reverse=True), f"no está ordenado por RAM: {mb}"
    assert len(e.ej("procesos", cantidad=999).splitlines()) == 21, "tope de 20"
    assert len(e.ej("procesos", cantidad=0).splitlines()) == 2, "mínimo 1"


@prueba(A, "cerrar_proceso: cierra un proceso propio, protege los del sistema y avisa si no existe")
def _cerrar_proceso():
    import psutil

    e = entorno()
    exe = Path(tempfile.gettempdir()) / "ping-ax-prueba.exe"
    import shutil

    shutil.copy(r"C:\Windows\System32\PING.EXE", exe)
    p = subprocess.Popen([str(exe), "-n", "200", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        assert psutil.pid_exists(p.pid)
        assert "Cerré 1 proceso" in _sin_aviso_de_error(e.ej("cerrar_proceso", nombre="ping-ax-prueba")), "no cerró"
        assert esperar(lambda: not psutil.pid_exists(p.pid) or p.poll() is not None, 3), "el proceso sigue vivo"
        assert "No hay ningún proceso" in e.ej("cerrar_proceso", nombre="ping-ax-prueba.exe")
        for protegido in ("explorer", "svchost", "winlogon", "System", "lsass"):
            assert "no lo toco" in e.ej("cerrar_proceso", nombre=protegido), protegido
    finally:
        p.kill()
        time.sleep(0.3)
        exe.unlink(missing_ok=True)


@prueba(A, "cerrar_proceso con confirmación «no» no mata nada")
def _cerrar_proceso_no():
    import shutil

    e = Entorno(confirmar=False)
    exe = Path(tempfile.gettempdir()) / "ping-ax-no.exe"
    shutil.copy(r"C:\Windows\System32\PING.EXE", exe)
    p = subprocess.Popen([str(exe), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL)
    try:
        assert "no ejecutada" in e.ej("cerrar_proceso", nombre="ping-ax-no").lower()
        time.sleep(0.3)
        assert p.poll() is None, "el usuario dijo que no y el proceso murió igual"
        e.centinela.modo = "restringido"
        assert "no ejecutada" in e.ej("cerrar_proceso", nombre="ping-ax-no").lower() and p.poll() is None
    finally:
        p.kill()
        time.sleep(0.3)
        exe.unlink(missing_ok=True)


@prueba(A, "red: WiFi/cable, IP pública, latencia y velocidad")
def _red():
    r = _sin_aviso_de_error(entorno().ej("red"))
    assert "IP pública" in r and "Mbps" in r, r
    return r


@prueba(A, "disco: espacio libre de cada unidad y subcarpetas más pesadas")
def _disco():
    e = entorno()
    r = _sin_aviso_de_error(e.ej("disco"))
    assert "C:\\" in r and "GB libres" in r, r
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        (Path(d) / "grande").mkdir()
        (Path(d) / "grande" / "a.bin").write_bytes(b"0" * 3_000_000)
        (Path(d) / "chica").mkdir()
        (Path(d) / "chica" / "b.bin").write_bytes(b"0" * 10)
        (Path(d) / "suelto.bin").write_bytes(b"0" * 1_000_000)
        lineas = e.ej("disco", carpeta=d).splitlines()
        en = [l.strip() for l in lineas[lineas.index(next(l for l in lineas if l.startswith("En ")))+1:]]
        assert [x.split(":")[0] for x in en] == ["grande", "suelto.bin", "chica"], en


@prueba(A, "limpiar_temporales: borra lo de más de un día y respeta lo reciente (TEMP apuntando a una carpeta de prueba)")
def _limpiar_temporales():
    e = Entorno(confirmar=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        viejo, nuevo = Path(d) / "sub" / "viejo.tmp", Path(d) / "nuevo.tmp"
        viejo.parent.mkdir()
        viejo.write_bytes(b"0" * 2000)
        nuevo.write_bytes(b"0" * 10)
        hace_3_dias = time.time() - 3 * 86400
        os.utime(viejo, (hace_3_dias, hace_3_dias))
        anterior = os.environ["TEMP"]
        os.environ["TEMP"] = d  # solo para esta llamada: el código lee TEMP en cada ejecución
        try:
            r = _sin_aviso_de_error(e.ej("limpiar_temporales"))
        finally:
            os.environ["TEMP"] = anterior
        assert "Borré 1 archivos" in r, r
        assert not viejo.exists() and nuevo.exists(), "debía borrar solo lo viejo"


# ---------- captura y portapapeles ----------

@prueba(A, "captura: pantalla completa y de una ventana, con la imagen real guardada")
def _captura():
    from PIL import Image

    e = entorno()
    g = e.modulo("captura")
    abiertos = []
    original = os.startfile
    os.startfile = lambda ruta, *a, **k: abiertos.append(ruta)  # que no abra el visor de imágenes
    creadas = []
    try:
        with bloc_de_notas() as (h, nombre):
            for pedido, minimo in (("", (800, 500)), (nombre, (100, 80))):
                r = _sin_aviso_de_error(e.ej("captura", ventana=pedido))
                ruta = Path(r.removeprefix("Captura guardada en ").rstrip("."))
                creadas.append(ruta)
                assert ruta.exists() and ruta.suffix == ".png", r
                with Image.open(ruta) as im:
                    assert im.size[0] >= minimo[0] and im.size[1] >= minimo[1], f"imagen de {im.size} para «{pedido or 'pantalla'}»"
                    assert len(set(im.convert("L").resize((64, 64)).getdata())) > 3, "la imagen está en blanco"
            assert "No hay ninguna ventana" in e.ej("captura", ventana="zzz-no-existe-ax")
    finally:
        os.startfile = original
        for c in creadas:
            c.unlink(missing_ok=True)
    assert len(abiertos) == 2, f"debía abrir la captura {len(abiertos)} veces"


@prueba(A, "captura de una ventana que está tapada: la trae al frente y la imagen es de ELLA")
def _captura_tapada():
    import win32con
    import win32gui
    from PIL import Image, ImageChops

    e = entorno()
    original = os.startfile
    os.startfile = lambda *a, **k: None
    creadas = []
    try:
        with bloc_de_notas() as (ha, nombre_a), bloc_de_notas() as (hb, nombre_b):
            for h in (ha, hb):  # las dos exactamente en el mismo lugar: B tapa a A
                win32gui.ShowWindow(h, win32con.SW_RESTORE)
                win32gui.MoveWindow(h, 150, 150, 700, 450, True)
            win32gui.SetWindowText(hb, "prueba-ax-tapa") if False else None
            time.sleep(0.5)
            win32gui.SetForegroundWindow(hb)
            time.sleep(0.4)
            r = _sin_aviso_de_error(e.ej("captura", ventana=nombre_a))
            ruta = Path(r.removeprefix("Captura guardada en ").rstrip("."))
            creadas.append(ruta)
            time.sleep(0.4)
            assert win32gui.GetForegroundWindow() == ha, "la ventana pedida no quedó al frente: la captura mostraría otra cosa"
            # Que la barra de título de la imagen sea la de A: sacar otra captura de A ya al frente y comparar
            r2 = _sin_aviso_de_error(e.ej("captura", ventana=nombre_a))
            creadas.append(Path(r2.removeprefix("Captura guardada en ").rstrip(".")))
            with Image.open(ruta) as i1, Image.open(creadas[-1]) as i2:
                dif = ImageChops.difference(i1.convert("RGB"), i2.convert("RGB")).getbbox()
                assert dif is None or (dif[2] - dif[0]) * (dif[3] - dif[1]) < 0.02 * i1.size[0] * i1.size[1], f"la primera captura no es de la ventana pedida (difieren en {dif})"
    finally:
        os.startfile = original
        for c in creadas:
            c.unlink(missing_ok=True)


@prueba(A, "portapapeles: escribir y leer conserva tildes, saltos de línea y emoji (y se restaura el tuyo)")
def _portapapeles():
    e = entorno()
    antes = _ps("Get-Clipboard -Raw")
    try:
        for texto in ("Hola ñandú — canción «sí»", "línea 1\nlínea 2\nlínea 3", "emoji 😀 y € y tab\taquí", "a" * 2500):
            assert e.ej("portapapeles_escribir", texto=texto) == "Copiado."
            leido = e.ej("portapapeles_leer")
            assert leido.replace("\r\n", "\n").strip() == texto.strip(), f"escribí {texto[:30]!r}, leí {leido[:30]!r}"
    finally:
        _ps("Set-Clipboard -Value @'\n" + antes + "\n'@") if antes else _ps("Set-Clipboard -Value $null")


# ---------- programas, modos, juegos ----------

@prueba(A, "programas: buscar/pendientes con winget, y qué pasa si no está instalado")
def _programas():
    import shutil

    e = entorno()
    if shutil.which("winget"):
        r = e.ej("programas", accion="buscar", nombre="vlc")
        assert "VLC" in r or "vlc" in r.lower(), r[:200]
    else:
        assert e.ej("programas", accion="buscar", nombre="vlc") == "winget no está instalado en este PC."
    assert "accion:" in e.ej("programas", accion="bailar")
    return "winget " + ("instalado" if shutil.which("winget") else "NO está instalado: la herramienta lo avisa bien")


@prueba(A, "guardar_modo / modo: crea, reemplaza y abre elementos (config/modos.json temporal)")
def _modos():
    e = Entorno(confirmar=True)
    g = e.modulo("modo")
    original, abrir_real, inicio_real = g["MODOS"], g["abrir_algo"], g["apps_del_inicio"]
    abiertos = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        g["MODOS"] = Path(d) / "modos.json"
        g["abrir_algo"] = lambda objetivo, apps=None: (abiertos.append(objetivo) or (objetivo != "NoExisteAx", f"Abriendo {objetivo}."))
        g["apps_del_inicio"] = lambda: []
        try:
            assert "Aún no tienes modos" in e.ej("modo", nombre="trabajo")
            assert "guardado con 3 elementos" in e.ej("guardar_modo", nombre="Trabajo", elementos=["Chrome", "Obsidian", "https://x.com"])
            assert "No existe el modo" in e.ej("modo", nombre="descanso") and "trabajo" in e.ej("modo", nombre="descanso")
            r = e.ej("modo", nombre="  TRABAJO ")
            assert "abrí 3 de 3" in r and abiertos == ["Chrome", "Obsidian", "https://x.com"], (r, abiertos)
            e.ej("guardar_modo", nombre="trabajo", elementos=["NoExisteAx", "Steam"])
            abiertos.clear()
            r = e.ej("modo", nombre="trabajo")
            assert "abrí 1 de 2" in r and "NoExisteAx" in r, r
            assert (Path(d) / "modos.json").read_text(encoding="utf-8").count("trabajo") == 1
        finally:
            g["MODOS"], g["abrir_algo"], g["apps_del_inicio"] = original, abrir_real, inicio_real


@prueba(A, "abrir_juego: lista los juegos de Steam sin abrir ninguno")
def _juegos():
    r = _sin_aviso_de_error(entorno().ej("abrir_juego"))
    assert r.startswith(("Juegos instalados:", "No encontré juegos")), r
    return r[:120]


# ---------- YouTube, clima, noticias, historial ----------

@prueba(A, "video_resultado: lista los 5 primeros de YouTube (sin abrir nada)")
def _video_resultado():
    e = entorno()
    r = _sin_aviso_de_error(e.ej("video_resultado", busqueda="música para estudiar", numero=0))
    lineas = r.splitlines()
    assert len(lineas) == 5 and lineas[0].startswith("1. "), f"YouTube cambió su página o no respondió: {r[:200]}"
    return lineas[0][:70]


@prueba(A, "video_resultado y reproducir: abren el enlace correcto (os.startfile interceptado)")
def _abrir_video():
    e = entorno()
    abiertos = []
    original = os.startfile
    os.startfile = lambda ruta, *a, **k: abiertos.append(ruta)
    try:
        r = _sin_aviso_de_error(e.ej("video_resultado", busqueda="lofi hip hop", numero=2))
        assert abiertos and abiertos[0].startswith("https://www.youtube.com/watch?v=") and len(abiertos[0].split("=")[1]) == 11, (r, abiertos)
        assert "Solo hay" in e.ej("video_resultado", busqueda="lofi hip hop", numero=99)
        abiertos.clear()
        _sin_aviso_de_error(e.ej("reproducir", busqueda="Don Toliver", donde="youtube_music"))
        assert abiertos[0].startswith("https://music.youtube.com/watch?v="), abiertos
        abiertos.clear()
        _sin_aviso_de_error(e.ej("reproducir", busqueda="Don Toliver", donde="youtube"))
        assert abiertos[0].startswith("https://www.youtube.com/watch?v="), abiertos
    finally:
        os.startfile = original


@prueba(A, "clima: temperatura de hoy y mañana")
def _clima():
    r = _sin_aviso_de_error(entorno().ej("clima", ciudad="Santiago"))
    assert "°C" in r and "mañana" in r, r
    return r


@prueba(A, "titulares_chile: titulares de Chile y el tope")
def _noticias():
    e = entorno()
    r = _sin_aviso_de_error(e.ej("titulares_chile", cantidad=3))
    assert r.count("\n- ") + r.startswith("- ") == 3, r
    assert len(e.ej("titulares_chile", cantidad=50).splitlines()) <= 10
    return r.splitlines()[0][:80]


@prueba(A, "historial_acciones: lee lo que se hizo hoy")
def _historial():
    r = _sin_aviso_de_error(entorno().ej("historial_acciones", cantidad=5))
    assert r.startswith("Hoy todavía no hice nada") or len(r.splitlines()) <= 5, r
    return r.splitlines()[-1][:90]


# ---------- respaldo y paquetes ----------

@prueba(A, "respaldar: commit + bundle + copia de claves, en un repositorio y carpeta HOME temporales")
def _respaldar():
    import shutil

    e = Entorno(confirmar=True)
    g = e.modulo("respaldar")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        raiz, home = Path(d) / "proyecto", Path(d) / "home"
        (raiz / "config").mkdir(parents=True)
        home.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=raiz, check=True)
        (raiz / "a.txt").write_text("hola")
        (raiz / ".env").write_text("CLAVE=secreta")
        (raiz / "config" / "ajustes.yaml").write_text("x: 1")
        original_raiz, original_home = g["RAIZ"], os.environ.get("USERPROFILE")
        g["RAIZ"] = raiz
        os.environ["USERPROFILE"] = str(home)
        try:
            r = _sin_aviso_de_error(e.ej("respaldar"))
        finally:
            g["RAIZ"] = original_raiz
            os.environ["USERPROFILE"] = original_home
        destino = home / "Documents" / "respaldos"
        assert r == f"Respaldo listo en {destino}.", r
        bundles = list(destino.glob("axiom2-*.bundle"))
        assert bundles and subprocess.run(["git", "bundle", "verify", str(bundles[0])], capture_output=True).returncode == 0, "bundle inválido"
        assert (destino / ".env").read_text() == "CLAVE=secreta" and (destino / "ajustes.yaml").exists()
        log = subprocess.run(["git", "log", "--oneline"], cwd=raiz, capture_output=True, text=True).stdout
        assert "respaldo" in log, log
        shutil.rmtree(raiz / ".git", ignore_errors=True)


@prueba(A, "paquetes_rotos: pip check del entorno")
def _paquetes():
    r = _sin_aviso_de_error(entorno().ej("paquetes_rotos"))
    return r.splitlines()[0][:100]
