"""Mejoras del TTS (frase a frase, números y siglas en palabras, corte entre frases, caché). Sin red ni altavoz."""
import threading
import time

import numpy as np

from axiom.voz import habla
from axiom.voz.habla import Voz, limitar, normalizar_voz, para_voz, partir_frases


def test_numeros_y_unidades_se_dicen_en_palabras():
    assert normalizar_voz("VRAM 15 876 MB") == "ve ram quince mil ochocientos setenta y seis megabytes"


def test_decimal_con_coma_se_dice_coma():
    assert normalizar_voz("pesa 1,7 GB") == "pesa uno coma siete gigabytes"


def test_porcentaje_y_grados():
    assert normalizar_voz("GPU al 45 % y 30 °C") == "ge pe u al cuarenta y cinco por ciento y treinta grados Celsius"


def test_frases_cortas_se_pegan_a_la_anterior():
    assert partir_frases("Abrí el video. Listo. Ya suena la música en el parlante.") == [
        "Abrí el video. Listo.", "Ya suena la música en el parlante."]


def test_lo_largo_se_corta_entre_frases_no_a_mitad():
    frases = ["A" * 400 + ".", "B" * 400 + "."]  # 401 + 401 caracteres: la segunda no cabe completa
    corte = limitar(frases)
    assert corte == [frases[0]]  # corta entre frases, no dentro de la segunda
    assert len(" ".join(corte)) <= habla.MAX_CARACTERES


def test_frase_enorme_se_corta_en_una_palabra():
    texto = " ".join(["palabra"] * 300)
    corte = para_voz(texto)
    assert len(corte) <= habla.MAX_CARACTERES and corte.endswith("palabra")


def test_markdown_y_urls_siguen_fuera():
    assert para_voz("**hola** mira https://ejemplo.cl") == "hola mira el enlace"


def test_la_frase_repetida_sale_de_la_cache(tmp_path, monkeypatch):
    llamadas = []

    def edge(self, texto):
        llamadas.append(texto)
        return np.zeros(2400, np.float32), habla.FRECUENCIA

    monkeypatch.setattr(Voz, "_edge", edge)
    v = Voz(cache=tmp_path)
    primera, _ = v._sintetizar("Listo.")
    segunda, _ = v._sintetizar("Listo.")
    assert llamadas == ["Listo."]  # la segunda vez no pidió nada a Edge
    assert len(segunda) == len(primera) == 2400


def test_otra_velocidad_no_usa_la_cache_de_la_anterior(tmp_path, monkeypatch):
    llamadas = []
    monkeypatch.setattr(Voz, "_edge", lambda self, texto: (llamadas.append(self._prosodia) or np.zeros(10, np.float32), 24000))
    Voz(cache=tmp_path, velocidad_pct=0)._sintetizar("Hola.")
    Voz(cache=tmp_path, velocidad_pct=20)._sintetizar("Hola.")
    assert len(llamadas) == 2 and llamadas[1]["rate"] == "+20%"


def test_el_modo_suma_su_ritmo_a_la_voz_base():
    v = Voz(velocidad_pct=10, tono_hz=-5)
    v.ajustar_modo(6, 3)
    assert v._prosodia == {"rate": "+16%", "pitch": "-2Hz", "volume": "+0%"}


def test_las_frases_suenan_en_orden_y_la_siguiente_se_sintetiza_antes(monkeypatch):
    sonaron = []
    monkeypatch.setattr(Voz, "_sintetizar", lambda self, texto: (texto, 24000))
    monkeypatch.setattr(Voz, "_reproducir", lambda self, pcm, f: sonaron.append(pcm) or True)
    monkeypatch.setattr(habla, "COLA_ECO", 0)
    Voz().decir("Primero dice esto con detalle. Después esto otro, más largo que la primera frase.")
    assert sonaron == ["Primero dice esto con detalle.", "Después esto otro, más largo que la primera frase."]


class _GPU:
    """MotorGPU de mentira: «listo» cuando la prueba quiere, y anota lo que le piden."""

    def __init__(self, listo=True, falla=False, falla_con=()):
        self.listo, self.pedidos, self.preparados, self.falla, self.soltado = threading.Event(), [], [], falla, False
        self.falla_con = falla_con  # motores que dan error con el proceso vivo
        if listo:
            self.listo.set()

    def sintetizar(self, pedido):
        if self.falla:
            raise RuntimeError("se cayó")
        if pedido["motor"] in self.falla_con:
            raise RuntimeError(f"{pedido['motor']} falló")
        self.pedidos.append(pedido)
        return np.ones(100, np.float32), 24000

    def preparar(self, pedido):
        self.preparados.append(pedido)

    def vivo(self):
        return not self.falla

    def soltar(self):
        self.soltado = True
        self.listo.clear()
        return True


def test_kokoro_habla_por_la_gpu_con_su_voz_velocidad_y_volumen(tmp_path):
    gpu = _GPU()
    v = Voz(cache=tmp_path, motor="kokoro", voz_kokoro="ef_dora", velocidad_pct=10, volumen_pct=-50, gpu=gpu)
    pcm, frecuencia = v._sintetizar("Hola.")
    assert gpu.pedidos == [{"motor": "kokoro", "texto": "Hola.", "voz": "ef_dora", "velocidad": 1.1}]
    assert frecuencia == 24000 and float(pcm[0]) == 0.5  # el volumen de los locales se aplica aquí
    v._sintetizar("Hola.")
    assert len(gpu.pedidos) == 1  # de la caché


def test_sin_la_gpu_lista_habla_kokoro_por_la_cpu_y_la_arranca(tmp_path, monkeypatch):
    gpu = _GPU(listo=False)
    monkeypatch.setattr(Voz, "_kokoro_en_cpu", lambda self, texto: np.full(50, 0.5, np.float32))
    v = Voz(cache=tmp_path, motor="kokoro", gpu=gpu)
    assert float(v._sintetizar("Hola.")[0][49]) == 0.5 and gpu.preparados == [{"preparar": "kokoro"}]
    v.sin_gpu = True  # modo gamer: no la vuelve a arrancar
    v._sintetizar("Chao.")
    assert len(gpu.preparados) == 1


def test_qwen_sin_gpu_no_guarda_en_cache_la_voz_del_respaldo(tmp_path, monkeypatch):
    referencia = tmp_path / "ref.wav"
    referencia.write_bytes(b"x")
    referencia.with_suffix(".txt").write_text("hola", encoding="utf-8")
    monkeypatch.setattr(Voz, "_kokoro_en_cpu", lambda self, texto: np.zeros(50, np.float32))
    gpu = _GPU(listo=False)
    v = Voz(cache=tmp_path / "cache", motor="qwen", referencia=referencia, gpu=gpu)
    v._sintetizar("Hola.")
    assert not list((tmp_path / "cache").glob("*.npy"))  # cuando Qwen esté listo, dirá la frase con su voz
    gpu.listo.set()
    v._sintetizar("Hola.")
    assert gpu.pedidos == [{"motor": "qwen", "texto": "Hola.", "referencia": str(referencia), "referencia_texto": "hola"}]


def test_lo_local_termina_con_silencio_para_no_cortar_la_ultima_palabra(tmp_path):
    seco = np.concatenate([np.full(24000, 0.5, np.float32), np.zeros(240, np.float32)])  # 10 ms de cola, como Qwen
    con_cola = Voz._con_cola(seco)
    assert len(con_cola) == 24000 + int(habla.COLA_SILENCIO_S * 24000) and not con_cola[24000:].any()
    largo = np.concatenate([np.full(100, 0.5, np.float32), np.zeros(20000, np.float32)])  # ya trae de sobra (Edge)
    assert len(Voz._con_cola(largo)) == len(largo)
    referencia = tmp_path / "r.wav"
    referencia.write_bytes(b"x")
    pcm, _ = Voz(cache=tmp_path, motor="qwen", referencia=referencia, gpu=_GPU())._sintetizar("Hola.")
    assert len(pcm) == 100 + int(habla.COLA_SILENCIO_S * 24000)  # también lo que llega del proceso de la GPU


def test_si_qwen_falla_habla_kokoro_en_la_gpu_y_recien_despues_edge(tmp_path, monkeypatch):
    referencia = tmp_path / "r.wav"
    referencia.write_bytes(b"x")
    monkeypatch.setattr(Voz, "_edge", lambda self, texto: (np.zeros(7, np.float32), 24000))
    gpu = _GPU(falla_con=("qwen",))
    v = Voz(cache=tmp_path / "c", motor="qwen", referencia=referencia, gpu=gpu)
    v._sintetizar("Hola.")
    assert [p["motor"] for p in gpu.pedidos] == ["kokoro"] and not gpu.soltado  # Qwen falló, el proceso sigue vivo
    assert not list((tmp_path / "c").glob("*.npy"))  # lo de Kokoro no queda guardado como voz de Qwen
    v.preparar()
    import time
    time.sleep(0.1)  # preparar de Qwen va en otro hilo (la referencia puede grabarse con Edge)
    assert gpu.preparados[-1]["preparar"] == ["qwen", "kokoro"]  # Kokoro carga al lado de Qwen


def test_regla_de_la_vram_la_voz_de_la_gpu_se_suelta_sola(monkeypatch):
    from axiom import vram

    monkeypatch.setattr(vram, "PLAZO_S", 0.1)
    g = habla.MotorGPU()
    soltados = []
    monkeypatch.setattr(habla.MotorGPU, "soltar", lambda self: soltados.append(1) or True)
    g._liberador = vram.Liberador(g.soltar, ocupado=g._io.locked)
    g._io.acquire()  # a mitad de una frase: no se suelta
    g._liberador.usar()
    time.sleep(0.2)
    assert soltados == []
    g._io.release()
    time.sleep(1.2)
    assert soltados == [1]
    assert Voz.desde_config({"motor": "qwen"}, None)._gpu.listo.is_set() is False  # al abrir AXIOM no carga nada


def test_si_todo_lo_local_falla_habla_edge(tmp_path, monkeypatch):
    def sin_cpu(self, texto):
        raise RuntimeError("sin kokoro-onnx")

    monkeypatch.setattr(Voz, "_kokoro_en_cpu", sin_cpu)
    monkeypatch.setattr(Voz, "_edge", lambda self, texto: (np.zeros(7, np.float32), 24000))
    gpu = _GPU(falla=True)
    pcm, _ = Voz(cache=tmp_path, motor="kokoro", gpu=gpu)._sintetizar("Hola.")
    assert len(pcm) == 7 and gpu.soltado  # el proceso caído se cierra para arrancarlo de nuevo


def test_si_Edge_falla_al_inicio_se_usa_la_voz_de_windows(monkeypatch):
    dichos = []

    def fallar(self, texto):
        raise RuntimeError("sin internet")

    monkeypatch.setattr(Voz, "_sintetizar", fallar)
    monkeypatch.setattr(Voz, "_sapi", lambda self, texto: dichos.append(texto))
    Voz().decir("Hola, ¿cómo estás?")
    assert dichos == ["Hola, ¿cómo estás?"]
