"""PDF, Word y Excel (portado de office_tool de v1)."""
from pathlib import Path
from typing import Annotated

from axiom.herramientas import herramienta
from axiom.secretos import nivel_lectura

MAX = 6000


def _recortar(texto: str) -> str:
    return texto[:MAX] + ("\n[... recortado]" if len(texto) > MAX else "")


@herramienta(riesgo=lambda a, _c: nivel_lectura(a.get("ruta", "")))
def leer_pdf(ruta: Annotated[str, "Ruta del PDF"]) -> str:
    """Extrae el texto de un PDF."""
    from pypdf import PdfReader

    texto = "\n".join(p.extract_text() or "" for p in PdfReader(Path(ruta).expanduser()).pages).strip()
    return _recortar(texto) if texto else "El PDF no tiene texto extraíble (¿es un escaneo?)."


@herramienta(riesgo=lambda a, _c: nivel_lectura(a.get("ruta", "")))
def leer_word(ruta: Annotated[str, "Ruta del .docx"]) -> str:
    """Extrae el texto de un documento Word (.docx)."""
    from docx import Document

    return _recortar("\n".join(p.text for p in Document(Path(ruta).expanduser()).paragraphs))


@herramienta(riesgo=lambda a, _c: nivel_lectura(a.get("ruta", "")))
def leer_excel(ruta: Annotated[str, "Ruta del .xlsx"], filas: int = 20) -> str:
    """Muestra las hojas de un Excel y las primeras filas de la primera hoja."""
    from openpyxl import load_workbook

    libro = load_workbook(Path(ruta).expanduser(), read_only=True, data_only=True)
    try:
        hoja = libro[libro.sheetnames[0]]
        lineas = [f"Hojas: {', '.join(libro.sheetnames)}", f"Primeras filas de '{hoja.title}':"]
        lineas += [" | ".join("" if v is None else str(v) for v in fila) for _, fila in zip(range(filas), hoja.iter_rows(values_only=True))]
    finally:
        libro.close()  # en modo lectura queda abierto: Excel no podría guardar encima mientras tanto
    return _recortar("\n".join(lineas))


# Crear uno nuevo solo queda en el log; reemplazar uno que existe se confirma.
@herramienta(riesgo=lambda args, _c: "preguntar" if Path(args.get("ruta", "")).expanduser().exists() else "vigilar")
def crear_word(ruta: Annotated[str, "Dónde guardar el .docx"], titulo: str, parrafos: list[str]) -> str:
    """Crea un documento Word con un título y una lista de párrafos."""
    from docx import Document

    doc = Document()
    doc.add_heading(titulo, level=1)
    for parrafo in parrafos:
        doc.add_paragraph(parrafo)
    destino = Path(ruta).expanduser()
    destino.parent.mkdir(parents=True, exist_ok=True)
    doc.save(destino)
    return f"Documento creado en {destino}."
