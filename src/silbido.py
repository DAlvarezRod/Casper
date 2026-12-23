# Fase 11, etapa 2: Casper se despierta con el silbido de David.
#
# Calibrado con la prueba real del 23 dic 2026 (Microphone Array, mejoras de
# audio de Windows DESACTIVADAS; con ellas activas el silbido se borra, RMS 1):
#   ruido de fondo RMS 17
#   escritorio: RMS 431, banda 1166-1547 Hz, tonalidad 0,84, SNR 36 dB, nota 0,67 s
#   otro lado del cuarto: RMS 224, banda 1202-1502 Hz, tonalidad 0,90, SNR 32 dB, nota 0,9 s
#   voz normal: tonalidad 0,36
# El ascenso real NO cumplió el criterio sintético de la etapa 1 (≥300 Hz, casi
# monótono): aquí todo son rangos con margen, nunca una frecuencia exacta, porque
# David no silba idéntico cada vez.
#
# Forma buscada: un ascenso de ~200-500 Hz que termina en 1100-1700 Hz y una nota
# sostenida de 0,4-1,2 s en esa banda; el patrón entero dura 0,7-2,5 s, es tonal
# (≥0,7) y queda claramente por encima del ruido de fondo, que se mide en continuo.
#
# Privacidad: el audio vive solo en memoria (unos segundos) mientras se analiza;
# nada se graba ni se sube. Lo único que se guarda es cada disparo en la auditoría,
# con sus números (banda, tonalidad, SNR), para recalibrar con evidencia.
import math
import os
import threading
import time
from collections import deque

import numpy as np

import preferencias
import prueba_micro as pm
import voz

NOTA_HZ = (1100.0, 1700.0)
NOTA_S = (0.4, 1.2)
NOTA_RANGO_HZ = 150.0     # vibrato y deriva dentro de la nota sostenida
ASCENSO_HZ = (150.0, 650.0)  # ~200-500 Hz pedidos, con margen a ambos lados
ASCENSO_VENTANA_S = 1.3   # dónde se busca el ascenso antes de la nota (incluye la pausa)
PATRON_S = (0.7, 2.5)
BANDA_UTIL = (700.0, 1800.0)  # el arranque del ascenso cae por debajo de la nota
TONAL_CUADRO = 0.5        # un cuadro suelto puede bajar; el patrón entero pide TONAL_MIN
TONAL_MIN = 0.7           # silbido real 0,84-0,90; voz 0,36
MONOTONO_MIN = 0.6        # fracción de pasos que suben en el ascenso (el real es irregular)
RMS_MIN = 50              # suelo absoluto: con las mejoras de audio activas todo es ~1
ANTI_REPETICION = 3.0     # s sordo tras disparar
FONDO_S, FONDO_MIN_S = 10.0, 1.0
HISTORIA_S = 3.0
RECIENTE = 8              # cuadros (~0,25 s): la nota se juzga solo justo al terminar
SENSIBILIDAD, SENSIBILIDAD_RANGO = 5, (1, 10)

DT = pm.DT


def snr_min_db(sensibilidad):
    # 5 (defecto) → 16 dB: el silbido lejano real va ~22 dB sobre el fondo de 17.
    # 10 → 6 dB (muy sensible); 1 → 24 dB (solo silbidos cerca y fuertes).
    s = min(max(int(sensibilidad), SENSIBILIDAD_RANGO[0]), SENSIBILIDAD_RANGO[1])
    return 26.0 - 2.0 * s


# --- Análisis puro ---

def _mediana3(h):
    # Un cuadro que salta a un armónico no rompe la nota.
    if len(h) < 3:
        return h
    return np.median(np.stack([np.r_[h[:1], h[:-1]], h, np.r_[h[1:], h[-1:]]]), axis=0)


def buscar(rms, hz, tonal, fondo, sensibilidad=SENSIBILIDAD):
    # Devuelve los números del silbido si la historia contiene el patrón completo
    # (la nota ya terminó), o None.
    rms, hz, tonal = (np.asarray(v, dtype=np.float64) for v in (rms, hz, tonal))
    umbral = max(fondo * 10 ** (snr_min_db(sensibilidad) / 20), RMS_MIN)
    util = ((rms >= umbral) & (tonal >= TONAL_CUADRO)
            & (hz >= BANDA_UTIL[0]) & (hz <= BANDA_UTIL[1]))
    cerrado = util.copy()
    cerrado[1:-1] |= util[:-2] & util[2:]  # un cuadro flojo no parte la nota
    h = _mediana3(hz)
    nota_min, nota_max = math.ceil(NOTA_S[0] / DT), NOTA_S[1] / DT
    for a, b in pm._tramos(cerrado):
        if b >= len(util):
            continue  # la nota sigue sonando: aún no se puede medir
        if b < len(util) - RECIENTE:
            continue  # ya se evaluó al terminar; ahora su ascenso se va saliendo de la historia
        s = b - 1
        while s > a and np.ptp(h[s - 1:b]) <= NOTA_RANGO_HZ:
            s -= 1
        n = b - s
        nota_hz = float(np.median(h[s:b]))
        if not (nota_min <= n <= nota_max + 1 and NOTA_HZ[0] <= nota_hz <= NOTA_HZ[1]):
            continue
        # Ascenso: cuadros útiles antes de la nota (contiguos o tras una pausa),
        # más el primero de la nota. Si subió sin pausa, la nota se quedó con la
        # parte alta del ascenso: por eso termina en su cima o en la nota, la mayor.
        v0 = max(0, s - round(ASCENSO_VENTANA_S / DT))
        idx = [i for i in range(v0, s) if util[i]] + [s]
        sub = h[idx]
        i = int(np.argmin(sub))
        j = i + int(np.argmax(sub[i:]))
        if j - i < 2:
            continue
        fin = max(float(sub[j]), nota_hz)
        subida = fin - float(sub[i])
        pasos = np.diff(sub[i:j + 1])
        if not (ASCENSO_HZ[0] <= subida <= ASCENSO_HZ[1] and NOTA_HZ[0] <= fin <= NOTA_HZ[1]
                and (pasos >= 0).mean() >= MONOTONO_MIN):
            continue
        inicio = idx[i]
        duracion = (b - inicio) * DT
        if not PATRON_S[0] <= duracion <= PATRON_S[1]:
            continue
        patron = [k for k in range(inicio, b) if util[k]]
        tonalidad = float(tonal[patron].mean())
        if tonalidad < TONAL_MIN:
            continue
        return {"banda_hz": [round(float(hz[patron].min())), round(float(hz[patron].max()))],
                "ascenso_hz": [round(float(sub[i])), round(fin)],
                "nota_hz": round(nota_hz), "nota_s": round(n * DT, 2),
                "duracion_s": round(duracion, 2), "tonalidad": round(tonalidad, 2),
                "snr_db": round(20 * math.log10(float(rms[patron].mean()) / max(fondo, 1.0)), 1),
                "fondo": round(fondo)}
    return None


class Detector:
    # En continuo: alimentar(bloque) con cada bloque del micro. El fondo es el
    # percentil 20 del RMS de los últimos FONDO_S segundos (un silbido de 2 s no
    # lo mueve; un ventilador que arranca, sí). reloj: monotónico; las pruebas
    # pasan uno simulado.
    def __init__(self, sensibilidad=SENSIBILIDAD, reloj=time.monotonic):
        self.sensibilidad, self.reloj = sensibilidad, reloj
        self.niveles = deque(maxlen=round(FONDO_S / DT))
        self.historia = deque(maxlen=round(HISTORIA_S / DT))
        self.resto = np.zeros(0)
        self.sordo_hasta = -math.inf

    def reiniciar(self):
        # El micro se cerró y se reabre: el audio de antes ya no es contiguo.
        # El fondo se conserva (mismo cuarto) y la anti-repetición también.
        self.historia.clear()
        self.resto = np.zeros(0)

    def fondo(self):
        return max(float(np.percentile(self.niveles, 20)), 1.0) if self.niveles else 1.0

    def alimentar(self, bloque):
        x = np.concatenate([self.resto, pm.a_muestras(bloque).astype(np.float64)])
        rms, hz, tonal = pm.cuadros(x)
        self.resto = x[len(rms) * pm.SALTO:]
        self.niveles.extend(rms)
        if self.reloj() < self.sordo_hasta:
            return None  # anti-repetición: ni se acumula historia
        self.historia.extend(zip(rms, hz, tonal))
        if len(self.niveles) < FONDO_MIN_S / DT or not self.historia:
            return None
        rms_h, hz_h, tonal_h = zip(*self.historia)
        r = buscar(rms_h, hz_h, tonal_h, self.fondo(), self.sensibilidad)
        if r:
            self.sordo_hasta = self.reloj() + ANTI_REPETICION
            self.historia.clear()
        return r


def resumen(r):
    # Una línea para la auditoría y el panel.
    return (f"banda {r['banda_hz'][0]}-{r['banda_hz'][1]} Hz · ascenso {r['ascenso_hz'][0]}→"
            f"{r['ascenso_hz'][1]} Hz · nota {r['nota_hz']} Hz {r['nota_s']} s · tonalidad "
            f"{r['tonalidad']} · SNR {r['snr_db']} dB · fondo {r['fondo']}")


# --- Estado, interruptor y sensibilidad ---

estado = {"activo": False, "sensibilidad": SENSIBILIDAD}
parar = threading.Event()  # al cerrar Casper


def cargar():
    p = preferencias.cargar()
    estado.update(activo=p["silbido"], sensibilidad=p["silbido_sensibilidad"])


def encender(activo):
    # Interruptor de Configuración y comandos de David.
    estado["activo"] = bool(activo)
    preferencias.guardar(silbido=bool(activo))


def fijar_sensibilidad(n):
    n = min(max(int(n), SENSIBILIDAD_RANGO[0]), SENSIBILIDAD_RANGO[1])
    estado["sensibilidad"] = n
    preferencias.guardar(silbido_sensibilidad=n)
    return n


# --- ¿Otra app tiene el micrófono? (una llamada de Teams, Zoom, Discord…) ---

CLAVE_MICRO = (r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager"
               r"\ConsentStore\microphone")


def micro_en_uso_por_otra_app(reg=None):
    # Windows anota cada app que abre el micro; LastUsedTimeStop = 0 = lo tiene
    # abierto ahora. Casper mismo (python*.exe) no cuenta.
    # shortcut: excluye cualquier python*.exe, no solo el propio; si otro script de
    # Python graba a la vez, el silbido no se pausa.
    if reg is None:
        try:
            import winreg as reg
        except ImportError:
            return False

    def hijos(ruta):
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, ruta) as k:
                i = 0
                while True:
                    try:
                        yield reg.EnumKey(k, i)
                    except OSError:
                        return
                    i += 1
        except OSError:
            return

    def abierto(ruta):
        try:
            with reg.OpenKey(reg.HKEY_CURRENT_USER, ruta) as k:
                return (reg.QueryValueEx(k, "LastUsedTimeStop")[0] == 0
                        and reg.QueryValueEx(k, "LastUsedTimeStart")[0] > 0)
        except OSError:
            return False

    for app in hijos(CLAVE_MICRO):
        if app == "NonPackaged":
            for exe in hijos(CLAVE_MICRO + "\\NonPackaged"):
                propio = os.path.basename(exe.replace("#", "\\")).lower().startswith("python")
                if not propio and abierto(CLAVE_MICRO + "\\NonPackaged\\" + exe):
                    return True
        elif abierto(CLAVE_MICRO + "\\" + app):
            return True
    return False


# --- Bucle de escucha (hilo propio) ---

REVISAR_LLAMADA = 10  # bloques (1 s) entre consultas al registro


def escuchar(pausado, al_detectar, al_error=None, abrir=None, en_llamada=None,
             reloj=time.monotonic):
    # Abre el micro (voz.microfono: MIC se enciende) solo con el interruptor
    # encendido y sin pausa. pausado(): sesión de voz, Casper hablando, prueba de
    # micro… Al detectar, CIERRA el micro y luego llama a al_detectar(numeros):
    # la sesión de voz que sigue tiene el micrófono para ella sola.
    abrir = abrir or voz.microfono
    en_llamada = en_llamada or micro_en_uso_por_otra_app
    det = Detector(estado["sensibilidad"], reloj)
    while not parar.is_set():
        if not estado["activo"] or pausado() or en_llamada():
            parar.wait(1)
            continue
        det.sensibilidad = estado["sensibilidad"]
        det.reiniciar()
        r = None
        try:
            with abrir() as leer:
                n = 0
                while estado["activo"] and not parar.is_set() and not pausado():
                    n += 1
                    if n % REVISAR_LLAMADA == 0 and en_llamada():
                        break
                    r = det.alimentar(leer())
                    if r:
                        break
        except Exception as e:
            if al_error:
                al_error(voz.causa_micro(e))
            parar.wait(5)  # micro desconectado o sin permiso: reintenta sin martillear
            continue
        if r:
            al_detectar(r)
