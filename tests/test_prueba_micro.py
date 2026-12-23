# Pruebas de la Fase 11, etapa 1: la prueba de micrófono. Todo con audio
# sintético: el silbido generado con el patrón real de David (barrido
# ~1000→1640 Hz en 0,4 s, pausa corta, nota ~1320 Hz 0,45 s), ruido y voz simulada.
import json
import sqlite3

import numpy as np

import memoria
import prueba_micro as pm
import voz

SR = pm.SR
_rng = np.random.default_rng(7)


def ruido(segundos, rms=40):
    # Ruido blanco más zumbido de red de 50 Hz (fuera de la banda de análisis).
    t = np.arange(int(segundos * SR)) / SR
    return _rng.normal(0, rms, len(t)) + 30 * np.sin(2 * np.pi * 50 * t)


def _tono(frecuencias, amplitud):
    return amplitud * np.sin(2 * np.pi * np.cumsum(frecuencias) / SR)


def silbido(amplitud, orden="real"):
    barrido = np.linspace(1000, 1640, int(0.4 * SR))
    pausa = np.zeros(int(0.12 * SR))
    nota = 1320 + 8 * np.sin(2 * np.pi * 5 * np.arange(int(0.45 * SR)) / SR)  # vibrato leve
    partes = {"real": [barrido, pausa, nota], "al_reves": [nota, pausa, barrido],
              "solo_nota": [nota]}[orden]
    señal = np.concatenate([_tono(p, amplitud) if p is not pausa else p for p in partes])
    out = ruido(4)
    out[int(0.8 * SR):int(0.8 * SR) + len(señal)] += señal
    return out


def voz_simulada(rms=1500):
    # Vocal con f0 que se mueve (110-170 Hz), armónicos con formantes en 700,
    # 1200 y 2600 Hz y sílabas a 4 Hz: mucha energía, pero repartida.
    t = np.arange(int(2.5 * SR)) / SR
    f0 = 140 + 30 * np.sin(2 * np.pi * 1.3 * t)
    fase = 2 * np.pi * np.cumsum(f0) / SR
    x = np.zeros_like(t)
    for h in range(1, 28):
        fh = h * f0
        peso = (np.exp(-((fh - 700) / 250) ** 2) + 0.8 * np.exp(-((fh - 1200) / 300) ** 2)
                + 0.3 * np.exp(-((fh - 2600) / 400) ** 2) + 0.05)
        x += peso * np.sin(h * fase)
    x *= 0.6 + 0.4 * np.sin(2 * np.pi * 4 * t)
    out = ruido(4)
    out[int(0.8 * SR):int(0.8 * SR) + len(x)] += rms * x / np.sqrt((x ** 2).mean())
    return out


def _suelo():
    rms, _, _ = pm.cuadros(ruido(3))
    return float(np.median(rms))


def test_silbido_a_distancia_de_escritorio_se_distingue():
    r = pm.analizar("s", "Silbido", silbido(2000), _suelo())
    assert r["distingue"] and r["ascenso"] and r["sostenida"]
    assert abs(r["barrido_hz"][0] - 1000) <= 40 and abs(r["barrido_hz"][1] - 1640) <= 40
    assert abs(r["nota_hz"] - 1320) <= 30 and 0.3 <= r["nota_s"] <= 0.55
    assert 900 <= r["banda_hz"][0] < r["banda_hz"][1] <= 1800
    assert r["tonalidad"] > 0.8 and r["snr_db"] > 20


def test_silbido_lejano_con_poca_señal_aun_se_distingue():
    r = pm.analizar("s", "Silbido lejos", silbido(250), _suelo())  # ~12 dB sobre el ruido
    assert r["distingue"] and r["snr_db"] < 20


def test_silbido_por_debajo_del_ruido_no_se_inventa():
    r = pm.analizar("s", "Muy lejos", silbido(60), _suelo())
    assert not r["distingue"] and r["banda_hz"] is None


def test_la_voz_no_se_confunde_con_el_silbido():
    r = pm.analizar("v", "Voz", voz_simulada(), _suelo())
    assert r["snr_db"] > 20                # se oye de sobra...
    assert r["tonalidad"] < pm.TONAL_MIN   # ...pero no es un tono puro
    assert not r["distingue"]


def test_el_ruido_solo_no_dispara_el_patron():
    rms, hz, tonal = pm.cuadros(ruido(4))
    assert not pm.buscar_patron(rms, hz, tonal, float(np.median(rms)))["patron"]


def test_hace_falta_el_orden_ascenso_y_luego_nota():
    suelo = _suelo()
    solo = pm.analizar("s", "Solo nota", silbido(2000, "solo_nota"), suelo)
    assert solo["sostenida"] and not solo["ascenso"] and not solo["distingue"]
    reves = pm.analizar("s", "Al revés", silbido(2000, "al_reves"), suelo)
    assert reves["ascenso"] and reves["sostenida"] and not reves["distingue"]


def test_audio_demasiado_corto_no_rompe():
    r = pm.analizar("s", "Corto", np.zeros(100), 40.0)
    assert r["rms_medio"] == 0 and not r["distingue"]


def test_lectura_del_medidor_da_rms_y_pico():
    t = np.arange(1600) / SR
    bloque = (1000 * np.sin(2 * np.pi * 1320 * t)).astype(np.int16).tobytes()
    rms, hz = pm.lectura(bloque)
    assert 690 < rms < 720 and abs(hz - 1320) <= 10


# --- Captura guiada (micrófono falso) ---

def test_captura_guiada_guarda_solo_numeros_en_casper_db(monkeypatch):
    grabaciones = iter([ruido(3), silbido(2000), silbido(250), voz_simulada()])
    monkeypatch.setattr(pm, "capturar", lambda s: next(grabaciones).astype(np.int16))
    guias = []
    r = pm.captura_guiada(guias.append, esperar=lambda s: False)
    assert [i["distingue"] for i in r["intentos"]] == [True, True, False]
    assert not r["ruido"]["dispara_patron"]
    assert len(guias) == 1 + 2 * 3 and "otro lado del cuarto" in guias[3]
    assert pm.ultima() == r
    # Solo números: la fila entera es un JSON pequeño, sin muestras de audio.
    conn = sqlite3.connect(memoria.DB_PATH)
    (datos,) = conn.execute("SELECT datos FROM prueba_micro").fetchone()
    conn.close()
    assert len(datos) < 3000 and json.loads(datos)["intentos"][0]["intento"] == "silbido_escritorio"
    texto = pm.informe(r)
    assert "Silbido al otro lado del cuarto" in texto and "DISTINGUIBLE" in texto
    assert "no distinguible" in texto and texto.count("\n") == 4


def test_captura_guiada_detenida_no_guarda_nada(monkeypatch):
    monkeypatch.setattr(pm, "capturar", lambda s: ruido(s).astype(np.int16))
    assert pm.captura_guiada(lambda t: None, esperar=lambda s: True) == \
        "Prueba detenida: no se guardó nada."
    assert pm.ultima() is None


class _FakeSD:
    # Micrófono falso: entrega todos sus bloques de 100 ms al abrirse.
    def __init__(self, bloques):
        self.bloques = bloques

    def RawInputStream(self, callback, **kw):
        bloques = self.bloques

        class Stream:
            def __enter__(self):
                for b in bloques:
                    callback(b, len(b) // 2, None, None)
                return self

            def __exit__(self, *a):
                return False
        return Stream()


def _bloques(n):
    t = np.arange(1600) / SR
    return [(800 * np.sin(2 * np.pi * 1000 * t)).astype(np.int16).tobytes()] * n


def test_capturar_y_medir_encienden_mic_solo_mientras_graban(monkeypatch):
    monkeypatch.setattr(voz, "sd", _FakeSD(_bloques(40)))
    muestras = pm.capturar(2)
    assert len(muestras) == 2 * SR and voz.micro["abierto"] is False
    medidas = []
    assert pm.medir(lambda rms, hz: medidas.append((rms, hz, voz.micro["abierto"])),
                    maximo=1) is None
    assert len(medidas) == 10 and all(abierto for _, _, abierto in medidas)
    assert abs(medidas[0][1] - 1000) <= 10 and voz.micro["abierto"] is False


def test_medir_se_apaga_con_detener_y_explica_errores(monkeypatch):
    monkeypatch.setattr(voz, "sd", _FakeSD(_bloques(40)))
    medidas = []

    def medida(rms, hz):
        medidas.append(rms)
        voz.detener.set()  # David pulsó MEDIDOR (o MIC) otra vez
    assert pm.medir(medida) is None and len(medidas) == 1

    class SDRoto:
        def RawInputStream(self, **kw):
            raise OSError("Error querying device -1")
    monkeypatch.setattr(voz, "sd", SDRoto())
    assert "No pude acceder al micrófono" in pm.medir(lambda r, h: None)
    assert voz.micro["abierto"] is False
