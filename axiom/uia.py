"""Windows UI Automation: lo que Windows ya sabe de cada ventana (pestañas del navegador, botones, menús) por nombre.
Medido el 27/10 con Chrome: 6 pestañas en 32 ms, sin cambiar de pestaña en pantalla y sin sacar capturas del PC.
Todo corre dentro de com_inicializado(): los objetos COM no salen de cada función."""
import functools

from axiom.apps import plano
from axiom.com import com_inicializado

# Lo que se puede apretar, en orden de preferencia cuando dos nombres calzan igual.
_APRETABLES = ("Button", "MenuItem", "Hyperlink", "TabItem", "ListItem", "CheckBox", "RadioButton", "SplitButton",
               "TreeItem", "ComboBox")


@functools.cache
def _modulo():
    import comtypes.client

    return comtypes.client.GetModule("UIAutomationCore.dll")


def _automatizacion():
    import comtypes.client

    uia = _modulo()
    return uia, comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)


def _pestanas_de(uia, auto, h) -> list:
    condicion = auto.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, uia.UIA_TabItemControlTypeId)
    elementos = auto.ElementFromHandle(h).FindAll(uia.TreeScope_Descendants, condicion)
    return [elementos.GetElement(i) for i in range(elementos.Length)]


def listar_pestanas(ventanas: list[tuple[int, str]]) -> list[tuple[int, str]]:
    """(handle de la ventana, nombre de la pestaña) de todas las pestañas de esas ventanas del navegador."""
    with com_inicializado():
        uia, auto = _automatizacion()
        return [(h, p.CurrentName) for h, _t in ventanas for p in _pestanas_de(uia, auto, h)]


def elegir(nombres: list[str], buscado: str) -> int | None:
    """El índice del nombre que mejor calza: igual, empieza así o lo contiene (sin tildes ni mayúsculas)."""
    q = plano(buscado)
    for calza in (lambda n: n == q, lambda n: n.startswith(q), lambda n: q in n):
        for i, nombre in enumerate(nombres):
            if calza(plano(nombre)):
                return i
    return None


def seleccionar_pestana(ventanas: list[tuple[int, str]], buscado: str) -> tuple[int, str] | None:
    """Activa la pestaña que calza (sin recorrerlas en pantalla). (handle de su ventana, nombre) o None."""
    with com_inicializado():
        uia, auto = _automatizacion()
        todas = [(h, p) for h, _t in ventanas for p in _pestanas_de(uia, auto, h)]
        i = elegir([p.CurrentName for _h, p in todas], buscado)
        if i is None:
            return None
        h, pestana = todas[i]
        patron = pestana.GetCurrentPattern(uia.UIA_SelectionItemPatternId)
        patron.QueryInterface(uia.IUIAutomationSelectionItemPattern).Select()
        return h, pestana.CurrentName


def _condicion(uia, auto):
    """Solo lo que se puede apretar: en Chrome, recorrer todo eran miles de elementos."""
    codigos = {getattr(uia, f"UIA_{t}ControlTypeId"): t for t in _APRETABLES}
    condicion = None
    for codigo in codigos:
        una = auto.CreatePropertyCondition(uia.UIA_ControlTypePropertyId, codigo)
        condicion = una if condicion is None else auto.CreateOrCondition(condicion, una)
    return codigos, condicion


def _visibles(uia, auto, h, maximo: int = 1500):
    """(elemento, tipo, nombre, (izq, arriba, der, abajo)) de lo apretable, con nombre y a la vista."""
    codigos, condicion = _condicion(uia, auto)
    elementos = auto.ElementFromHandle(h).FindAll(uia.TreeScope_Descendants, condicion)
    for i in range(min(elementos.Length, maximo)):
        el = elementos.GetElement(i)
        nombre = (el.CurrentName or "").strip()
        if len(nombre) < 2 or el.CurrentIsOffscreen:
            continue
        r = el.CurrentBoundingRectangle
        if r.right > r.left and r.bottom > r.top:
            yield el, codigos.get(el.CurrentControlType, "ComboBox"), nombre, (r.left, r.top, r.right, r.bottom)


def _elegido(uia, auto, h, descripcion: str):
    """El elemento cuyo nombre aparece en la descripción, o None si no hay uno claro."""
    q = f" {plano(descripcion)} "
    candidatos = []
    for el, control, nombre, (izq, arriba, der, abajo) in _visibles(uia, auto, h):
        if f" {plano(nombre)} " in q or (len(nombre) > 3 and plano(nombre) in q):
            candidatos.append(((len(nombre), -_APRETABLES.index(control)), el, control, (izq + der) // 2,
                               (arriba + abajo) // 2, nombre))
    if not candidatos:
        return None
    mejor = max(candidatos, key=lambda c: c[0])
    empates = [c for c in candidatos if c[0] == mejor[0] and c[5] == mejor[5]]
    return None if len(empates) > 1 else mejor[1:]  # dos «Guardar» iguales: que decida la visión


def buscar_elemento(h, descripcion: str) -> tuple[int, int, str] | None:
    """Un elemento que se puede apretar cuyo nombre aparece en la descripción («el botón Guardar de Paint» -> Guardar).
    (x, y) de su centro en píxeles de pantalla y su nombre; None si no hay uno claro (ahí sirve la visión)."""
    with com_inicializado():
        uia, auto = _automatizacion()
        hallado = _elegido(uia, auto, h, descripcion)
        return None if hallado is None else hallado[2:]


def _invocar(uia, el, control: str) -> bool:
    """Lo aprieta por UI Automation, sin mover el ratón (como opensky, app/controls/windows.js, MIT): Invoke en botones
    y enlaces, Toggle en casillas, Select en pestañas y listas. False si el control no ofrece ninguno."""
    for patron_id, interfaz, metodo in (
            (uia.UIA_InvokePatternId, uia.IUIAutomationInvokePattern, "Invoke"),
            (uia.UIA_TogglePatternId, uia.IUIAutomationTogglePattern, "Toggle"),
            (uia.UIA_SelectionItemPatternId, uia.IUIAutomationSelectionItemPattern, "Select")):
        if metodo == "Toggle" and control != "CheckBox":
            continue
        if metodo == "Select" and control not in ("TabItem", "ListItem", "RadioButton", "TreeItem"):
            continue
        try:
            patron = el.GetCurrentPattern(patron_id)
            if not patron:
                continue
            getattr(patron.QueryInterface(interfaz), metodo)()
            return True
        except Exception:  # noqa: BLE001 - el control no lo soporta: queda el clic con el ratón
            continue
    return False


def apretar(h, descripcion: str) -> tuple[int, int, str, bool] | None:
    """Como buscar_elemento, pero si el control lo permite lo aprieta sin mover el ratón. (x, y, nombre, apretado);
    apretado=False: hay que hacer clic en (x, y). None si no hay uno claro."""
    with com_inicializado():
        uia, auto = _automatizacion()
        hallado = _elegido(uia, auto, h, descripcion)
        if hallado is None:
            return None
        el, control, x, y, nombre = hallado
        return x, y, nombre, _invocar(uia, el, control)


def controles(h, limite: int = 48) -> list[dict]:
    """Los controles con nombre de la ventana, de arriba abajo y de izquierda a derecha, para numerarlos en pantalla
    («muestra números», idea de opensky: app/controls/numbers.js). Cada uno: nombre, tipo y caja en píxeles."""
    with com_inicializado():
        uia, auto = _automatizacion()
        vistos, lista = set(), []
        for _el, control, nombre, caja in _visibles(uia, auto, h):
            if caja in vistos:
                continue
            vistos.add(caja)
            lista.append({"nombre": nombre[:96], "tipo": control, "caja": caja})
    lista.sort(key=lambda c: (c["caja"][1] // 12, c["caja"][0]))  # misma fila (±12 px): de izquierda a derecha
    return lista[:limite]


def apretar_en(h, caja: tuple[int, int, int, int], nombre: str) -> bool | None:
    """Aprieta sin mover el ratón el control que sigue en esa caja con ese nombre. None si ya no está igual (la
    ventana cambió: no se hace nada); False si está pero no se deja apretar así (queda el clic con el ratón)."""
    with com_inicializado():
        uia, auto = _automatizacion()
        for el, control, n, c in _visibles(uia, auto, h):
            if c == tuple(caja) and n[:96] == nombre:
                return _invocar(uia, el, control)
    return None
