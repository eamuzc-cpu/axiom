"""Personalidad: modos Axi/AXIOM, barra de humor por voz, frases propias, gustos anotados y avisos de bienestar."""
import asyncio
from datetime import datetime
from pathlib import Path

import pytest

from axiom import config
from axiom.bienestar import PAUSA_REAL_S, Bienestar
from axiom.nucleo.conversacion import ConversacionMixin
from axiom.nucleo.personalidad import PersonalidadMixin, tiempo_dicho
from axiom.personalidad import Frases, Gustos, bloque, comando, modo_por_nombre, solo_nombre

RAIZ = Path(__file__).resolve().parents[1]
CATEGORIAS = ("cambio_modo", "ya_en_modo", "llamado", "humor_sube", "humor_baja", "humor_cero", "humor_tope",
              "humor_igual", "cambio_cerebro", "saludo_manana", "animo_manana", "pausa", "estilo", "ver_calendario",
              "cerrar_calendario", "ver_correo", "ver_clima", "ver_ventana", "cerrar_ventana", "pomodoro_fin_foco",
              "pomodoro_fin_descanso", "pomodoro_fin")


# ---------- comandos y nombre ----------

@pytest.mark.parametrize("texto, esperado", [
    ("modo Axi", {"modo": "axi"}),
    ("modo relajado", {"modo": "axi"}),
    ("pasa a modo concentración", {"modo": "axiom"}),
    ("modo AXIOM", {"modo": "axiom"}),
    ("más humor", {"humor": ("+", 2)}),
    ("menos bromas por favor", {"humor": ("-", 2)}),
    ("sin bromas", {"humor": ("=", 0)}),
    ("humor en 8", {"humor": ("=", 8)}),
    ("pon el humor al siete", {"humor": ("=", 7)}),
    ("modo Axi con humor en 9", {"modo": "axi", "humor": ("=", 9)}),
])
def test_comandos_de_personalidad(texto, esperado):
    assert comando(texto) == esperado


def test_un_pedido_largo_que_nombra_el_humor_va_al_cerebro():
    assert comando("explícame por qué el humor de los chilenos es tan particular según los expertos") is None
    assert comando("abre steam") is None


@pytest.mark.parametrize("texto, modo", [
    ("Axi, pon música", "axi"),
    ("oye axi pon música", "axi"),
    ("AXIOM, abre el informe", "axiom"),
    ("Axión, revisa el correo", "axiom"),
    ("abre el proyecto axiom", None),  # el nombre en medio del pedido no cambia el modo
    ("taxi a la casa", None),
])
def test_el_nombre_al_principio_cambia_el_modo(texto, modo):
    assert modo_por_nombre(texto) == modo


@pytest.mark.parametrize("oido, corregido", [
    ("eh aksi pone la musica", "eh Axi pone la musica"),  # visto en el registro
    ("Axy, abre el calendario", "Axi, abre el calendario"),
    ("aksy pon música", "Axi pon música"),
    ("Aksí, ¿qué hora es?", "Axi, ¿qué hora es?"),
    ("Axión, revisa el correo", "AXIOM, revisa el correo"),
    ("Así, pon la música", "Axi, pon la música"),  # «así» al principio y con coma: era el nombre
    ("hazlo así, por favor", "hazlo así, por favor"),  # en medio de la frase es la palabra de siempre
    ("toma un taxi", "toma un taxi"),
])
def test_el_nombre_mal_transcrito_se_corrige(oido, corregido):
    from axiom.personalidad import normalizar_nombre

    assert normalizar_nombre(oido) == corregido
    if corregido.lower().startswith(("axi", "eh axi")):
        assert modo_por_nombre(corregido) in ("axi", "axiom")  # y ahora sí cambia el modo


def test_solo_el_nombre():
    assert solo_nombre("Axi.") and solo_nombre("oye AXIOM")
    assert not solo_nombre("Axi, pon música")


def test_el_bloque_lleva_modo_humor_ejemplos_y_gustos():
    b = bloque("axiom", 2, ["Hecho."], ["explicar con ejemplos"])
    assert "Modo AXIOM" in b and "Humor 2/10" in b and "«Hecho.»" in b and "1. explicar con ejemplos" in b


def test_el_bloque_pide_la_etiqueta_de_tono_solo_si_el_orbe_reacciona():
    assert "[tono: alegre]" in bloque("axi", 7, [], [], pedir_tono=True)
    assert "[tono:" not in bloque("axi", 7, [], [], pedir_tono=False)


@pytest.mark.parametrize("texto, limpio, tono", [
    ("Listo, ya suena.\n[tono: alegre]", "Listo, ya suena.", "alegre"),
    ("Hecho. [Tono: Éxito]", "Hecho.", "exito"),
    ("Lo siento, eso cansa. [tono: empático]", "Lo siento, eso cansa.", "empatico"),
    ("Sin etiqueta.", "Sin etiqueta.", "neutro"),
    ("Raro. [tono: furioso]", "Raro.", "neutro"),
    ("[tono: serio]", "", "serio"),
])
def test_extraer_tono_quita_la_etiqueta(texto, limpio, tono):
    from axiom.personalidad import extraer_tono

    assert extraer_tono(texto) == (limpio, tono)


# ---------- frases propias ----------

def test_frases_yaml_tiene_todas_las_categorias_para_los_dos_modos():
    frases = Frases(RAIZ / "config" / "frases.yaml")
    for categoria in CATEGORIAS:
        for modo in ("axi", "axiom"):
            assert frases.opciones(categoria, modo), f"falta {categoria}/{modo}"


def test_las_marcas_se_reemplazan_y_no_repite_la_ultima(tmp_path):
    ruta = tmp_path / "frases.yaml"
    ruta.write_text('pausa:\n  axi: ["Llevas {tiempo}.", "Van {tiempo}."]\n', encoding="utf-8")
    frases = Frases(ruta)
    dichas = [frases.elegir("pausa", "axi", tiempo="dos horas") for _ in range(6)]
    assert set(dichas) <= {"Llevas dos horas.", "Van dos horas."}
    assert all(a != b for a, b in zip(dichas, dichas[1:]))


def test_una_marca_sin_dato_no_rompe_la_frase_y_axiom_usa_las_de_axi_si_faltan(tmp_path):
    ruta = tmp_path / "frases.yaml"
    ruta.write_text('llamado:\n  axi: ["Hola {nombre}."]\n', encoding="utf-8")
    assert Frases(ruta).elegir("llamado", "axiom") == "Hola {nombre}."


# ---------- gustos ----------

def test_gustos_se_anotan_sin_repetir_y_persisten(tmp_path):
    ruta = tmp_path / "gustos.json"
    gustos = Gustos(ruta)
    assert gustos.anotar_gusto("Explicar con un ejemplo práctico.") == "Anotado: Explicar con un ejemplo práctico."
    assert gustos.anotar_gusto("explicar con un ejemplo práctico").startswith("Ya lo tenía")
    assert Gustos(ruta).lista() == ["Explicar con un ejemplo práctico"]  # sobrevive a reiniciar


@pytest.mark.parametrize("texto, gusto", [
    ("Axi, me gusta mucho que me expliques las cosas con ejemplos prácticos.", "que me expliques las cosas con ejemplos prácticos"),
    ("me encanta cuando pones música tranquila", "cuando pones música tranquila"),
    ("me gustó cómo resumiste el correo", "cómo resumiste el correo"),
    ("no me gusta que hables tan rápido", None),  # no es un gusto
    ("me gusta que", None),
    ("abre steam", None),
])
def test_el_gusto_dicho_se_reconoce_sin_el_cerebro(texto, gusto):
    from axiom.personalidad import gusto_dicho

    assert gusto_dicho(texto) == gusto


def test_olvidar_gusto_por_numero(tmp_path):
    gustos = Gustos(tmp_path / "gustos.json")
    gustos.anotar_gusto("a uno")
    gustos.anotar_gusto("b dos")
    assert gustos.olvidar_gusto(1) == "Olvidado: a uno." and gustos.lista() == ["b dos"]
    assert gustos.olvidar_gusto(5).startswith("No hay")


# ---------- núcleo: humor por voz, modo, voz y avisos ----------

class _Bus:
    def __init__(self):
        self.eventos = []

    def emitir(self, tipo, **datos):
        self.eventos.append((tipo, datos))


class _Voz:
    modo = None

    def ajustar_modo(self, velocidad, tono):
        self.modo = (velocidad, tono)


class _Nucleo(PersonalidadMixin):
    def __init__(self, raiz: Path):
        (raiz / "config").mkdir(exist_ok=True)
        self.raiz = raiz
        self.cfg = {"personalidad": {"modo": "axi", "humor_axi": 7, "humor_axiom": 2,
                                     "voz_axi": {"velocidad_pct": 6, "tono_hz": 3},
                                     "voz_axiom": {"velocidad_pct": 0, "tono_hz": -2}}}
        self.bus = _Bus()
        self.voz = _Voz()
        self.frases = Frases(RAIZ / "config" / "frases.yaml")
        self.gustos = Gustos(raiz / "data" / "gustos.json")
        self.bucle = self.cola = None


def test_mas_humor_sube_dos_y_queda_guardado(tmp_path):
    n = _Nucleo(tmp_path)
    respuesta = n._comando_personalidad("más humor")
    assert n._humor() == 9
    assert respuesta in [f.format(humor=9) for f in n.frases.opciones("humor_sube", "axi")]
    assert config.cargar(tmp_path)["personalidad"]["humor_axi"] == 9  # en ajustes.yaml: la barra lo muestra


def test_el_humor_no_pasa_de_10_ni_baja_de_0(tmp_path):
    n = _Nucleo(tmp_path)
    n._comando_personalidad("humor en 10")
    assert n._comando_personalidad("más humor") in n.frases.opciones("humor_tope", "axi") and n._humor() == 10
    n._comando_personalidad("sin bromas")
    assert n._humor() == 0


def test_cambiar_de_modo_cambia_la_voz_y_se_anuncia(tmp_path):
    n = _Nucleo(tmp_path)
    n._comando_personalidad("modo AXIOM")
    assert n._modo() == "axiom" and n.voz.modo == (0, -2)
    assert ("personalidad", {"modo": "axiom", "humor": 2}) in n.bus.eventos
    assert ("tono", {"valor": "axiom"}) in n.bus.eventos  # el orbe se asienta
    n._comando_personalidad("más humor")
    assert ("tono", {"valor": "humor_sube"}) in n.bus.eventos


def test_el_humor_por_voz_cambia_solo_el_del_modo_activo(tmp_path):
    n = _Nucleo(tmp_path)
    n._cambiar_modo("axiom")
    n._comando_personalidad("más humor")
    assert n._humor("axiom") == 4 and n._humor("axi") == 7


def test_saludo_y_pausa_usan_frases_propias(tmp_path):
    n = _Nucleo(tmp_path)
    assert "Hoy es" in n._texto_aviso("saludo")
    assert "dos horas" in n._texto_aviso("pausa", 125)


@pytest.mark.parametrize("minutos, dicho", [(125, "dos horas"), (100, "una hora y media"), (45, "cuarenta y cinco minutos"),
                                             (170, "tres horas"), (60, "una hora")])
def test_tiempo_dicho(minutos, dicho):
    assert tiempo_dicho(minutos) == dicho


class _Conversa(ConversacionMixin, _Nucleo):
    activo = "gemini"

    def __init__(self, raiz):
        from types import SimpleNamespace

        super().__init__(raiz)
        self.dicho = []
        self.registro = SimpleNamespace(origen="local", pedido="")

    async def _decir(self, texto, origen):
        self.dicho.append((texto, origen))

    def activar(self, nombre):
        self.activo = nombre
        return True


def test_llamarlo_solo_por_su_nombre_cambia_el_modo_y_responde_sin_cerebro(tmp_path):
    n = _Conversa(tmp_path)
    respuesta = asyncio.run(n.procesar("AXIOM."))
    assert n._modo() == "axiom" and respuesta in n.frases.opciones("llamado", "axiom")


def test_el_aviso_se_dice_sin_pasar_por_un_cerebro_ni_quedar_como_pedido(tmp_path):
    n = _Conversa(tmp_path)
    asyncio.run(n.procesar("Buenos días.", "aviso:saludo"))
    assert n.dicho == [("Buenos días.", "programado")]
    assert not any(tipo == "pedido" for tipo, _ in n.bus.eventos)
    assert ("tono", {"valor": "saludo"}) in n.bus.eventos  # el orbe florece cuando lo dice


def test_pedir_el_calendario_lo_abre_sin_pasar_por_un_cerebro(tmp_path):
    n = _Conversa(tmp_path)
    respuesta = asyncio.run(n.procesar("Axi, ponme el calendario en pantalla"))
    assert ("ventana", {"nombre": "calendario", "accion": "mostrar", "fecha": ""}) in n.bus.eventos
    assert respuesta in n.frases.opciones("ver_calendario", "axi")


def test_modo_local_responde_con_frase_propia(tmp_path):
    n = _Conversa(tmp_path)
    respuesta = asyncio.run(n.procesar("modo local"))
    assert n.activo == "local" and "el modelo local" in respuesta


# ---------- bienestar ----------

def _bienestar(tmp_path, **cfg):
    return Bienestar(tmp_path / "bienestar.json", lambda: {"saludo_manana": True, "pausa_cada_min": 120, **cfg}, None)


def _en(minutos):
    return datetime.fromtimestamp(datetime(2026, 10, 27, 13, 0).timestamp() + minutos * 60)


def test_saluda_una_vez_en_la_manana_si_estas_frente_al_pc(tmp_path):
    b = _bienestar(tmp_path)
    assert b.revisar(datetime(2026, 10, 27, 8, 0), inactivo_s=5) == [("saludo", 0)]
    assert b.revisar(datetime(2026, 10, 27, 8, 1), inactivo_s=5) == []
    assert _bienestar(tmp_path).revisar(datetime(2026, 10, 27, 9, 0), 5) == []  # tras reiniciar AXIOM, tampoco


def test_no_saluda_en_la_tarde_ni_al_pc_solo(tmp_path):
    b = _bienestar(tmp_path)
    assert b.revisar(datetime(2026, 10, 27, 15, 0), 5) == []
    assert b.revisar(datetime(2026, 10, 28, 8, 0), inactivo_s=900) == []


def test_propone_pausa_tras_el_tiempo_seguido_y_repite_cada_30_min(tmp_path):
    b = _bienestar(tmp_path, saludo_manana=False)
    assert b.revisar(_en(0), 5) == []
    assert b.revisar(_en(119), 5) == []
    assert b.revisar(_en(120), 5) == [("pausa", 120)]
    assert b.revisar(_en(130), 5) == []
    assert b.revisar(_en(150), 5) == [("pausa", 150)]


def test_diez_minutos_sin_tocar_el_pc_cuentan_como_pausa(tmp_path):
    b = _bienestar(tmp_path, saludo_manana=False)
    b.revisar(_en(0), 5)
    b.revisar(_en(100), 5)
    b.revisar(_en(110), PAUSA_REAL_S)  # se fue 10 minutos
    b.revisar(_en(111), 5)  # volvió: el conteo parte de nuevo
    assert b.revisar(_en(200), 5) == []
    assert b.revisar(_en(231), 5) == [("pausa", 120)]


def test_pausa_en_cero_no_avisa_nunca(tmp_path):
    b = _bienestar(tmp_path, saludo_manana=False, pausa_cada_min=0)
    assert all(b.revisar(_en(m), 5) == [] for m in range(0, 600, 30))
