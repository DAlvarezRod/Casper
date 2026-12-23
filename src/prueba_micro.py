# Fase 11, etapa 1: medir el micrófono antes de construir el detector de silbido.
#
# El micrófono del portátil es débil: antes de calibrar el detector (etapa 2)
# hay que saber si el silbido de David se distingue del ruido del cuarto. El
# silbido real, grabado y analizado: barrido ascendente ~1000→1640 Hz en ~0,4 s,
# pausa corta y nota sostenida ~1320 Hz ~0,45 s.
#
# Privacidad: el audio vive solo en memoria mientras se analiza. A casper.db
# van NÚMEROS (RMS, Hz, sí/no); nada de audio a disco ni a la red.
#
# Arriba: análisis puro (numpy), testeable con audio sintético.
# Abajo: captura real (pasa por voz.microfono, que enciende MIC) y persistencia.
import json
import math
import sqlite3
from datetime import datetime

import numpy as np

import memoria
import voz

SR = voz.MUESTRAS_POR_SEGUNDO
VENTANA, SALTO = 1024, 512          # 64 ms (resolución ~16 Hz), paso de 32 ms
DT = SALTO / SR
BANDA_ANALISIS = (300.0, 4000.0)    # fuera queda el zumbido de la red y el siseo
BANDA_SILBIDO = (900.0, 1800.0)
TONAL_MIN = 0.5           # fracción de la energía en el pico: un silbido es casi un tono puro
SNR_MIN = 3.0             # un cuadro útil supera así el RMS del ruido de fondo
ASCENSO_MIN_HZ = 300.0    # David sube ~640 Hz; se pide la mitad, por margen
ASCENSO_MAX_S = 0.8
SOSTENIDA_MIN_S = 0.25    # la nota real dura ~0,45 s
SOSTENIDA_RANGO_HZ = 120.0
MEDIDOR_MAX = 120.0       # s: el medidor olvidado se apaga solo (el micro no queda abierto)


# --- Análisis puro ---

def a_muestras(datos):
    if isinstance(datos, (bytes, bytearray)):
        return np.frombuffer(bytes(datos), dtype=np.int16)
    return np.asarray(datos)


def cuadros(muestras):
    # Por cuadro de VENTANA: (rms, hz del pico en BANDA_ANALISIS, tonalidad).
    # Tonalidad = energía en el pico (±2 bins) / energía de la banda.
    x = np.asarray(muestras, dtype=np.float64)
    if len(x) < VENTANA:
        vacio = np.zeros(0)
        return vacio, vacio, vacio
    marcos = np.lib.stride_tricks.sliding_window_view(x, VENTANA)[::SALTO]
    rms = np.sqrt((marcos ** 2).mean(axis=1))
    espectro = np.abs(np.fft.rfft(marcos * np.hanning(VENTANA), axis=1)) ** 2
    f = np.fft.rfftfreq(VENTANA, 1 / SR)
    banda = (f >= BANDA_ANALISIS[0]) & (f <= BANDA_ANALISIS[1])
    e = espectro[:, banda]
    k = e.argmax(axis=1)
    acumulada = np.concatenate([np.zeros((len(e), 1)), e.cumsum(axis=1)], axis=1)
    filas = np.arange(len(e))
    pico = acumulada[filas, np.minimum(k + 3, e.shape[1])] - acumulada[filas, np.maximum(k - 2, 0)]
    return rms, f[banda][k], pico / np.maximum(e.sum(axis=1), 1e-12)


def _tramos(mascara):
    # [(inicio, fin exclusivo)] de cuadros seguidos que cumplen.
    tramos, i = [], None
    for j, m in enumerate(list(mascara) + [False]):
        if m and i is None:
            i = j
        elif not m and i is not None:
            tramos.append((i, j))
            i = None
    return tramos


def buscar_patron(rms, hz, tonal, ruido):
    # ¿Hay un ascenso y, después, una nota sostenida, en cuadros tonales dentro
    # de BANDA_SILBIDO que superan SNR_MIN veces el ruido de fondo?
    util = ((rms >= SNR_MIN * max(ruido, 1.0)) & (tonal >= TONAL_MIN)
            & (hz >= BANDA_SILBIDO[0]) & (hz <= BANDA_SILBIDO[1]))
    max_c = round(ASCENSO_MAX_S / DT)
    min_sost = math.ceil(SOSTENIDA_MIN_S / DT)
    ascensos, sostenidas = [], []  # cuadros: (inicio, fin, hz_inicio, hz_fin) / (inicio, fin, hz)
    for a, b in _tramos(util):
        h = hz[a:b]
        for j in range(len(h)):
            i0 = max(0, j - max_c)
            i = i0 + int(np.argmin(h[i0:j + 1]))
            if h[j] - h[i] >= ASCENSO_MIN_HZ and (np.diff(h[i:j + 1]) >= 0).mean() >= 0.7:
                while j + 1 < len(h) and h[j + 1] >= h[j]:  # hasta la cima: el barrido completo
                    j += 1
                ascensos.append((a + i, a + j, h[i], h[j]))
                break
        s = 0
        while s < len(h):
            e = s
            while e + 1 < len(h) and np.ptp(h[s:e + 2]) <= SOSTENIDA_RANGO_HZ:
                e += 1
            if e - s + 1 >= min_sost:
                sostenidas.append((a + s, a + e, float(np.median(h[s:e + 1]))))
                s = e + 1
            else:
                s += 1
    pares = [(asc, sos) for asc in ascensos for sos in sostenidas if sos[0] >= asc[1]]
    r = {"ascenso": bool(ascensos), "sostenida": bool(sostenidas), "patron": bool(pares),
         "barrido_hz": None, "nota_hz": None, "nota_s": None}
    asc, sos = pares[0] if pares else (ascensos[0] if ascensos else None,
                                       sostenidas[0] if sostenidas else None)
    if asc:
        r["barrido_hz"] = [round(float(asc[2])), round(float(asc[3]))]
    if sos:
        r["nota_hz"], r["nota_s"] = round(sos[2]), round((sos[1] - sos[0] + 1) * DT, 2)
    return r


def analizar(clave, nombre, muestras, ruido):
    # Un intento, en números. «distingue»: el patrón aparece por encima del ruido medido.
    rms, hz, tonal = cuadros(muestras)
    r = {"intento": clave, "nombre": nombre, "rms_medio": 0, "rms_pico": 0, "banda_hz": None,
         "pico_hz": None, "tonalidad": None, "snr_db": None}
    if len(rms):
        r["rms_medio"], r["rms_pico"] = round(float(rms.mean())), round(float(rms.max()))
        fuertes = rms >= SNR_MIN * max(ruido, 1.0)
        if fuertes.any():
            r["banda_hz"] = [round(float(np.percentile(hz[fuertes], 10))),
                             round(float(np.percentile(hz[fuertes], 90)))]
            r["pico_hz"] = round(float(np.median(hz[fuertes])))
            r["tonalidad"] = round(float(tonal[fuertes].mean()), 2)
            r["snr_db"] = round(20 * math.log10(float(rms[fuertes].mean()) / max(ruido, 1.0)), 1)
    r.update(buscar_patron(rms, hz, tonal, ruido))
    r["distingue"] = r["patron"]
    return r


def lectura(bloque):
    # Medidor en vivo: (RMS, Hz del pico dominante) de un bloque del micro.
    x = a_muestras(bloque).astype(np.float64)
    if len(x) < 2:
        return 0.0, 0
    f = np.fft.rfftfreq(len(x), 1 / SR)
    e = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2
    banda = (f >= 80) & (f <= BANDA_ANALISIS[1])
    return float(np.sqrt((x ** 2).mean())), round(float(f[banda][e[banda].argmax()]))


def _si(v):
    return "sí" if v else "no"


def informe(r):
    # Texto para copiar y pegar en el chat con Vannevar.
    f = r["ruido"]
    lineas = [f"Prueba de micrófono de Casper — {r['fecha']} — {r['micro']}",
              f"Ruido de fondo: RMS medio {f['rms_medio']} · pico {f['pico_hz']} Hz"
              f" · ¿el ruido solo imita el patrón? {_si(f['dispara_patron'])}"]
    for n, i in enumerate(r["intentos"], 1):
        if i["banda_hz"]:
            banda = (f"banda {i['banda_hz'][0]}–{i['banda_hz'][1]} Hz (mediana {i['pico_hz']})"
                     f" · tonalidad {i['tonalidad']} · SNR {i['snr_db']} dB")
        else:
            banda = "no superó el ruido de fondo"
        barrido = f" ({i['barrido_hz'][0]}→{i['barrido_hz'][1]} Hz)" if i["barrido_hz"] else ""
        nota = f" ({i['nota_hz']} Hz, {i['nota_s']} s)" if i["nota_hz"] else ""
        lineas.append(f"{n}. {i['nombre']}: RMS medio {i['rms_medio']} / pico {i['rms_pico']}"
                      f" · {banda} · ascenso {_si(i['ascenso'])}{barrido}"
                      f" · nota sostenida {_si(i['sostenida'])}{nota}"
                      f" → patrón {'DISTINGUIBLE' if i['distingue'] else 'no distinguible'}")
    return "\n".join(lineas)


# --- Captura (micrófono real) ---

RUIDO_S, INTENTO_S = 3, 4
INTENTOS = (  # (clave, nombre, instrucción, segundos para prepararse)
    ("silbido_escritorio", "Silbido a distancia de escritorio",
     "Silba tu llamada desde donde estás sentado.", 3),
    ("silbido_cuarto", "Silbido al otro lado del cuarto",
     "Ve al otro lado del cuarto y silba desde allí.", 10),
    ("voz_escritorio", "Voz normal a distancia de escritorio",
     "Di una frase normal, sin silbar, desde tu sitio.", 3),
)


def capturar(segundos):
    # Muestras int16 de `segundos` de micrófono, solo en memoria.
    bloques = []
    with voz.microfono() as leer:
        while len(bloques) < round(segundos / voz.BLOQUE):
            if voz.detener.is_set():
                raise InterruptedError
            bloques.append(leer())
    return a_muestras(b"".join(bloques))


def medir(al_medida, maximo=MEDIDOR_MAX):
    # Medidor en vivo hasta que David lo apague (voz.detener) o pase `maximo`.
    # Devuelve None, o el error del micro explicado.
    voz.detener.clear()
    try:
        with voz.microfono() as leer:
            for _ in range(round(maximo / voz.BLOQUE)):
                if voz.detener.is_set():
                    break
                al_medida(*lectura(leer()))
    except Exception as e:
        return voz.causa_micro(e)
    return None


def captura_guiada(guia, esperar=None):
    # Ruido de fondo y los 3 intentos. guia(texto) dice a David qué hacer.
    # esperar(s) devuelve True si David paró la prueba (por defecto, voz.detener).
    # Devuelve el resultado (ya guardado en casper.db) o un texto de error.
    esperar = esperar or voz.detener.wait
    voz.detener.clear()
    try:
        guia(f"Silencio, por favor: mido el ruido de fondo ({RUIDO_S} s)…")
        rms_f, hz_f, ton_f = cuadros(capturar(RUIDO_S))
        ruido = float(np.median(rms_f)) if len(rms_f) else 0.0
        intentos = []
        for n, (clave, nombre, instruccion, espera) in enumerate(INTENTOS, 1):
            guia(f"Intento {n}/3 — {nombre}. {instruccion} Grabo en {espera} s, "
                 f"durante {INTENTO_S} s.")
            if esperar(espera):
                raise InterruptedError
            guia(f"Intento {n}/3 — grabando ({INTENTO_S} s)…")
            intentos.append(analizar(clave, nombre, capturar(INTENTO_S), ruido))
    except InterruptedError:
        return "Prueba detenida: no se guardó nada."
    except Exception as e:
        return voz.causa_micro(e)
    resultado = {"fecha": f"{datetime.now():%Y-%m-%d %H:%M}", "micro": voz._nombre_micro(),
                 "ruido": {"rms_medio": round(ruido),
                           "pico_hz": round(float(np.median(hz_f))) if len(hz_f) else None,
                           "dispara_patron": buscar_patron(rms_f, hz_f, ton_f, ruido)["patron"]},
                 "intentos": intentos}
    guardar(resultado)
    return resultado


# --- casper.db ---

def _db():
    conn = sqlite3.connect(memoria.DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS prueba_micro (fecha TEXT NOT NULL, datos TEXT NOT NULL)")
    return conn


def guardar(resultado):
    conn = _db()
    try:
        conn.execute("INSERT INTO prueba_micro VALUES (?, ?)",
                     (resultado["fecha"], json.dumps(resultado, ensure_ascii=False)))
        conn.commit()
    finally:
        conn.close()


def ultima():
    conn = _db()
    try:
        fila = conn.execute("SELECT datos FROM prueba_micro ORDER BY rowid DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    return json.loads(fila[0]) if fila else None
