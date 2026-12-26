"""Cálculos de posición y tamaño de las ventanas del HUD, sin widgets: solo rectángulos.

Así la lógica (qué borde agarras, cuánto mide el panel al cambiar de tamaño, dónde cae la burbuja)
se puede probar sin pantalla y los widgets solo la aplican."""
from PyQt6.QtCore import QPoint, QRect, QRectF, QSize

from axiom.hud.componentes import BORDE, ESQUINA, SOMBRA


def caja_visible(tamano: QRect) -> QRectF:
    """El área pintada del panel: sin el margen de la sombra."""
    return QRectF(tamano).adjusted(SOMBRA, SOMBRA, -SOMBRA, -SOMBRA)


def bordes_en(caja: QRectF, x: float, y: float) -> str:
    """Qué bordes toca el puntero: "L", "RB"... o "" si está adentro. Las esquinas agarran más área."""
    h = "L" if x <= caja.left() + ESQUINA else "R" if x >= caja.right() - ESQUINA else ""
    v = "T" if y <= caja.top() + ESQUINA else "B" if y >= caja.bottom() - ESQUINA else ""
    if h and v:
        return h + v  # esquina
    h = "L" if x <= caja.left() + BORDE else "R" if x >= caja.right() - BORDE else ""
    v = "T" if y <= caja.top() + BORDE else "B" if y >= caja.bottom() - BORDE else ""
    return h + v


def redimensionar(inicial: QRect, bordes: str, dx: int, dy: int, minimo: QSize) -> QRect:
    """Nueva geometría al arrastrar los bordes `bordes` un desplazamiento (dx, dy); nunca baja del mínimo."""
    g = QRect(inicial)
    if "L" in bordes:
        g.setLeft(min(inicial.left() + dx, inicial.right() - minimo.width()))
    if "R" in bordes:
        g.setRight(max(inicial.right() + dx, inicial.left() + minimo.width()))
    if "T" in bordes:
        g.setTop(min(inicial.top() + dy, inicial.bottom() - minimo.height()))
    if "B" in bordes:
        g.setBottom(max(inicial.bottom() + dy, inicial.top() + minimo.height()))
    return g


def destino_panel(orbe: QRect, pantalla: QRect, ancho: int, alto: int) -> QRect:
    """Dónde se abre el chat: junto al orbe, del lado donde haya espacio, sin salirse de la pantalla."""
    x = orbe.right() - ancho + 10 if orbe.center().x() > pantalla.center().x() else orbe.left() - 10
    y = orbe.top() - alto + 30 if orbe.center().y() > pantalla.center().y() else orbe.bottom() - 30
    x = max(pantalla.left(), min(x, pantalla.right() - ancho))
    y = max(pantalla.top(), min(y, pantalla.bottom() - alto))
    return QRect(x, y, ancho, alto)


def inicio_animacion(destino: QRect, orbe: QRect) -> tuple[QRect, str]:
    """Entra desde 94 % del tamaño, anclado a la esquina del orbe: nada aparece de la nada.
    Devuelve (geometría inicial, esquina "LT"/"RB"... que queda cerca del orbe)."""
    ancla_x = destino.right() if orbe.center().x() > destino.center().x() else destino.left()
    ancla_y = destino.bottom() if orbe.center().y() > destino.center().y() else destino.top()
    esquina = ("L" if ancla_x == destino.right() else "R") + ("T" if ancla_y == destino.bottom() else "B")
    inicio = QRect(0, 0, int(destino.width() * 0.94), int(destino.height() * 0.94))
    inicio.moveCenter(QPoint(int(destino.center().x() + (ancla_x - destino.center().x()) * 0.06),
                             int(destino.center().y() + (ancla_y - destino.center().y()) * 0.06)))
    return inicio, esquina


def al_lado(junto_a: QRect, pantalla: QRect, ancho: int, alto: int, separacion: int = 10) -> tuple[int, int]:
    """Una ventana flotante junto a otra (el calendario junto al chat): del lado con más espacio, a la misma altura,
    sin salirse de la pantalla. Las dos traen el margen de la sombra, así que lo visible queda a `separacion` px."""
    if junto_a.center().x() > pantalla.center().x():  # el chat está a la derecha: el calendario va a su izquierda
        x = junto_a.left() - ancho + 2 * SOMBRA - separacion
    else:
        x = junto_a.right() + 1 - 2 * SOMBRA + separacion
    x = max(pantalla.left(), min(x, pantalla.right() + 1 - ancho))
    y = max(pantalla.top(), min(junto_a.top(), pantalla.bottom() + 1 - alto))
    return x, y


def alrededor(vecino: QRect, ancho: int, alto: int, separacion: int = 10) -> list[tuple[int, int]]:
    """Las cuatro posiciones pegadas a otra ventana (las dos con su margen de sombra): derecha, izquierda, abajo y
    arriba, alineadas a su borde."""
    solape = 2 * SOMBRA - separacion  # las sombras se pisan; lo visible queda a `separacion` px
    return [(vecino.right() + 1 - solape, vecino.top()), (vecino.left() - ancho + solape, vecino.top()),
            (vecino.left(), vecino.bottom() + 1 - solape), (vecino.left(), vecino.top() - alto + solape)]


def lugar_libre(ancho: int, alto: int, ocupados: list[QRect], pantalla: QRect, candidatos: list[tuple[int, int]],
                margen: int = SOMBRA, separacion: int = 10, paso: int = 24) -> tuple[int, int]:
    """La regla para que las ventanas no se pisen al aparecer. `ocupados`: las partes visibles de lo que ya está en
    pantalla (chat, orbe, otras ventanas). Devuelve la primera candidata donde lo visible de esta ventana no toca nada
    y cabe en la pantalla; si ninguna sirve, busca un hueco recorriendo la pantalla (de arriba a la derecha, que es
    donde suele quedar el orbe); si no hay hueco, la primera candidata dentro de la pantalla."""
    def sirve(x: int, y: int) -> bool:
        caja = QRect(x + margen, y + margen, ancho - 2 * margen, alto - 2 * margen)
        if not pantalla.contains(caja):
            return False
        holgada = caja.adjusted(-separacion, -separacion, separacion, separacion)
        return not any(holgada.intersects(o) for o in ocupados)

    for x, y in candidatos:
        if sirve(x, y):
            return x, y
    for y in range(pantalla.top() - margen, pantalla.bottom() + margen - alto + 2, paso):
        for x in range(pantalla.right() + margen - ancho + 1, pantalla.left() - margen - 1, -paso):
            if sirve(x, y):
                return x, y
    x, y = candidatos[0] if candidatos else (pantalla.left(), pantalla.top())
    return (max(pantalla.left() - margen, min(x, pantalla.right() + 1 + margen - ancho)),
            max(pantalla.top() - margen, min(y, pantalla.bottom() + 1 + margen - alto)))


def repartir(tamanos: list[tuple[int, int]], area: QRect, margen: int = SOMBRA,
             separacion: int = 16) -> list[tuple[int, int]]:
    """Las ventanas de la bienvenida, parejas por la pantalla (pedido 2026-10-30: antes caían todas en el mismo hueco,
    apiladas): en una fila con el mismo espacio entre todas si caben, si no en 2, 3… filas. Cada una centrada en su
    fila; si de ninguna forma caben, las filas que menos se pisan, y se pisan por igual. Los tamaños traen la sombra."""
    visibles = [(w - 2 * margen, h - 2 * margen) for w, h in tamanos]
    if not visibles:
        return []

    def en_filas(filas: int) -> list[list[tuple[int, int]]]:
        por_fila = -(-len(visibles) // filas)
        return [visibles[i:i + por_fila] for i in range(0, len(visibles), por_fila)]

    def apretura(trozos) -> float:  # > 1 = no cabe (cuánto falta en lo más justo: ancho o alto)
        ancho = max(sum(w for w, _ in t) + separacion * (len(t) + 1) for t in trozos)
        alto = sum(max(h for _, h in t) for t in trozos) + separacion * (len(trozos) + 1)
        return max(ancho / area.width(), alto / area.height())

    opciones = [en_filas(f) for f in range(1, len(visibles) + 1)]
    trozos = next((t for t in opciones if apretura(t) <= 1), None) or min(opciones, key=apretura)
    altos = [max(h for _, h in t) for t in trozos]
    hueco_v = (area.height() - sum(altos)) / (len(trozos) + 1)
    posiciones, y = [], area.top() + hueco_v
    for trozo, alto in zip(trozos, altos):
        hueco = (area.width() - sum(w for w, _ in trozo)) / (len(trozo) + 1)
        x = area.left() + hueco
        for w, h in trozo:
            posiciones.append((round(x) - margen, round(y + (alto - h) / 2) - margen))
            x += w + hueco
        y += alto + hueco_v
    return posiciones


def ubicar_burbuja(orbe: QRect, pantalla: QRect, ancho: int, alto: int) -> tuple[int, int]:
    """La burbuja sale a un lado del orbe (el lado contrario a donde está el orbe en la pantalla)."""
    izquierda = orbe.center().x() > pantalla.center().x()
    x = orbe.left() - ancho + SOMBRA + 4 if izquierda else orbe.right() - SOMBRA - 4
    y = orbe.center().y() - alto // 2
    return (max(pantalla.left(), min(x, pantalla.right() - ancho)),
            max(pantalla.top(), min(y, pantalla.bottom() - alto)))


def posicion_orbe(guardada: dict, defecto: tuple[int, int], pantallas: list[QRect], lado: int) -> tuple[int, int]:
    """Donde quedó el orbe la última vez, si ese monitor sigue conectado; si no, la esquina por defecto."""
    try:
        x, y = guardada["orbe"]
        visible = any(QRect(x, y, lado, lado).intersects(p) for p in pantallas)
        return (x, y) if visible else defecto  # si desconectaste ese monitor, vuelve a la esquina
    except (KeyError, TypeError, ValueError):
        return defecto
