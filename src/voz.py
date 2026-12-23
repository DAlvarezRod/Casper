# Capa de voz de Casper (Fase 5; OBSIDIAN): hablar (TTS) y escuchar (STT).
# Las librerías son opcionales: si alguna falta, la función correspondiente
# avisa honestamente en vez de romper el programa.
# - edge-tts: voces neuronales de Microsoft (las de «Leer en voz alta» de
#   Edge), gratis y sin clave. El TEXTO que Casper dice viaja a Microsoft
#   para sintetizarse: por eso la cara enciende el indicador de nube al
#   hablar, y preferencias «voz_local» lo apaga. Sin red, la voz de Windows.
# - pyttsx3: texto a voz offline, con las voces del sistema (SAPI en Windows).
# - sounddevice: graba del micrófono (su rueda de Windows trae PortAudio).
# - SpeechRecognition: convierte audio en texto (Google, gratis, sin clave).
import array
import contextlib
import ctypes
import math
import os
import queue
import tempfile
import threading
import time
import wave

import preferencias

try:
    import edge_tts
except Exception:
    edge_tts = None

try:
    import pyttsx3
except Exception:
    pyttsx3 = None

try:
    import speech_recognition as sr
except Exception:
    sr = None

try:
    import sounddevice as sd
except Exception:
    sd = None

MUESTRAS_POR_SEGUNDO = 16000  # de sobra para voz, y menos datos que 44,1 kHz
UMBRAL_SILENCIO = 20  # amplitud int16 máxima por debajo de la cual el micro no captó nada

AJUSTES_MICRO = ("Configuración > Sistema > Sonido > Entrada (elige el micrófono y mira "
                 "que la barra se mueva al hablar)")
PRIVACIDAD_MICRO = ("Configuración > Privacidad y seguridad > Micrófono (activa «Permitir que "
                    "las aplicaciones de escritorio accedan al micrófono»)")

# --- Fin de frase por silencio (8 dic: la escucha de 5 s fijos cortaba a David) ---
BLOQUE = 0.1           # s por bloque de audio
SILENCIO_FIN = 1.8     # s callado tras haber hablado: terminó la frase
ESPERA_MAX = 8.0       # s esperando a que empiece a hablar
TOPE = 60.0            # s máximos de una sola intervención
UMBRAL_VOZ = 500       # RMS int16 mínimo para contar como voz
FACTOR_RUIDO = 2.5     # la voz debe superar así el ruido de fondo del arranque
RECONOCER_MAX = 10     # s máximos esperando a Google: sin tope, la cara se quedaba colgada (18 dic)


def nivel(datos):
    # RMS de un bloque int16 (bytes o algo con tobytes()).
    crudo = datos if isinstance(datos, (bytes, bytearray)) else datos.tobytes()
    muestras = array.array("h", crudo)
    if not muestras:
        return 0.0
    return math.sqrt(sum(m * m for m in muestras) / len(muestras))


def umbral_de_voz(niveles):
    # El ruido de fondo es el bloque más bajo de los primeros: con un
    # ventilador o el portátil zumbando, el umbral sube solo.
    return max(UMBRAL_VOZ, FACTOR_RUIDO * min(niveles[:5])) if niveles else UMBRAL_VOZ


def fin_de_escucha(niveles, bloque=BLOQUE):
    # Pura: ¿se deja de grabar tras estos niveles (uno por bloque)? Se sigue
    # mientras David hable; se cierra tras SILENCIO_FIN callado, si nunca
    # empezó (ESPERA_MAX) o al TOPE.
    n = len(niveles)
    if n * bloque >= TOPE - 1e-9:
        return True
    umbral = umbral_de_voz(niveles)
    con_voz = [i for i, v in enumerate(niveles) if v >= umbral]
    if not con_voz:
        return n * bloque >= ESPERA_MAX - 1e-9
    return (n - 1 - con_voz[-1]) * bloque >= SILENCIO_FIN - 1e-9


def hubo_voz(niveles):
    umbral = umbral_de_voz(niveles)
    return any(v >= umbral for v in niveles)


def _nombre_micro():
    try:
        return sd.query_devices(kind="input")["name"]
    except Exception:
        return "el micrófono por defecto"


def causa_micro(error):
    # Traduce el error de PortAudio a una causa concreta y a cómo resolverla.
    texto = str(error)
    t = texto.lower()
    if ("no default input" in t or "invalid device" in t or "invalid number of channels" in t
            or "device unavailable" in t or "querying device -1" in t):
        causa = "Windows no tiene un micrófono de entrada por defecto, o se desconectó"
        arreglo = AJUSTES_MICRO
    elif "access" in t or "denied" in t or "-9999" in t or "unanticipated host error" in t:
        causa = "Windows bloqueó el acceso o el micrófono lo tiene otra app en modo exclusivo"
        arreglo = PRIVACIDAD_MICRO + "; y cierra apps que lo usen (Discord, Teams, OBS)"
    else:
        causa = "el sistema de audio rechazó la grabación"
        arreglo = AJUSTES_MICRO
    return f"No pude acceder al micrófono: {causa} ({texto}). Cómo resolverlo: {arreglo}."


def _es_silencio(audio):
    try:
        muestras = array.array("h", audio)
    except Exception:
        return False
    return not muestras or max(abs(m) for m in muestras) < UMBRAL_SILENCIO


# --- Hablar ---

def _hablar_neural(texto, prefs, al_palabra):
    # Sintetiza con edge-tts (con la marca de tiempo de cada palabra) y lo
    # reproduce con MCI de Windows (lee MP3 sin dependencias). Mientras
    # suena, al_palabra(duración) avisa en el instante de cada palabra: así
    # los ojos laten con la voz real, no con un seno inventado.
    com = edge_tts.Communicate(texto, prefs["voz"], rate=prefs["voz_velocidad"],
                               pitch=prefs["voz_tono"], boundary="WordBoundary")
    audio, palabras = bytearray(), []
    for trozo in com.stream_sync():
        if trozo["type"] == "audio":
            audio += trozo["data"]
        elif trozo["type"] == "WordBoundary":
            palabras.append((trozo["offset"] / 1e7, trozo["duration"] / 1e7))
    if not audio:
        raise RuntimeError("la voz neuronal no devolvió audio")
    ruta = None
    mci = ctypes.windll.winmm.mciSendStringW
    alias = f"casper{os.getpid()}"
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(audio)
            ruta = f.name
        if mci(f'open "{ruta}" type mpegvideo alias {alias}', None, 0, None):
            raise RuntimeError("Windows no pudo abrir el audio (MCI)")
        mci(f"play {alias}", None, 0, None)
        estado, t0, i = ctypes.create_unicode_buffer(32), time.perf_counter(), 0
        while True:
            mci(f"status {alias} mode", estado, 32, None)
            ahora = time.perf_counter() - t0
            while i < len(palabras) and palabras[i][0] <= ahora:
                if al_palabra:
                    al_palabra(palabras[i][1])
                i += 1
            if estado.value != "playing" and ahora > 0.3:
                break
            time.sleep(0.02)
    finally:
        mci(f"close {alias}", None, 0, None)
        if ruta and os.path.exists(ruta):
            os.unlink(ruta)


def _hablar_sistema(texto, al_palabra):
    # El motor se crea en cada llamada: es un poco más lento, pero evita
    # problemas de hilos (el motor no es seguro entre hilos) y no deja
    # un motor global a medio inicializar si algo falla.
    motor = pyttsx3.init()
    motor.setProperty("rate", 165)  # algo más pausado: menos prisa, más presencia
    # Si hay una voz en español instalada, usarla.
    for voz in motor.getProperty("voices"):
        nombre = voz.name.lower()
        ident = voz.id.lower()
        if "spanish" in nombre or "español" in nombre or "es-" in ident:
            motor.setProperty("voice", voz.id)
            break
    if al_palabra and hasattr(motor, "connect"):
        motor.connect("started-word", lambda name, location, length: al_palabra(0.25))
    motor.say(texto)
    motor.runAndWait()
    motor.stop()


# Qué motor está hablando ahora mismo ("neural" = nube de Microsoft,
# "sistema" = local). La cara lo usa para el indicador de nube.
hablando = {"motor": None}


def hablar(texto, al_palabra=None):
    # Devuelve True si se dijo algo. Primero la voz neuronal (salvo que
    # David pidiera solo voz local); si falla (sin red, sin edge-tts), la
    # de Windows. Nunca rompe a Casper.
    prefs = preferencias.cargar()
    try:
        if edge_tts is not None and not prefs["voz_local"]:
            try:
                hablando["motor"] = "neural"
                _hablar_neural(texto, prefs, al_palabra)
                return True
            except Exception:
                pass  # sin red o sin MCI: a la voz local
        if pyttsx3 is None:
            return False
        try:
            hablando["motor"] = "sistema"
            _hablar_sistema(texto, al_palabra)
            return True
        except Exception:
            return False
    finally:
        hablando["motor"] = None


# --- Escuchar ---

# La cara lo activa al pulsar el indicador MIC: la grabación se corta ya.
detener = threading.Event()

# Fase 11: la verdad de si el micrófono está abierto ahora mismo. La cara
# enciende MIC con esto, no con su propio estado: así se ve también cuando
# graba «escuchar» escrito en el chat o la prueba de micrófono.
micro = {"abierto": False, "n": 0}

# Escuchas que terminan sin orden: tras un silbido, Casper vuelve a dormir sin decir nada.
SIN_VOZ = "No te oí hablar. Pulsa el micrófono y habla cuando veas las ondas."
NO_ENTENDI = "No te entendí, ¿puedes repetir?"
_micro_lock = threading.Lock()


@contextlib.contextmanager
def microfono():
    # Abre el micrófono por bloques de BLOQUE s; leer() da el siguiente
    # (bytes int16). Si el micro deja de mandar 3 s, leer() lanza queue.Empty.
    bloques_q = queue.Queue()

    def recibir(indata, frames, tiempo, estado):
        bloques_q.put(bytes(indata))

    with sd.RawInputStream(samplerate=MUESTRAS_POR_SEGUNDO, channels=1, dtype="int16",
                           blocksize=int(MUESTRAS_POR_SEGUNDO * BLOQUE), callback=recibir):
        # Contador, no sí/no: el silbido cierra su micro un instante DESPUÉS de que
        # abra la sesión de voz, y no puede apagar MIC (ni disparar el vigilante).
        with _micro_lock:
            micro["n"] += 1
            micro["abierto"] = True
        try:
            yield lambda: bloques_q.get(timeout=3)
        finally:
            with _micro_lock:
                micro["n"] -= 1
                micro["abierto"] = micro["n"] > 0


def _grabar(al_nivel):
    # Graba por bloques hasta que fin_de_escucha lo diga. Devuelve
    # (bytes, niveles). al_nivel(rms) alimenta las ondas de la cara.
    audio, niveles = bytearray(), []
    with microfono() as leer:
        while not fin_de_escucha(niveles) and not detener.is_set():
            datos = leer()
            audio += datos
            niveles.append(nivel(datos))
            if al_nivel:
                al_nivel(niveles[-1])
    return bytes(audio), niveles


def escuchar(al_nivel=None, al_transcribir=None):
    # Devuelve (texto, error): solo uno de los dos tiene valor.
    # al_transcribir() avisa de que el micro ya se cerró y empieza la
    # transcripción: la cara deja de mostrar LISTENING (Fase 11).
    # Separar el éxito del error en dos valores es más claro que
    # devolver un mensaje que podría confundirse con una transcripción.
    if sd is None:
        return None, "La grabación de voz no está disponible en este equipo (falta sounddevice)."
    if sr is None:
        return None, "El reconocimiento de voz no está disponible (falta SpeechRecognition)."
    detener.clear()
    try:
        audio, niveles = _grabar(al_nivel)
    except Exception:
        # PortAudio enumera los dispositivos al importarse: si la cara lleva
        # horas abierta y el micro cambió (auriculares, USB), la lista está
        # vieja. Se reinicia una vez y se reintenta antes de rendirse.
        try:
            sd._terminate()
            sd._initialize()
            audio, niveles = _grabar(al_nivel)
        except Exception as e:
            return None, causa_micro(e)
    if detener.is_set():
        return None, "Escucha detenida."
    if al_transcribir:
        al_transcribir()
    if _es_silencio(audio):
        # Silencio digital: no es que hablara bajo, es que no entró sonido.
        return None, (f"No te entendí: {_nombre_micro()} grabó silencio total. ¿Está "
                      f"silenciado o desconectado? Revisa {AJUSTES_MICRO}.")
    if not hubo_voz(niveles):
        return None, SIN_VOZ
    # SpeechRecognition lee archivos WAV, no arreglos de audio:
    # guardamos uno temporal y lo borramos al final (finally).
    ruta = None
    try:
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as f:
            ruta = f.name
        with wave.open(ruta, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(MUESTRAS_POR_SEGUNDO)
            wf.writeframes(audio)
        rec = sr.Recognizer()
        rec.operation_timeout = RECONOCER_MAX
        with sr.AudioFile(ruta) as fuente:
            datos = rec.record(fuente)
        texto = rec.recognize_google(datos, language="es-ES")
        return texto, None
    except sr.UnknownValueError:
        return None, NO_ENTENDI
    except sr.RequestError:
        return None, "El servicio de voz no responde (¿hay internet?)."
    except Exception:
        return None, "Algo falló al procesar tu voz."
    finally:
        if ruta and os.path.exists(ruta):
            os.unlink(ruta)
