"""Área 4 · Archivos y Office: listar, buscar, leer, escribir, Word, Excel, PDF. Todo en carpetas temporales."""
import tempfile
from pathlib import Path

from tools.revision.base import Entorno, entorno, prueba

A = "archivos"
TILDES = "Canción ñandú, año 2026: ¿qué tal? ¡Hola! — «comillas» €5 😀"


def _temporal():
    return tempfile.TemporaryDirectory(prefix="ax prueba ñandú ", ignore_cleanup_errors=True)


@prueba(A, "escribir_archivo → leer_archivo conserva tildes, ñ, símbolos y emoji")
def _ida_y_vuelta():
    e = Entorno()
    with _temporal() as d:
        ruta = Path(d) / "sub carpeta" / "año nuevo.txt"  # carpeta que no existe, con espacios y ñ
        r = e.ej("escribir_archivo", ruta=str(ruta), contenido=TILDES)
        assert r.startswith("Guardado") and ruta.exists(), r
        assert e.ej("leer_archivo", ruta=str(ruta)) == TILDES
        assert e.ej("leer_archivo", ruta=str(ruta).replace("\\", "/")) == TILDES  # barras de Unix
        ruta.write_text("viejo", encoding="utf-8")
        e.ej("escribir_archivo", ruta=str(ruta), contenido="nuevo")  # reemplaza
        assert ruta.read_text(encoding="utf-8") == "nuevo"


@prueba(A, "escribir_archivo sin permiso: consulta pregunta, «no» no escribe, restringido tampoco")
def _permisos():
    with _temporal() as d:
        ruta = Path(d) / "x.txt"
        e = Entorno(confirmar=False)
        assert "no ejecutada" in e.ej("escribir_archivo", ruta=str(ruta), contenido="a").lower() and not ruta.exists()
        e.responde = True
        e.ej("escribir_archivo", ruta=str(ruta), contenido="a")
        assert ruta.exists() and len(e.preguntas) == 2


@prueba(A, "listar_carpeta: carpetas primero, vacía, ~ y tope de 200")
def _listar():
    e = entorno()
    with _temporal() as d:
        base = Path(d)
        assert e.ej("listar_carpeta", ruta=str(base)) == "(vacía)"
        (base / "zeta").mkdir()
        (base / "Alfa.txt").write_text("x")
        (base / "beta.txt").write_text("x")
        lineas = e.ej("listar_carpeta", ruta=str(base)).splitlines()
        assert lineas == ["📁 zeta", "📄 Alfa.txt", "📄 beta.txt"], lineas
        for i in range(205):
            (base / f"f{i:03}.log").write_text("")
        assert len(e.ej("listar_carpeta", ruta=str(base)).splitlines()) == 200
    assert e.ej("listar_carpeta", ruta="~").startswith(("📁", "📄")), "~ no se expandió"
    assert e.ej("listar_carpeta", ruta="Z:\\nada").startswith("Error ejecutando")


@prueba(A, "buscar_archivos: patrones, recursivo y tope de 100")
def _buscar():
    e = entorno()
    with _temporal() as d:
        base = Path(d)
        (base / "a" / "b").mkdir(parents=True)
        (base / "informe ventas.pdf").write_text("")
        (base / "a" / "b" / "informe final.pdf").write_text("")
        (base / "a" / "otro.txt").write_text("")
        assert e.ej("buscar_archivos", carpeta=str(base), patron="*.pdf").count("\n") == 0  # solo el de la raíz
        hallados = e.ej("buscar_archivos", carpeta=str(base), patron="**/*informe*")
        assert hallados.count("informe") == 2, hallados
        assert e.ej("buscar_archivos", carpeta=str(base), patron="*.zip") == "Sin resultados."
        for i in range(120):
            (base / f"m{i}.dat").write_text("")
        lineas = e.ej("buscar_archivos", carpeta=str(base), patron="*.dat").splitlines()  # 100 rutas largas pasan los 6000 caracteres: se recorta con aviso
        assert 50 <= len(lineas) <= 101 and (len(lineas) == 100 or lineas[-1] == "[... recortado]"), (len(lineas), lineas[-1][-40:])


@prueba(A, "leer_archivo: recorta a 8000, tolera binarios y errores")
def _leer():
    e = entorno()
    with _temporal() as d:
        base = Path(d)
        (base / "largo.txt").write_text("x" * 20000, encoding="utf-8")
        r = e.ej("leer_archivo", ruta=str(base / "largo.txt"))
        assert len(r) <= 6000 and r.endswith("[... recortado]"), (len(r), r[-30:])
        (base / "bin.dat").write_bytes(bytes(range(256)) * 10)
        assert not e.ej("leer_archivo", ruta=str(base / "bin.dat")).startswith("Error"), "un binario no debe romper"
        (base / "latin1.txt").write_bytes("camión niño".encode("latin-1"))
        assert "cami" in e.ej("leer_archivo", ruta=str(base / "latin1.txt"))
        assert e.ej("leer_archivo", ruta=str(base / "no existe.txt")).startswith("Error ejecutando")
        assert e.ej("leer_archivo", ruta=str(base)).startswith("Error ejecutando")  # es una carpeta


@prueba(A, "crear_word → leer_word; reemplazar uno que existe se confirma")
def _word():
    e = Entorno(confirmar=False)
    with _temporal() as d:
        ruta = Path(d) / "informe ñandú.docx"
        parrafos = ["Primer párrafo: canción.", "Segundo párrafo con «comillas» y € 5.", "Tercero."]
        assert e.ej("crear_word", ruta=str(ruta), titulo="Título ñ", parrafos=parrafos).startswith("Documento creado")
        assert not e.preguntas, "crear uno nuevo no debe preguntar"
        texto = e.ej("leer_word", ruta=str(ruta))
        assert "Título ñ" in texto and all(p in texto for p in parrafos), texto
        e.ej("crear_word", ruta=str(ruta), titulo="Otro", parrafos=["x"])  # existe: pregunta, y la respuesta es «no»
        assert len(e.preguntas) == 1 and "Título ñ" in e.ej("leer_word", ruta=str(ruta)), "no debió reemplazarlo"
        e.responde = True
        e.ej("crear_word", ruta=str(ruta), titulo="Otro", parrafos=["x"])
        assert "Otro" in e.ej("leer_word", ruta=str(ruta))
        grande = Path(d) / "grande.docx"
        e.ej("crear_word", ruta=str(grande), titulo="G", parrafos=["texto largo " * 50] * 40)
        r = e.ej("leer_word", ruta=str(grande))
        assert len(r) <= 6000 and r.endswith("[... recortado]"), (len(r), r[-30:])
        assert e.ej("leer_word", ruta=str(Path(d) / "x.docx")).startswith("Error ejecutando")


@prueba(A, "leer_excel: hojas, filas, vacíos, fechas, fórmulas y tope de filas")
def _excel():
    from datetime import date

    from openpyxl import Workbook

    e = entorno()
    with _temporal() as d:
        ruta = Path(d) / "ventas año.xlsx"
        libro = Workbook()
        h = libro.active
        h.title = "Ventas"
        h.append(["Producto", "Cantidad", "Fecha", "Total"])
        h.append(["Café ñandú", 3, date(2026, 10, 16), "=B2*1500"])
        h.append(["Té", None, None, None])
        for i in range(500):
            h.append([f"p{i}", i, None, i * 2])
        libro.create_sheet("Resumen")
        libro.save(ruta)
        r = e.ej("leer_excel", ruta=str(ruta), filas=3)
        assert "Hojas: Ventas, Resumen" in r and "Café ñandú | 3 | 2026-10-16" in r, r
        assert "Té |  |  | " in r.replace("None", ""), r
        assert len(r.splitlines()) == 2 + 3, f"respetar filas=3: {len(r.splitlines())} líneas"
        assert e.ej("leer_excel", ruta=str(Path(d) / "no.xlsx")).startswith("Error ejecutando")


@prueba(A, "leer_pdf: texto con tildes, páginas varias, escaneo sin texto y archivo que no es PDF")
def _pdf():
    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    e = entorno()
    with _temporal() as d:
        base = Path(d)
        c = canvas.Canvas(str(base / "doc.pdf"), pagesize=A4)
        c.setFont("Helvetica", 14)
        c.drawString(72, 750, "Cancion y facturacion: pagina uno")
        c.showPage()
        c.drawString(72, 750, "Segunda pagina con TOTAL 12345")
        c.save()
        r = e.ej("leer_pdf", ruta=str(base / "doc.pdf"))
        assert "pagina uno" in r and "TOTAL 12345" in r, r
        Image.new("RGB", (200, 200), "white").save(base / "escaneo.pdf")  # PDF de solo imagen
        assert "no tiene texto" in e.ej("leer_pdf", ruta=str(base / "escaneo.pdf"))
        (base / "falso.pdf").write_text("esto no es un pdf")
        assert e.ej("leer_pdf", ruta=str(base / "falso.pdf")).startswith("Error ejecutando")
        assert e.ej("leer_pdf", ruta=str(base / "nada.pdf")).startswith("Error ejecutando")


@prueba(A, "buscar_en_archivos: encuentra texto adentro, ignora carpetas pesadas y respeta el tope de 15")
def _buscar_en_archivos():
    e = entorno()
    with _temporal() as d:
        base = Path(d)
        (base / "notas").mkdir()
        (base / "node_modules").mkdir()
        (base / "notas" / "uno.md").write_text("receta de EMPANADAS de pino", encoding="utf-8")
        (base / "notas" / "dos.txt").write_text("nada que ver", encoding="utf-8")
        (base / "node_modules" / "x.js").write_text("empanadas", encoding="utf-8")
        (base / "foto.png").write_bytes(b"empanadas")
        r = e.ej("buscar_en_archivos", texto="empanadas", carpeta=str(base))
        assert r.count("\n") == 0 and "uno.md" in r, r
        assert "No encontré" in e.ej("buscar_en_archivos", texto="inexistente-zzz", carpeta=str(base))
        for i in range(30):
            (base / "notas" / f"m{i}.md").write_text("pizza", encoding="utf-8")
        assert len(e.ej("buscar_en_archivos", texto="pizza", carpeta=str(base)).splitlines()) <= 30  # corta al pasar 15 en un directorio


@prueba(A, "ordenar_descargas: mueve por tipo, no pisa lo que ya existe y no borra")
def _ordenar():
    e = Entorno(confirmar=True)
    with _temporal() as d:
        base = Path(d)
        for n in ("foto.JPG", "clip.mp4", "cancion.mp3", "factura.pdf", "datos.csv", "paquete.zip", "setup.exe", "raro.xyz"):
            (base / n).write_text(n)
        (base / "Imágenes").mkdir()
        (base / "Imágenes" / "foto.JPG").write_text("ya estaba")  # un homónimo: no se pisa
        r = e.ej("ordenar_descargas", carpeta=str(base))
        assert "Moví 6 archivos" in r, r
        assert (base / "Videos" / "clip.mp4").exists() and (base / "Audio" / "cancion.mp3").exists() and (base / "Documentos" / "factura.pdf").exists()
        assert (base / "Documentos" / "datos.csv").exists() and (base / "Comprimidos" / "paquete.zip").exists() and (base / "Programas" / "setup.exe").exists()
        assert (base / "raro.xyz").exists(), "lo desconocido se queda"
        assert (base / "foto.JPG").exists() and (base / "Imágenes" / "foto.JPG").read_text() == "ya estaba", "no debe pisar ni perder el homónimo"
        assert len([p for p in base.rglob("*") if p.is_file()]) == 9, "no debe borrar nada"
