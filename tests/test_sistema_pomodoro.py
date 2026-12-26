"""Ventanas del sistema (GPU, procesos, discos, modelo local) y el pomodoro, sin hardware ni esperar minutos."""
import time

import pytest

from axiom.hud.pomodoro import reloj
from axiom.hud.sistema import nivel
from axiom.hud.sistema_datos import Disco, agrupar, estado_modelo, leer_nvidia
from axiom.pomodoro import Pomodoro


# ---------- GPU ----------

def test_lee_la_linea_de_nvidia_smi():
    g = leer_nvidia("NVIDIA GeForce RTX 5060 Ti, 29, 2, 402, 16311, 6.12\n")
    assert g.nombre == "NVIDIA GeForce RTX 5060 Ti" and g.temp == 29 and g.uso == 2 and g.watts == 6.12
    assert round(g.vram_usada, 2) == 0.39 and round(g.vram_total, 1) == 15.9


def test_lo_que_nvidia_no_informa_queda_vacio():
    g = leer_nvidia("NVIDIA X, [N/A], 5, 100, 1000, [Not Supported]")
    assert g.temp is None and g.watts is None and g.uso == 5
    assert leer_nvidia("") is None and leer_nvidia("raro") is None


@pytest.mark.parametrize("porcentaje, esperado", [(None, "bajo"), (40, "bajo"), (75, "medio"), (95, "alto")])
def test_color_de_la_barra(porcentaje, esperado):
    assert nivel(porcentaje) == esperado


# ---------- procesos y discos ----------

def test_procesos_se_suman_por_programa_y_la_cpu_es_del_total():
    muestras = [("chrome.exe", 40.0, 300.0), ("chrome.exe", 20.0, 200.0), ("chrome.exe", 4.0, 100.0),
                ("python.exe", 80.0, 900.0), ("Code.exe", 8.0, 1200.0)]
    por_cpu = agrupar(muestras, nucleos=8, cantidad=2)
    assert [p.nombre for p in por_cpu] == ["python", "chrome"]
    assert por_cpu[1].cuantos == 3 and por_cpu[1].cpu == 8.0 and por_cpu[1].ram_mb == 600.0  # 64 % de un núcleo / 8
    assert [p.nombre for p in agrupar(muestras, 8, 5, por="ram")][:2] == ["Code", "python"]


def test_disco_usado_y_porcentaje():
    d = Disco("C:", "", 476.0, 82.0)
    assert d.usado == 394.0 and round(d.porcentaje) == 83


# ---------- modelo local ----------

class _Cerebro:
    def __init__(self, propio=True, en_vuelo=0):
        self._proceso = object() if propio else None
        self._apagar_tras_s, self._ultimo_uso, self._en_vuelo = 60, time.monotonic() - 15, en_vuelo
        self.velocidad, self.tokens_ultima = 70.4, 212


def test_estado_del_modelo_listo_con_cuenta_regresiva():
    e = estado_modelo(_Cerebro(), {"modelo": "gemma-4-12b"}, salud=lambda url: "listo", gpu=lambda: None)
    assert (e.modelo, e.estado, e.velocidad, e.tokens) == ("gemma-4-12b", "listo", 70.4, 212)
    assert 44 <= e.apaga_en <= 45  # 60 s - 15 s sin uso


def test_mientras_responde_no_cuenta_y_si_lo_levanto_otro_es_externo():
    assert estado_modelo(_Cerebro(en_vuelo=1), {}, salud=lambda u: "listo", gpu=lambda: None).apaga_en is None
    assert estado_modelo(_Cerebro(propio=False), {}, salud=lambda u: "listo", gpu=lambda: None).estado == "externo"
    assert estado_modelo(None, {}, salud=lambda u: "listo", gpu=lambda: None).estado == "externo"
    assert estado_modelo(None, {}, salud=lambda u: "apagado", gpu=lambda: None).estado == "apagado"


# ---------- pomodoro (reloj falso: 25 minutos en un instante) ----------

class _Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _pomodoro(**kw):
    r = _Reloj()
    p = Pomodoro(reloj=r, **kw)
    p._arrancar_hilo = lambda: None  # sin hilo: la prueba avanza el tiempo a mano
    return p, r


def test_ciclos_de_foco_y_descanso_hasta_terminar():
    p, r = _pomodoro()
    p.iniciar(25, 5, 2)
    assert p.estado() == {"fase": "foco", "ciclo": 1, "ciclos": 2, "restante": 1500.0, "total": 1500, "pausado": False}
    r.t += 1499
    assert p.revisar() == []
    r.t += 1
    assert p.revisar() == ["fin_foco"] and p.estado()["fase"] == "descanso" and p.estado()["restante"] == 300
    r.t += 300
    assert p.revisar() == ["fin_descanso"] and p.estado()["ciclo"] == 2
    r.t += 1500
    assert p.revisar() == ["fin"] and p.estado()["fase"] == "quieto"  # el último foco no lleva descanso


def test_la_pausa_congela_el_tiempo():
    p, r = _pomodoro()
    p.iniciar(25, 5, 4)
    r.t += 600
    assert p.pausar() and p.estado()["pausado"]
    r.t += 3600  # una hora en pausa
    assert p.revisar() == [] and p.estado()["restante"] == 900
    assert p.reanudar() and not p.estado()["pausado"]
    r.t += 899
    assert p.revisar() == []
    assert not p.reanudar()  # no estaba en pausa


def test_herramientas_del_pomodoro():
    eventos = []
    bus = type("Bus", (), {"emitir": lambda self, tipo, **d: eventos.append((tipo, d))})()
    p, r = _pomodoro(bus=bus)
    assert p.estado_pomodoro() == "No hay un pomodoro corriendo."
    assert p.iniciar_pomodoro(30, 5, 2).startswith("Pomodoro iniciado: 2 tramos de 30 min")
    assert ("ventana", {"nombre": "pomodoro", "accion": "mostrar"}) in eventos
    r.t += 90
    assert p.estado_pomodoro() == "Foco: quedan 28:30. Ciclo 1 de 2."
    assert p.pausar_pomodoro() == "Pomodoro en pausa."
    assert p.estado_pomodoro().startswith("Foco (en pausa)")
    assert p.pausar_pomodoro(reanudar=True) == "Pomodoro reanudado."
    assert p.detener_pomodoro() == "Pomodoro detenido." and p.estado()["fase"] == "quieto"


def test_reloj_de_la_ventana():
    assert reloj(1500) == "25:00" and reloj(59.6) == "01:00" and reloj(0) == "00:00"
