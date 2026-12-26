"""Motor del orbe de partículas: cientos de puntos de luz que forman la esfera. Numpy puro, sin Qt
(se prueba con tests); el Orbe solo lo dibuja. Propuesta y prototipo aprobados:
https://claude.ai/artifact/YEGr4XDJEPfixJozSu4Vrv

Cada cuadro, tres pasos:
  1. dónde debería estar cada partícula: su lugar en la esfera (espiral de Fibonacci), girando
     y deformado por el estado (ondas al escuchar, latido al hablar, anillos al pensar...);
  2. un resorte con freno la lleva hacia ahí: cambiar de estado fluye en vez de saltar;
  3. el Orbe dibuja cada una como un punto de luz que se suma (más juntas = más brillo).
Medido en el i5-12400: 600 partículas = 1,56 ms por cuadro (dibujo incluido)."""
import math

import numpy as np

# Por estado: giro (rad/s), resorte, freno, cuánto toma el color del estado, brillo, cuánto "se caen".
PARAMETROS = {
    "reposo":         dict(giro=0.25, resorte=0.07, freno=0.84, tinte=0.0, brillo=0.85, caida=0.0),
    "escuchando":     dict(giro=0.35, resorte=0.12, freno=0.80, tinte=0.55, brillo=1.05, caida=0.0),
    "transcribiendo": dict(giro=0.90, resorte=0.10, freno=0.82, tinte=0.35, brillo=0.95, caida=0.0),
    "pensando":       dict(giro=0.55, resorte=0.09, freno=0.84, tinte=0.0, brillo=1.0, caida=0.0),
    "hablando":       dict(giro=0.40, resorte=0.14, freno=0.78, tinte=0.0, brillo=1.1, caida=0.0),
    "confirmando":    dict(giro=0.30, resorte=0.08, freno=0.84, tinte=0.85, brillo=0.7, caida=0.0),
    "error":          dict(giro=0.20, resorte=0.05, freno=0.86, tinte=0.9, brillo=1.1, caida=0.0),
    "pausa":          dict(giro=0.06, resorte=0.04, freno=0.88, tinte=0.9, brillo=0.45, caida=0.14),
}
INCLINACION = 0.42  # rad: leve inclinación para que el giro se lea en 3D
RADIO_RATON = 18.0  # px: el puntero aparta lo que esté más cerca que esto

# Temperamento = modo de personalidad. Multiplica el movimiento del estado.
# Ojo: «freno» es cuánta velocidad conserva cada paso; más alto = rebota más.
TEMPERAMENTO = {
    "axi": dict(giro=1.25, resorte=1.15, freno=0.02, respiro=1.6, titileo=1.3),  # suelto: gira y rebota más
    "axiom": dict(giro=0.80, resorte=0.95, freno=-0.02, respiro=0.6, titileo=0.5),  # sobrio: se asienta
    "neutro": dict(giro=1.0, resorte=1.0, freno=0.0, respiro=1.0, titileo=1.0),  # reacciones apagadas = el de siempre
}
FRENO_MAX = 0.94  # con 1 el resorte no se detendría nunca
# Reacciones: lo que acaba de pasar, encima del estado. Duración en segundos.
DURACION = {"saludo": 1.8, "respirar": 12.0, "axi": 1.0, "axiom": 1.0, "humor_sube": 0.8, "humor_baja": 0.8,
            "gusto": 1.0, "error": 1.4, "alegre": 1.2, "exito": 0.9, "empatico": 2.0, "guino": 0.5}
GUINO_CADA = (40.0, 90.0)  # s entre saltitos espontáneos (solo modo Axi, en reposo, con humor >= 6)


def parametros(fase: str, modo: str = "neutro") -> dict:
    """Los parámetros del estado con el temperamento del modo encima."""
    prm = dict(PARAMETROS.get(fase, PARAMETROS["reposo"]))
    tm = TEMPERAMENTO.get(modo, TEMPERAMENTO["neutro"])
    prm["giro"] *= tm["giro"]
    prm["resorte"] *= tm["resorte"]
    prm["freno"] = min(FRENO_MAX, prm["freno"] + tm["freno"])
    return prm


def envolvente(tipo: str, edad: float) -> float:
    """0 a 1: sube en 0,08 s y se apaga sola al terminar su duración (respirar se mantiene y se apaga al final)."""
    duracion = DURACION.get(tipo, 0.0)
    if not 0.0 <= edad < duracion:
        return 0.0
    caida = 1.5 if tipo == "respirar" else duracion * 0.7
    return min(1.0, edad / 0.08) * min(1.0, (duracion - edad) / caida)


def fuerza_reaccion(fuerza: float, intensidad: float, modo: str) -> float:
    """Intensidad 0-10 de Configuración (6 = como se diseñó, sutil). En modo AXIOM, la mitad: no distrae trabajando."""
    return max(0.0, fuerza) * max(0.0, intensidad) / 6 * (0.5 if modo == "axiom" else 1.0)


def guino_permitido(modo: str, humor: int, fase: str, reaccion_activa: bool) -> bool:
    """El saltito espontáneo: solo relajado (Axi), en reposo, con humor alto y sin otra reacción en curso."""
    return modo == "axi" and humor >= 6 and fase == "reposo" and not reaccion_activa


def esfera_fibonacci(n: int) -> np.ndarray:
    """n puntos repartidos parejo en la superficie de una esfera de radio 1 -> (n, 3)."""
    i = np.arange(n) + 0.5
    y = 1 - 2 * i / n
    r = np.sqrt(1 - y * y)
    angulo = math.pi * (3 - math.sqrt(5)) * np.arange(n)
    return np.stack([np.cos(angulo) * r, y, np.sin(angulo) * r], axis=1)


class Enjambre:
    def __init__(self, n: int = 600):
        self.n = n
        self.base = esfera_fibonacci(n)
        indices = np.arange(n)
        self.semilla = (indices * 0.754877) % 1
        angulo = self.semilla * 2 * math.pi + indices
        lejos = 2.6 + ((indices * 0.31) % 1) * 1.6
        self.fuera = np.stack([np.cos(angulo) * lejos, np.sin(angulo) * lejos], axis=1)  # a dónde vuelan al dispersarse
        self.orbitan = indices % 3 == 0  # al pensar, un tercio sale a orbitar
        self.anillo_orbita = (indices % 9) // 3
        self.en_anillo = indices % 6 == 0  # al transcribir, un sexto da vueltas afuera
        self.pos: np.ndarray | None = None
        self.vel = np.zeros((n, 2))
        self.prm = dict(PARAMETROS["reposo"])
        self.giro = 0.0
        self.dispersion, self.dispersion_obj = 1.0, 0.0  # nace disperso y se arma volando
        self.visibilidad, self.visibilidad_obj = 0.0, 1.0
        self.estallido = 0.0
        self.modo, self.humor = "neutro", 5

    def set_temperamento(self, modo: str, humor: int) -> None:
        self.modo = modo if modo in TEMPERAMENTO else "neutro"
        self.humor = max(0, min(10, int(humor)))

    # ---------- transiciones ----------

    def aparecer(self) -> None:
        self.dispersion, self.dispersion_obj = 1.0, 0.0
        self.visibilidad, self.visibilidad_obj = 0.0, 1.0

    def desvanecer(self) -> None:
        self.visibilidad_obj = 0.0
        self.dispersion_obj = 0.35  # se van alejando mientras se apagan

    def estallar(self) -> None:
        self.estallido = 1.0

    @property
    def apagado(self) -> bool:
        return self.visibilidad_obj == 0.0 and self.visibilidad < 0.03

    # ---------- un cuadro ----------

    def paso(self, dt: float, t: float, fase: str, centro: tuple[float, float], radio: float,
             nivel: float = 0.0, voz: float = 0.0, raton: tuple[float, float] | None = None,
             reaccion: tuple[str, float, float] | None = None):
        """Avanza dt segundos. reaccion = (tipo, edad en s, fuerza) o None.
        Devuelve (x, y, profundidad 0-1, alfa 0-1), un valor por partícula."""
        tm = TEMPERAMENTO[self.modo]
        suave = min(1.0, 3.6 * dt)  # ~0,06 por cuadro a 60 fps, igual a 30 fps
        for clave, valor in parametros(fase, self.modo).items():
            self.prm[clave] += (valor - self.prm[clave]) * suave
        tipo, edad, fuerza = reaccion or ("", 0.0, 0.0)
        e = fuerza * envolvente(tipo, edad) if tipo else 0.0
        giro_extra = 1.0
        if tipo == "axi":
            giro_extra += 3.0 * e  # cambio a Axi: un giro rápido
        elif tipo in ("respirar", "empatico", "humor_baja"):
            giro_extra -= 0.6 * e  # se calma
        self.giro += self.prm["giro"] * max(0.1, giro_extra) * dt
        self.dispersion += (self.dispersion_obj - self.dispersion) * min(1.0, 3.0 * dt)
        self.visibilidad += (self.visibilidad_obj - self.visibilidad) * min(1.0, 3.0 * dt)
        self.estallido *= math.exp(-3.0 * dt)

        x, y, z = self.base[:, 0], self.base[:, 1], self.base[:, 2]
        if fase == "transcribiendo":  # se tuerce por franjas
            a = y * 2.2 * math.sin(t * 2.4)
            x, z = x * np.cos(a) - z * np.sin(a), x * np.sin(a) + z * np.cos(a)
        cg, sg = math.cos(self.giro), math.sin(self.giro)
        ci, si = math.cos(INCLINACION), math.sin(INCLINACION)
        x1, z1 = x * cg + z * sg, -x * sg + z * cg
        y1, z1 = y * ci - z1 * si, y * si + z1 * ci

        r = np.ones(self.n)
        if fase == "reposo":  # respira con el temperamento; el humor suelta el micro-movimiento
            micro = 0.6 + 0.08 * self.humor if self.modo != "neutro" else 1.0
            r += 0.035 * tm["respiro"] * math.sin(t * 1.75) + 0.025 * micro * np.sin(self.semilla * 40 + t * 0.9)
        elif fase == "escuchando":  # ondas desde el centro hacia afuera, fuertes con tu voz
            frente = np.arccos(np.clip(z1, -1, 1))
            r += 0.05 + nivel * 0.2 * np.maximum(0, np.sin(frente * 6 - t * 9))
        elif fase == "hablando":  # la superficie ondula al ritmo de la voz
            r += 0.04 + voz * 0.13 * np.sin(y * 7 + t * 12)
        elif fase == "confirmando":  # se aplana en un anillo que pulsa (0,22 se veía como una raya: muy plano)
            y1 = y1 * 0.4
            r += 0.12 + 0.07 * math.sin(t * 5.7)
        elif fase == "pausa":
            r *= 0.95
        elif fase == "error":
            r += 0.02
        if e > 0:
            r = r + self._forma_reaccion(tipo, edad, e, y1)
        tx, ty, prof = x1 * r, y1 * r, (z1 + 1) / 2
        if tipo == "error" and e > 0:  # además del estallido de siempre, un temblor corto
            tx = tx + 0.04 * e * math.sin(edad * 38)

        if fase == "pensando":  # un tercio orbita en tres anillos inclinados, como electrones
            k = self.anillo_orbita[self.orbitan]
            a = self.semilla[self.orbitan] * 2 * math.pi + t * (1.4 + k * 0.35)
            inclinacion = 0.9 + k * 0.8
            ox, oy, oz = np.cos(a) * 1.42, np.sin(a) * 1.42 * np.cos(inclinacion), np.sin(a) * np.sin(inclinacion)
            rot = k * 1.05
            tx[self.orbitan] = ox * np.cos(rot) - oy * np.sin(rot)
            ty[self.orbitan] = ox * np.sin(rot) + oy * np.cos(rot)
            prof[self.orbitan] = (oz + 1) / 2
        elif fase == "transcribiendo":  # un anillo de partículas da vueltas rápido
            a = self.semilla[self.en_anillo] * 2 * math.pi + t * 3.2
            tx[self.en_anillo], ty[self.en_anillo] = np.cos(a) * 1.35, np.sin(a) * 0.36
            prof[self.en_anillo] = (np.sin(a) + 1) / 2

        ty = ty + self.prm["caida"] * (1 - np.abs(tx))
        destino = np.stack([tx, ty], axis=1)
        if self.estallido > 0.02:
            destino = destino + self.fuera * self.estallido * 0.55
        if self.dispersion > 0.001:
            destino = destino + (self.fuera - destino) * self.dispersion
        destino = destino * radio + np.asarray(centro)

        if self.pos is None:
            self.pos = np.asarray(centro) + self.fuera * radio
        # Resorte con freno; el paso fijo de 1/60 s hace que a 30 fps se mueva igual que a 60.
        for _ in range(max(1, min(3, round(dt * 60)))):
            self.vel = (self.vel + (destino - self.pos) * self.prm["resorte"]) * self.prm["freno"]
            if raton is not None:
                d = self.pos - np.asarray(raton)
                dist = np.sqrt((d * d).sum(axis=1)) + 1e-6
                cerca = dist < RADIO_RATON
                if cerca.any():
                    empuje = (1 - dist[cerca] / RADIO_RATON) * 1.6
                    self.vel[cerca] += d[cerca] / dist[cerca, None] * empuje[:, None]
            self.pos = self.pos + self.vel

        titila = 0.75 + 0.25 * tm["titileo"] * np.sin(self.semilla * 90 + t * 3) if fase == "reposo" else 1.0
        alfa = (0.18 + 0.82 * prof) * self.prm["brillo"] * titila * self.visibilidad * (1 - self.dispersion * 0.85)
        if tipo == "alegre" and e > 0:  # chispas: una de cada diez brilla (menos de 2 destellos por segundo)
            alfa = alfa + 0.6 * e * (self.semilla < 0.1) * (0.5 + 0.5 * np.sin(t * 12 + self.semilla * 50))
        elif tipo == "empatico" and e > 0:
            alfa = alfa * (1 + 0.3 * e)
        return self.pos[:, 0], self.pos[:, 1], prof, np.clip(alfa, 0, 1)

    @staticmethod
    def _forma_reaccion(tipo: str, edad: float, e: float, y: np.ndarray):
        """Cuánto crece o se encoge el radio por la reacción (se suma al del estado)."""
        if tipo == "saludo":  # florece: se abre y se vuelve a armar
            return 0.25 * e
        if tipo == "respirar":  # respiraciones de 4 s: inhala, exhala
            return 0.12 * e * (0.5 - 0.5 * math.cos(2 * math.pi * edad / 4.0))
        if tipo == "axi":  # rebote junto con el giro rápido
            return 0.10 * e * math.sin(edad * 14)
        if tipo == "axiom":  # se contrae y se asienta
            return -0.10 * e
        if tipo == "humor_sube":
            return 0.06 * e * abs(math.sin(edad * 12))
        if tipo == "humor_baja":
            return -0.03 * e
        if tipo == "gusto":  # latido doble, como un corazón
            return 0.14 * e * (math.exp(-((edad - 0.1) / 0.06) ** 2) + 0.7 * math.exp(-((edad - 0.35) / 0.06) ** 2))
        if tipo == "alegre":  # dos rebotes
            return 0.09 * e * abs(math.sin(edad * math.pi / 0.6))
        if tipo == "exito":  # una onda que sube de abajo hacia arriba (en pantalla, y positivo es abajo)
            frente = 1 - 2 * edad / DURACION["exito"]
            return 0.10 * e * np.exp(-((y - frente) / 0.25) ** 2)
        if tipo == "empatico":
            return 0.03 * e * math.sin(edad * 2)
        if tipo == "guino":  # saltito
            return 0.05 * e * math.sin(edad * math.pi / DURACION["guino"])
        return 0.0
