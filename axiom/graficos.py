"""Gráficos de AXIOM en PNG con Pillow (sin dependencias nuevas): velas con el plan dibujado (entrada, stop, objetivo,
zona) y un panel de mini-curvas para la lista de vigilancia. Paleta del HUD: fondo #0E1015, cian, verde, azul, ámbar y
rojo. Se dibuja al doble de tamaño y se reduce, para que líneas y letras queden suaves en el chat y en Telegram."""
import math
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONDO, PANEL, REJILLA = (14, 16, 21), (22, 25, 33), (36, 40, 51)
TEXTO, TENUE = (229, 231, 235), (139, 147, 161)
CIAN, VERDE, AZUL, AMBAR, ROJO = (103, 232, 249), (52, 211, 153), (96, 165, 250), (251, 191, 36), (248, 113, 113)
E = 2  # se dibuja al doble y se reduce
ANCHO, ALTO = 1280, 720
MESES = ("ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic")


def num(x, dec: int = 2) -> str:
    """1234.5 -> «1.234,50» (como se escribe en Chile)."""
    return f"{x:,.{dec}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def precio(x) -> str:
    return "—" if x is None else num(x, 1 if abs(x) >= 1000 else 2 if abs(x) >= 10 else 4)


def _fuente(tam: int, negrita: bool = False):
    for nombre in (("segoeuib.ttf", "seguisb.ttf") if negrita else ("segoeui.ttf",)) + ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(nombre, tam * E)
        except OSError:
            continue
    return ImageFont.load_default(tam * E)


def _rayas(d: ImageDraw.ImageDraw, x0: float, x1: float, y: float, color, ancho: int = 2, trazo: int = 10) -> None:
    x = x0
    while x < x1:
        d.line([(x, y), (min(x + trazo * E, x1), y)], fill=color, width=ancho * E)
        x += trazo * 2 * E


def _guardar(img: Image.Image, destino: Path) -> Path:
    destino.parent.mkdir(parents=True, exist_ok=True)
    img.resize((img.width // E, img.height // E), Image.LANCZOS).save(destino, optimize=True)
    return destino


def _etiqueta(d: ImageDraw.ImageDraw, x: float, y: float, texto: str, color, fuente) -> None:
    """Cajita de color en el eje de precios (como en TradingView)."""
    ancho = d.textlength(texto, font=fuente)
    d.rounded_rectangle([x, y - 13 * E, x + ancho + 14 * E, y + 13 * E], radius=5 * E, fill=color)
    d.text((x + 7 * E, y), texto, fill=FONDO, font=fuente, anchor="lm")


def velas(destino: Path, titulo: str, linea2: str, linea3: str, t, o, h, l, c, medias: dict | None = None,
          niveles: list | None = None, zona: tuple | None = None, volumen=None) -> Path:
    """Velas diarias con medias, niveles del plan [(precio, color, nombre)], zona de entrada y volumen."""
    n = len(c)
    if n < 2:
        raise ValueError("no hay precios suficientes para graficar")
    img = Image.new("RGB", (ANCHO * E, ALTO * E), FONDO)
    d = ImageDraw.Draw(img, "RGBA")
    izq, der, arriba, abajo = 28 * E, (ANCHO - 118) * E, 128 * E, (ALTO - 44) * E
    banda = 64 * E if volumen else 0
    piso = abajo - banda - (10 * E if volumen else 0)

    valores = [v for v in (*h, *l) if v is not None]
    valores += [p for p, _c, _n in niveles or []] + list(zona or ())
    for serie, _color in (medias or {}).values():
        valores += [v for v in serie if v is not None]
    bajo, alto = min(valores), max(valores)
    margen = (alto - bajo) * 0.05 or abs(alto) * 0.01 or 1
    bajo, alto = bajo - margen, alto + margen

    def y(p):
        return arriba + (alto - p) / (alto - bajo) * (piso - arriba)

    paso = (der - izq) / n

    def x(i):
        return izq + paso * (i + 0.5)

    chica, normal = _fuente(13), _fuente(15)
    for k in range(6):  # rejilla y precios
        p = bajo + (alto - bajo) * k / 5
        d.line([(izq, y(p)), (der, y(p))], fill=REJILLA, width=E)
        d.text((der + 12 * E, y(p)), precio(p), fill=TENUE, font=chica, anchor="lm")
    for i in range(0, n, max(1, n // 7)):  # fechas
        f = datetime.fromtimestamp(t[i])
        d.text((x(i), abajo + 16 * E), f"{f.day} {MESES[f.month - 1]}", fill=TENUE, font=chica, anchor="mm")

    if zona:
        d.rectangle([izq, y(max(zona)), der, y(min(zona))], fill=(*CIAN, 34))
    if volumen:
        tope = max(v or 0 for v in volumen) or 1
        for i, v in enumerate(volumen):
            color = VERDE if c[i] >= o[i] else ROJO
            d.rectangle([x(i) - paso * 0.32, abajo - banda * (v or 0) / tope, x(i) + paso * 0.32, abajo], fill=(*color, 70))
    for nombre, (serie, color) in (medias or {}).items():
        puntos = [(x(i), y(v)) for i, v in enumerate(serie[-n:]) if v is not None]
        if len(puntos) > 1:
            d.line(puntos, fill=(*color, 210), width=2 * E, joint="curve")
    for i in range(n):  # velas
        color = VERDE if c[i] >= o[i] else ROJO
        d.line([(x(i), y(h[i])), (x(i), y(l[i]))], fill=color, width=max(E, int(paso * 0.12)))
        cuerpo = sorted((y(o[i]), y(c[i])))
        d.rectangle([x(i) - paso * 0.34, cuerpo[0], x(i) + paso * 0.34, max(cuerpo[1], cuerpo[0] + E)], fill=color)
    etiquetas = [(y(c[-1]), precio(c[-1]), CIAN)]  # el último precio y cada nivel del plan
    for p, color, nombre in niveles or []:
        _rayas(d, izq, der, y(p), (*color, 230))
        etiquetas.append((y(p), f"{nombre} {precio(p)}", color))
    etiquetas.sort()
    for k in range(1, len(etiquetas)):  # el precio pegado a la entrada no tapa su etiqueta: la corre hacia abajo
        if etiquetas[k][0] - etiquetas[k - 1][0] < 28 * E:
            etiquetas[k] = (etiquetas[k - 1][0] + 28 * E, *etiquetas[k][1:])
    for ye, texto, color in etiquetas:
        _etiqueta(d, der + 4 * E, ye, texto, color, chica)

    d.text((izq, 26 * E), titulo, fill=TEXTO, font=_fuente(28, True))
    d.text((izq, 70 * E), linea2, fill=TENUE, font=normal)
    d.text((izq, 96 * E), linea3, fill=CIAN, font=normal)
    marca = f"AXIOM · tu app de trading · {datetime.now():%d/%m %H:%M}"
    d.text(((ANCHO - 28) * E, 30 * E), marca, fill=TENUE, font=chica, anchor="ra")
    leyenda = [(nombre, color) for nombre, (_s, color) in (medias or {}).items()]
    xl = (ANCHO - 28) * E
    for nombre, color in reversed(leyenda):
        ancho = d.textlength(nombre, font=chica)
        d.text((xl, 56 * E), nombre, fill=color, font=chica, anchor="ra")
        xl -= ancho + 22 * E
    return _guardar(img, destino)


def panel(destino: Path, titulo: str, subtitulo: str, filas: list[dict]) -> Path:
    """Una tarjeta por activo: símbolo, precio, cambio del día y su curva; etiqueta si hoy tiene setup."""
    columnas, gap, margen, cab = 4, 16, 28, 92
    ancho_celda = (ANCHO - 2 * margen - (columnas - 1) * gap) / columnas
    alto_celda = 150
    renglones = max(1, math.ceil(len(filas) / columnas))
    alto = cab + renglones * (alto_celda + gap) + margen
    img = Image.new("RGB", (ANCHO * E, alto * E), FONDO)
    d = ImageDraw.Draw(img, "RGBA")
    d.text((margen * E, 24 * E), titulo, fill=TEXTO, font=_fuente(28, True))
    d.text((margen * E, 62 * E), subtitulo, fill=TENUE, font=_fuente(15))
    d.text(((ANCHO - margen) * E, 30 * E), "AXIOM", fill=CIAN, font=_fuente(15, True), anchor="ra")
    grande, chica = _fuente(20, True), _fuente(14)
    for k, f in enumerate(filas):
        x0 = (margen + (k % columnas) * (ancho_celda + gap)) * E
        y0 = (cab + (k // columnas) * (alto_celda + gap)) * E
        x1, y1 = x0 + ancho_celda * E, y0 + alto_celda * E
        cambio = f.get("cambio")
        color = TENUE if cambio is None else VERDE if cambio >= 0 else ROJO
        d.rounded_rectangle([x0, y0, x1, y1], radius=12 * E, fill=PANEL, outline=(*color, 90), width=E)
        d.text((x0 + 14 * E, y0 + 12 * E), f["simbolo"], fill=TEXTO, font=grande)
        d.text((x0 + 14 * E, y0 + 42 * E), f["precio"], fill=TENUE, font=chica)
        signo = "" if cambio is None else ("+" if cambio > 0 else "")
        d.text((x1 - 14 * E, y0 + 12 * E), "—" if cambio is None else f"{signo}{num(cambio, 1)} %", fill=color,
               font=grande, anchor="ra")
        serie = [v for v in f.get("cierres") or [] if v is not None]
        if len(serie) > 1:
            bajo, alto_s = min(serie), max(serie)
            rango = (alto_s - bajo) or 1
            sx0, sx1, sy0, sy1 = x0 + 14 * E, x1 - 14 * E, y0 + 72 * E, y1 - 16 * E
            puntos = [(sx0 + (sx1 - sx0) * i / (len(serie) - 1), sy1 - (sy1 - sy0) * (v - bajo) / rango)
                      for i, v in enumerate(serie)]
            curva = VERDE if serie[-1] >= serie[0] else ROJO
            d.polygon([*puntos, (sx1, sy1), (sx0, sy1)], fill=(*curva, 36))
            d.line(puntos, fill=curva, width=2 * E, joint="curve")
            d.ellipse([puntos[-1][0] - 4 * E, puntos[-1][1] - 4 * E, puntos[-1][0] + 4 * E, puntos[-1][1] + 4 * E], fill=curva)
        if f.get("etiqueta"):  # bajo el cambio del día, a la derecha
            texto = f["etiqueta"].lower()
            ancho = d.textlength(texto, font=chica)
            d.rounded_rectangle([x1 - 26 * E - ancho, y0 + 42 * E, x1 - 14 * E, y0 + 62 * E], radius=8 * E, fill=(*CIAN, 40))
            d.text((x1 - 20 * E, y0 + 52 * E), texto, fill=CIAN, font=chica, anchor="rm")
    return _guardar(img, destino)
