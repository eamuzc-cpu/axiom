import numpy as np

from axiom.hud.enjambre import (DURACION, FRENO_MAX, PARAMETROS, TEMPERAMENTO, Enjambre, envolvente, esfera_fibonacci,
                                fuerza_reaccion, guino_permitido, parametros)

CENTRO, R = (80.0, 80.0), 30.0


def _correr(e: Enjambre, fase: str, segundos: float, t0: float = 0.0, **kw):
    t = t0
    for _ in range(int(segundos * 60)):
        t += 1 / 60
        salida = e.paso(1 / 60, t, fase, CENTRO, R, **kw)
    return salida


def _distancias(x, y):
    return np.hypot(x - CENTRO[0], y - CENTRO[1])


def test_esfera_de_fibonacci_pareja():
    puntos = esfera_fibonacci(600)
    assert puntos.shape == (600, 3) and np.allclose(np.linalg.norm(puntos, axis=1), 1)
    assert abs(puntos[:, 1].mean()) < 0.01  # ni arriba ni abajo de más


def test_nace_disperso_y_se_arma_en_la_esfera():
    e = Enjambre(600)
    x, y, _p, alfa = e.paso(1 / 60, 0.0, "reposo", CENTRO, R)
    assert _distancias(x, y).mean() > 2 * R and alfa.max() < 0.2  # recién nacido: lejos y apagado
    x, y, _p, alfa = _correr(e, "reposo", 3)
    d = _distancias(x, y)
    assert d.max() < R * 1.15 and alfa.max() > 0.5  # armado: dentro de la esfera y encendido


def test_todos_los_estados_sin_nan_y_pensando_saca_orbitas():
    e = Enjambre(300)
    _correr(e, "reposo", 2)
    for fase in PARAMETROS:
        x, y, prof, alfa = _correr(e, fase, 1.5, nivel=0.8, voz=0.7)
        assert np.isfinite(x).all() and np.isfinite(y).all() and np.isfinite(alfa).all()
        assert ((0 <= prof) & (prof <= 1)).all() and ((0 <= alfa) & (alfa <= 1)).all()
    x, y, _p, _a = _correr(e, "pensando", 2)
    assert _distancias(x, y)[e.orbitan].max() > R * 1.3  # un tercio orbita afuera


def test_desvanecer_estallar_y_el_mouse():
    e = Enjambre(300)
    _correr(e, "reposo", 3)
    e.estallar()
    x, y, _p, _a = _correr(e, "error", 0.3)
    assert _distancias(x, y).max() > R * 1.3  # estalla...
    x, y, _p, _a = _correr(e, "reposo", 3)
    assert _distancias(x, y).max() < R * 1.2  # ...y se vuelve a armar
    antes = _distancias(x, y)
    x, y, _p, _a = _correr(e, "reposo", 0.5, raton=CENTRO)  # puntero en el centro: las aparta
    assert _distancias(x, y).min() > antes.min()
    e.desvanecer()
    _correr(e, "reposo", 2)
    assert e.apagado


# ---------- personalidad en el orbe ----------

def test_el_temperamento_nunca_vuelve_inestable_el_resorte():
    for modo in TEMPERAMENTO:
        for fase in PARAMETROS:
            assert parametros(fase, modo)["freno"] <= FRENO_MAX


def test_axi_gira_mas_que_axiom_y_neutro_es_el_de_siempre():
    giros = {}
    for modo in ("axi", "axiom", "neutro"):
        e = Enjambre(60)
        e.set_temperamento(modo, 5)
        _correr(e, "reposo", 3)
        giros[modo] = e.giro
    assert giros["axi"] > giros["neutro"] > giros["axiom"]
    assert parametros("pensando", "neutro") == PARAMETROS["pensando"]


def test_toda_reaccion_en_todo_estado_sin_nan():
    for tipo, duracion in DURACION.items():
        for fase in PARAMETROS:
            e = Enjambre(60)
            e.set_temperamento("axi", 10)
            for k in range(int(duracion * 20) + 5):  # a 20 cuadros por segundo: el paso fijo cubre el resto
                x, y, prof, alfa = e.paso(0.05, k * 0.05, fase, CENTRO, R, reaccion=(tipo, k * 0.05, 1.67))
                assert np.isfinite(x).all() and np.isfinite(y).all() and np.isfinite(alfa).all(), (tipo, fase)
                assert ((0 <= alfa) & (alfa <= 1)).all()


def test_la_reaccion_se_nota_y_despues_vuelve_a_la_esfera():
    e = Enjambre(300)
    e.set_temperamento("axi", 7)
    x, y, _p, _a = _correr(e, "reposo", 3)
    antes = _distancias(x, y).mean()  # en 2D el promedio es ~0,79 R: la esfera vista de frente
    x, y, _p, _a = _correr(e, "reposo", 1.0, reaccion=("saludo", 0.4, 1.0))  # en su punto más alto, sostenido
    assert _distancias(x, y).mean() > antes * 1.15  # florece
    x, y, _p, _a = _correr(e, "reposo", 3)
    assert _distancias(x, y).max() < R * 1.2  # y se vuelve a armar


def test_la_envolvente_sube_rapido_y_se_apaga_sola():
    for tipo, duracion in DURACION.items():
        assert envolvente(tipo, 0.0) == 0.0
        assert 0.9 <= max(envolvente(tipo, s / 100) for s in range(int(duracion * 100))) <= 1.0
        assert envolvente(tipo, duracion) == 0.0 and envolvente(tipo, duracion + 5) == 0.0
    assert envolvente("respirar", 9.0) == 1.0  # respira entero y recién al final se apaga
    assert envolvente("desconocida", 0.5) == 0.0


def test_fuerza_segun_intensidad_y_modo():
    assert fuerza_reaccion(1.0, 6, "axi") == 1.0  # 6 = como se diseñó
    assert fuerza_reaccion(1.0, 6, "axiom") == 0.5  # trabajando, a la mitad
    assert fuerza_reaccion(1.0, 0, "axi") == 0.0
    assert fuerza_reaccion(1.0, 10, "axi") > 1.0


def test_el_saltito_solo_en_axi_en_reposo_y_con_humor():
    assert guino_permitido("axi", 7, "reposo", False)
    assert not guino_permitido("axiom", 10, "reposo", False)  # nunca mientras trabajas
    assert not guino_permitido("axi", 5, "reposo", False)
    assert not guino_permitido("axi", 9, "pensando", False)
    assert not guino_permitido("axi", 9, "reposo", True)
    assert not guino_permitido("neutro", 9, "reposo", False)  # reacciones apagadas
