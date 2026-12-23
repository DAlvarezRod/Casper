# Pruebas de la Fase 11, etapa 2: el detector de silbido. Todo sintético:
# silbidos que varían dentro de los rangos reales de David (prueba del 23 dic:
# fondo RMS 17, banda ~1166-1547 Hz, nota 0,67-0,9 s, escritorio RMS 431,
# otro lado del cuarto RMS 224), voz, ruido y el patrón al revés.
import contextlib
from types import SimpleNamespace

import numpy as np
import pytest

import cara
import juicio
import main
import preferencias
import silbido
import voz

SR = voz.MUESTRAS_POR_SEGUNDO
BLOQUE = int(SR * voz.BLOQUE)
ESCRITORIO, LEJOS = 610, 320   # amplitud: RMS ~431 y ~226 como en la prueba real
_rng = np.random.default_rng(11)


@pytest.fixture(autouse=True)
def _silbido_limpio(monkeypatch):
    monkeypatch.setattr(silbido, "estado", {"activo": True, "sensibilidad": silbido.SENSIBILIDAD})
    silbido.parar.clear()
    yield
    silbido.parar.clear()


def _tono(frecuencias, amplitud):
    return amplitud * np.sin(2 * np.pi * np.cumsum(frecuencias) / SR)


def silbido_sintetico(desde=1166, hasta=1547, ascenso=0.4, pausa=0.1, nota_hz=1400, nota=0.67,
                      amplitud=ESCRITORIO, al_reves=False):
    # Ascenso irregular (no una recta: el real no lo era), pausa y nota con vibrato.
    n_asc = int(ascenso * SR)
    barrido = np.linspace(desde, hasta, n_asc) + 25 * np.sin(np.linspace(0, 3 * np.pi, n_asc))
    t = np.arange(int(nota * SR)) / SR
    sostenida = nota_hz + 12 * np.sin(2 * np.pi * 5 * t)
    partes = [_tono(barrido, amplitud), np.zeros(int(pausa * SR)), _tono(sostenida, amplitud)]
    if al_reves:
        partes = [_tono(sostenida, amplitud), np.zeros(int(pausa * SR)),
                  _tono(barrido[::-1], amplitud)]
    return np.concatenate(partes)


def en_cuarto(señal=None, segundos=6.0, fondo=17, inicio=2.5):
    # Ruido del cuarto (RMS ~17) con la señal a partir de `inicio` s.
    x = _rng.normal(0, fondo, int(segundos * SR))
    if señal is not None:
        i = int(inicio * SR)
        x[i:i + len(señal)] += señal
    return x


def voz_simulada(rms=1500, segundos=2.5):
    # Vocal con f0 que se mueve y formantes: mucha energía, poca tonalidad.
    t = np.arange(int(segundos * SR)) / SR
    f0 = 140 + 30 * np.sin(2 * np.pi * 1.3 * t)
    fase = 2 * np.pi * np.cumsum(f0) / SR
    x = np.zeros_like(t)
    for h in range(1, 28):
        fh = h * f0
        peso = (np.exp(-((fh - 700) / 250) ** 2) + 0.8 * np.exp(-((fh - 1200) / 300) ** 2)
                + 0.3 * np.exp(-((fh - 2600) / 400) ** 2) + 0.05)
        x += peso * np.sin(h * fase)
    x *= 0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)
    return rms * x / np.sqrt((x ** 2).mean())


def _bloques(x):
    x = np.clip(x, -32768, 32767).astype(np.int16)
    return [x[i:i + BLOQUE].tobytes() for i in range(0, len(x), BLOQUE)]


def correr(x, sensibilidad=silbido.SENSIBILIDAD):
    # Alimenta el detector bloque a bloque con un reloj simulado (el del audio).
    t = [0.0]
    det = silbido.Detector(sensibilidad, reloj=lambda: t[0])
    disparos = []
    for b in _bloques(x):
        r = det.alimentar(b)
        t[0] += voz.BLOQUE
        if r:
            disparos.append(r)
    return disparos


# --- Dispara: silbidos que varían dentro de los rangos ---

VARIANTES = {
    "como_el_real_escritorio": dict(),
    "como_el_real_lejos": dict(desde=1202, hasta=1502, nota_hz=1350, nota=0.9, amplitud=LEJOS),
    "mas_grave_sin_pausa": dict(desde=950, hasta=1200, ascenso=0.3, pausa=0, nota_hz=1150,
                                nota=0.5),
    "mas_agudo_largo_lejos": dict(desde=1300, hasta=1620, nota_hz=1580, nota=1.1, amplitud=LEJOS),
    "ascenso_corto_de_200": dict(desde=1150, hasta=1350, ascenso=0.25, nota_hz=1330, nota=0.45),
    "ascenso_de_500": dict(desde=1000, hasta=1500, ascenso=0.5, pausa=0.15, nota_hz=1320),
    "nota_minima": dict(nota=0.42, amplitud=LEJOS),
}


@pytest.mark.parametrize("variante", VARIANTES)
def test_silbidos_dentro_de_los_rangos_disparan_una_vez(variante):
    disparos = correr(en_cuarto(silbido_sintetico(**VARIANTES[variante])))
    assert len(disparos) == 1, variante
    r = disparos[0]
    assert silbido.NOTA_HZ[0] <= r["nota_hz"] <= silbido.NOTA_HZ[1]
    assert silbido.NOTA_S[0] <= r["nota_s"] <= silbido.NOTA_S[1] + 0.1
    assert silbido.PATRON_S[0] <= r["duracion_s"] <= silbido.PATRON_S[1]
    assert r["tonalidad"] >= silbido.TONAL_MIN and r["snr_db"] > 16
    assert 10 <= r["fondo"] <= 25  # medido en continuo, no supuesto


# --- No dispara ---

NEGATIVOS = {
    "ruido_solo": None,
    "voz": voz_simulada(),
    "voz_lejana": voz_simulada(rms=300),
    "al_reves": silbido_sintetico(al_reves=True),
    "solo_la_nota": _tono(np.full(int(0.7 * SR), 1400.0), ESCRITORIO),
    "solo_el_ascenso": _tono(np.linspace(1166, 1547, int(0.5 * SR)), ESCRITORIO),
    "nota_demasiado_larga": silbido_sintetico(nota=2.0),
    "nota_demasiado_corta": silbido_sintetico(nota=0.2),
    "nota_fuera_de_banda": silbido_sintetico(desde=1700, hasta=2100, nota_hz=2050),
    "descenso_y_nota": silbido_sintetico(desde=1547, hasta=1166, nota_hz=1150),
    "subida_enorme": silbido_sintetico(desde=700, hasta=1600, ascenso=0.4, nota_hz=1580),
}


@pytest.mark.parametrize("caso", NEGATIVOS)
def test_voz_ruido_y_formas_ajenas_no_disparan(caso):
    assert correr(en_cuarto(NEGATIVOS[caso])) == []


def test_con_mejoras_de_audio_activas_el_silbido_no_llega():
    # Así salió la prueba con las mejoras de Windows: todo en RMS ~1.
    x = en_cuarto(silbido_sintetico(amplitud=1.5), fondo=0.8)
    assert correr(x) == []


def test_la_tonalidad_de_la_voz_real_queda_lejos():
    import prueba_micro as pm
    _, _, tonal = pm.cuadros(voz_simulada())
    assert tonal.mean() < silbido.TONAL_MIN


# --- Fondo adaptativo y sensibilidad ---

def test_fondo_se_mide_en_continuo():
    det = silbido.Detector()
    for b in _bloques(en_cuarto(segundos=3, fondo=17)):
        det.alimentar(b)
    assert 12 <= det.fondo() <= 22
    for b in _bloques(en_cuarto(segundos=10, fondo=150)):  # arranca un ventilador
        det.alimentar(b)
    assert det.fondo() > 100


def test_con_el_fondo_alto_el_silbido_lejano_ya_no_destaca():
    x = en_cuarto(silbido_sintetico(amplitud=LEJOS), fondo=120)
    assert correr(x) == []


def test_sensibilidad_ajusta_el_umbral():
    lejos = en_cuarto(silbido_sintetico(desde=1202, hasta=1502, nota_hz=1350, nota=0.9,
                                        amplitud=LEJOS))
    assert correr(lejos, sensibilidad=1) == []     # 24 dB: solo de cerca
    assert len(correr(lejos, sensibilidad=5)) == 1
    assert silbido.snr_min_db(5) == 16 and silbido.snr_min_db(99) == silbido.snr_min_db(10)


# --- Anti-repetición ---

def test_tras_disparar_3_segundos_sordo():
    uno = silbido_sintetico()
    seguidos = np.concatenate([uno, np.zeros(int(0.3 * SR)), uno])  # el segundo a ~1,5 s
    assert len(correr(en_cuarto(seguidos, segundos=8))) == 1
    separados = np.concatenate([uno, np.zeros(int(3.5 * SR)), uno])
    assert len(correr(en_cuarto(separados, segundos=11))) == 2


# --- Bucle de escucha: micro, pausa, interruptor, llamada ---

class MicroFalso:
    def __init__(self, bloques=()):
        self.bloques, self.abierto, self.aperturas = list(bloques), False, 0

    @contextlib.contextmanager
    def abrir(self):
        self.abierto, self.aperturas = True, self.aperturas + 1
        try:
            yield self.leer
        finally:
            self.abierto = False

    def leer(self):
        if not self.bloques:
            silbido.parar.set()
            return b"\0\0" * BLOQUE
        return self.bloques.pop(0)


def _reloj():
    t = [0.0]

    def reloj():
        t[0] += voz.BLOQUE / 2
        return t[0]
    return reloj


def test_al_detectar_cierra_el_micro_y_avisa():
    micro = MicroFalso(_bloques(en_cuarto(silbido_sintetico())))
    disparos = []

    def al_detectar(r):
        disparos.append((r, micro.abierto))
        silbido.parar.set()
    silbido.escuchar(lambda: False, al_detectar, abrir=micro.abrir, en_llamada=lambda: False,
                     reloj=_reloj())
    assert len(disparos) == 1
    assert disparos[0][1] is False  # la sesión de voz tiene el micro para ella sola


def _pausa_tras(n):
    llamadas = [0]

    def pausado():
        llamadas[0] += 1
        if llamadas[0] > n:
            silbido.parar.set()  # para que el bucle termine en la prueba
            return True
        return False
    return pausado


def test_pausado_no_abre_el_micro():
    micro = MicroFalso()
    silbido.escuchar(_pausa_tras(0), lambda r: None, abrir=micro.abrir, en_llamada=lambda: False)
    assert micro.aperturas == 0


def test_sesion_de_voz_cierra_el_micro_en_un_bloque():
    micro = MicroFalso(_bloques(en_cuarto(segundos=3)))
    silbido.escuchar(_pausa_tras(5), lambda r: None, abrir=micro.abrir, en_llamada=lambda: False)
    assert micro.aperturas == 1 and not micro.abierto
    assert len(micro.bloques) == len(_bloques(en_cuarto(segundos=3))) - 4


def test_interruptor_apagado_no_abre_el_micro(monkeypatch):
    silbido.estado["activo"] = False
    micro = MicroFalso()
    esperas = []

    def esperar(segundos):
        esperas.append(segundos)
        silbido.parar.set()  # una vuelta del bucle basta
    monkeypatch.setattr(silbido.parar, "wait", esperar)
    silbido.escuchar(lambda: False, lambda r: None, abrir=micro.abrir, en_llamada=lambda: False)
    assert micro.aperturas == 0 and esperas == [1]


def test_llamada_en_curso_pausa_la_escucha():
    micro = MicroFalso()

    def en_llamada():
        silbido.parar.set()
        return True
    silbido.escuchar(lambda: False, lambda r: None, abrir=micro.abrir, en_llamada=en_llamada)
    assert micro.aperturas == 0


def test_micro_roto_avisa_y_no_revienta():
    errores = []

    def abrir():
        silbido.parar.set()
        raise OSError("Invalid number of channels")
    silbido.escuchar(lambda: False, lambda r: None, al_error=errores.append, abrir=abrir,
                     en_llamada=lambda: False)
    assert len(errores) == 1


class RegFalso:
    # El registro de Windows en miniatura: {ruta: {"_hijos": [...], valor: dato}}.
    HKEY_CURRENT_USER = "HKCU"

    def __init__(self, arbol):
        self.arbol = arbol

    @contextlib.contextmanager
    def OpenKey(self, raiz, ruta):
        if ruta not in self.arbol:
            raise OSError(ruta)
        yield ruta

    def EnumKey(self, ruta, i):
        hijos = self.arbol[ruta].get("_hijos", [])
        if i >= len(hijos):
            raise OSError
        return hijos[i]

    def QueryValueEx(self, ruta, nombre):
        if nombre not in self.arbol[ruta]:
            raise OSError(nombre)
        return self.arbol[ruta][nombre], 11


def _registro(apps):
    base = silbido.CLAVE_MICRO
    arbol = {base: {"_hijos": ["NonPackaged"]}, base + "\\NonPackaged": {"_hijos": []}}
    for exe, parado in apps.items():
        arbol[base + "\\NonPackaged"]["_hijos"].append(exe)
        arbol[base + "\\NonPackaged\\" + exe] = {"LastUsedTimeStart": 5, "LastUsedTimeStop": parado}
    return RegFalso(arbol)


def test_llamada_detectada_en_el_registro_sin_contar_a_casper():
    zoom = "C:#Users#David#AppData#Roaming#Zoom#bin#Zoom.exe"
    python = "C:#Python312#python.exe"
    assert silbido.micro_en_uso_por_otra_app(_registro({zoom: 0}))
    assert not silbido.micro_en_uso_por_otra_app(_registro({zoom: 99}))   # ya colgó
    assert not silbido.micro_en_uso_por_otra_app(_registro({python: 0}))  # Casper mismo
    assert not silbido.micro_en_uso_por_otra_app(RegFalso({}))


# --- voz.microfono: el silbido cerrando tarde no apaga MIC ---

def test_mic_sigue_encendido_si_el_silbido_cierra_despues(monkeypatch):
    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    monkeypatch.setattr(voz, "sd", SimpleNamespace(RawInputStream=lambda **kw: Stream()))
    monkeypatch.setattr(voz, "micro", {"abierto": False, "n": 0})
    escucha_silbido = voz.microfono()
    escucha_silbido.__enter__()
    with voz.microfono():                   # la sesión de voz abre...
        escucha_silbido.__exit__(None, None, None)  # ...y el silbido cierra después
        assert voz.micro["abierto"]
    assert not voz.micro["abierto"]


# --- Interruptor y comandos (solo David) ---

def test_comandos_encienden_y_apagan_y_se_guardan():
    silbido.estado["activo"] = False
    r = main.process_message("escucha el silbido")
    assert silbido.estado["activo"] and preferencias.cargar()["silbido"]
    assert "nada se graba" in r
    main.process_message("deja de escuchar el silbido")
    assert not silbido.estado["activo"] and not preferencias.cargar()["silbido"]


def test_comandos_del_silbido_no_pasan_por_el_modelo():
    for frase in ("escucha el silbido", "deja de escuchar el silbido"):
        assert main._es_solo_despachador(frase)


def test_apagado_por_defecto_y_sensibilidad_acotada():
    silbido.cargar()
    assert silbido.estado == {"activo": False, "sensibilidad": 5}
    assert silbido.fijar_sensibilidad(42) == 10 and preferencias.cargar()["silbido_sensibilidad"] == 10


# --- La cara: al silbar, al frente y escuchando; sin orden, a dormir sin ruido ---

def _cara():
    c = object.__new__(cara.Cara)
    hechos = []
    c.ocupado, c.modo_voz, c._medidor, c._por_silbido, c._sesion_voz = False, False, False, False, 1
    c._anotar = lambda t: None
    c._evento = lambda e: hechos.append(("evento", e))
    c._listo = lambda evento="listo": hechos.append(("listo", evento))
    c._salir_modo_voz = lambda: hechos.append("salir_voz")
    c._chat = lambda quien, texto: hechos.append((quien, texto))
    c.invocar = lambda: hechos.append("invocar")
    c.voz = lambda por_silbido=False: hechos.append(("voz", por_silbido))
    return c, hechos


R = {"banda_hz": [1170, 1540], "ascenso_hz": [1180, 1540], "nota_hz": 1400, "nota_s": 0.67,
     "duracion_s": 1.2, "tonalidad": 0.86, "snr_db": 30.1, "fondo": 17}


def test_silbido_trae_la_cara_escuchando_y_queda_en_la_auditoria():
    c, hechos = _cara()
    c._silbido(R)
    assert hechos == ["invocar", ("voz", True)]
    fila = juicio.registros()[-1]
    assert fila[2:5] == ("silbido", "evento", "disparo")
    assert "1170-1540 Hz" in fila[5] and "tonalidad 0.86" in fila[5] and "SNR 30.1 dB" in fila[5]


def test_silbido_durante_otra_cosa_se_audita_pero_no_interrumpe():
    c, hechos = _cara()
    c.ocupado = True
    c._silbido(R)
    assert hechos == [] and juicio.registros()[-1][4] == "disparo"


@pytest.mark.parametrize("error", [voz.SIN_VOZ, voz.NO_ENTENDI])
def test_sin_orden_tras_el_silbido_vuelve_a_dormir_sin_ruido(error):
    c, hechos = _cara()
    c._por_silbido = True
    c._escuchado((None, error), 1)
    assert not any(h[0] == "casper" for h in hechos if isinstance(h, tuple))
    assert "salir_voz" in hechos and ("evento", "inactivo") in hechos
    assert juicio.registros()[-1][4] == "sin orden" and not c._por_silbido


def test_sin_silbido_el_error_se_dice_como_siempre():
    c, hechos = _cara()
    c._escuchado((None, voz.SIN_VOZ), 1)
    assert ("casper", voz.SIN_VOZ) in hechos


def test_pausa_mientras_casper_habla_o_hay_sesion(monkeypatch):
    c, _ = _cara()
    assert not c._silbido_pausado()
    monkeypatch.setitem(voz.hablando, "motor", "sistema")
    assert c._silbido_pausado()  # no se despierta con su propia voz
    monkeypatch.setitem(voz.hablando, "motor", None)
    c.modo_voz = True
    assert c._silbido_pausado()
