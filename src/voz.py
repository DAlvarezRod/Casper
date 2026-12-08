# Capa de voz de Casper (Fase 5): hablar (TTS) y escuchar (STT).
# Las tres librerías son opcionales: si alguna falta, la función
# correspondiente avisa honestamente en vez de romper el programa.
# - pyttsx3: texto a voz offline, con las voces del sistema (SAPI en Windows).
# - sounddevice: graba del micrófono (su rueda de Windows trae PortAudio).
# - SpeechRecognition: convierte audio en texto (Google, gratis, sin clave).
import array
import os
import tempfile
import wave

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

SEGUNDOS_ESCUCHA = 5
MUESTRAS_POR_SEGUNDO = 44100
UMBRAL_SILENCIO = 20  # amplitud int16 máxima por debajo de la cual el micro no captó nada

AJUSTES_MICRO = ("Configuración > Sistema > Sonido > Entrada (elige el micrófono y mira "
                 "que la barra se mueva al hablar)")
PRIVACIDAD_MICRO = ("Configuración > Privacidad y seguridad > Micrófono (activa «Permitir que "
                    "las aplicaciones de escritorio accedan al micrófono»)")


def _nombre_micro():
    try:
        return sd.query_devices(kind="input")["name"]
    except Exception:
        return "el micrófono por defecto"


def causa_micro(error):
    # Traduce el error de PortAudio a una causa concreta y a cómo resolverla.
    texto = str(error)
    t = texto.lower()
    if "no default input" in t or "invalid device" in t or "invalid number of channels" in t             or "device unavailable" in t or "querying device -1" in t:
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
        muestras = array.array("h", audio.tobytes())
    except Exception:
        return False
    return not muestras or max(abs(m) for m in muestras) < UMBRAL_SILENCIO


def hablar(texto):
    # El motor se crea en cada llamada: es un poco más lento, pero evita
    # problemas de hilos (el motor no es seguro entre hilos) y no deja
    # un motor global a medio inicializar si algo falla.
    if pyttsx3 is None:
        return False
    try:
        motor = pyttsx3.init()
        motor.setProperty("rate", 175)
        # Si hay una voz en español instalada, usarla.
        for voz in motor.getProperty("voices"):
            nombre = voz.name.lower()
            ident = voz.id.lower()
            if "spanish" in nombre or "español" in nombre or "es-" in ident:
                motor.setProperty("voice", voz.id)
                break
        motor.say(texto)
        motor.runAndWait()
        motor.stop()
        return True
    except Exception:
        return False


def escuchar(segundos=SEGUNDOS_ESCUCHA):
    # Devuelve (texto, error): solo uno de los dos tiene valor.
    # Separar el éxito del error en dos valores es más claro que
    # devolver un mensaje que podría confundirse con una transcripción.
    if sd is None:
        return None, "La grabación de voz no está disponible en este equipo (falta sounddevice)."
    if sr is None:
        return None, "El reconocimiento de voz no está disponible (falta SpeechRecognition)."
    def grabar():
        audio = sd.rec(int(segundos * MUESTRAS_POR_SEGUNDO),
                       samplerate=MUESTRAS_POR_SEGUNDO, channels=1, dtype="int16")
        sd.wait()
        return audio

    try:
        audio = grabar()
    except Exception:
        # PortAudio enumera los dispositivos al importarse: si la cara lleva
        # horas abierta y el micro cambió (auriculares, USB), la lista está
        # vieja. Se reinicia una vez y se reintenta antes de rendirse.
        try:
            sd._terminate()
            sd._initialize()
            audio = grabar()
        except Exception as e:
            return None, causa_micro(e)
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
            wf.writeframes(audio.tobytes())
        rec = sr.Recognizer()
        with sr.AudioFile(ruta) as fuente:
            datos = rec.record(fuente)
        texto = rec.recognize_google(datos, language="es-ES")
        return texto, None
    except sr.UnknownValueError:
        if _es_silencio(audio):
            # Silencio digital: no es que hablara bajo, es que no entró sonido.
            return None, (f"No te entendí: {_nombre_micro()} grabó silencio total. ¿Está "
                          f"silenciado o desconectado? Revisa {AJUSTES_MICRO}.")
        return None, "No te entendí, ¿puedes repetir?"
    except sr.RequestError:
        return None, "El servicio de voz no responde (¿hay internet?)."
    except Exception:
        return None, "Algo falló al procesar tu voz."
    finally:
        if ruta and os.path.exists(ruta):
            os.unlink(ruta)
