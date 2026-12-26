from datetime import datetime

from axiom.programador import Programador


def test_tareas_unica_y_diaria(tmp_path):
    ruta = tmp_path / "tareas.json"
    p = Programador(ruta, al_vencer=None)
    assert "a las 09:00" in p.programar_tarea("9:00", "tomar agua")
    p.programar_tarea("09:00", "revisar correo", todos_los_dias=True)
    assert "Error" not in p.tareas_programadas()

    nueve = datetime(2026, 10, 15, 9, 0)
    assert p.revisar(nueve) == ["tomar agua", "revisar correo"]
    assert p.revisar(nueve) == []  # no se repite el mismo día
    assert p.revisar(datetime(2026, 10, 16, 9, 0)) == ["revisar correo"]  # la única ya se borró

    assert "revisar correo" in Programador(ruta, None).tareas_programadas()  # persiste en disco
    assert "Borrada" in p.borrar_tarea(0)
    assert p.tareas_programadas() == "No hay tareas programadas."


def test_hora_invalida_lanza_para_que_el_modelo_corrija(tmp_path):
    p = Programador(tmp_path / "t.json", None)
    try:
        p.programar_tarea("9 de la mañana", "x")
    except ValueError:
        return
    raise AssertionError("debió rechazar la hora")
