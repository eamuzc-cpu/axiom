"""Corrección de Whisper con Gemma (opción C) y lectura de la salida de Gemma que escucha (opción B), sin GPU ni red."""
from types import SimpleNamespace

from axiom.voz.correccion import corregir
from axiom.voz.gemma_audio import motivo, texto_de_salida


def _cliente(texto):
    respuesta = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=texto))])
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: respuesta)))


def test_corrige_con_la_respuesta_del_modelo():
    assert corregir("abre el vram", "gemma-4-12b", _cliente("Abre el VRAM.")) == "Abre el VRAM."


def test_quita_comillas_que_el_modelo_agrega():
    assert corregir("abre comfy", "gemma-4-12b", _cliente('"Abre ComfyUI"')) == "Abre ComfyUI"


def test_si_responde_vacio_queda_lo_que_oyo_whisper():
    assert corregir("abre el vram", "gemma-4-12b", _cliente("")) == "abre el vram"


def test_si_inventa_un_texto_mucho_mas_largo_queda_el_original():
    assert corregir("hola", "gemma-4-12b", _cliente("hola " * 50)) == "hola"


def test_sin_texto_no_llama_al_modelo():
    assert corregir("  ", "gemma-4-12b", _cliente("nunca se usa")) == "  "


def test_la_causa_de_un_error_envuelto_es_su_ultima_linea():
    error = ValueError("Could not load model X. See the original errors:\nwhile loading...\nOSError: paginación (os error 1455)")
    assert motivo(error) == "OSError: paginación (os error 1455)"


def test_salida_de_gemma_sin_marcas_de_turno():
    assert texto_de_salida("Abre el VRAM<turn|>") == "Abre el VRAM"


def test_salida_de_gemma_como_lista_de_mensajes():
    assert texto_de_salida([{"role": "assistant", "content": "Hola"}]) == "Hola"


def test_salida_de_gemma_como_partes():
    assert texto_de_salida([{"role": "assistant", "content": [{"type": "text", "text": "Hola "}, {"type": "text", "text": "mundo"}]}]) == "Hola mundo"
