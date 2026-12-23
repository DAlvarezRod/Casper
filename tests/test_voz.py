"""Pruebas para la capa de voz (src/voz.py).

Nada aquí toca un micrófono ni un parlante de verdad: las librerías
se reemplazan por falsas. Si una prueba necesitara hardware real,
no se podría correr en cualquier computador.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

import voz


def test_hablar_sin_libreria(monkeypatch):
    monkeypatch.setattr(voz, "pyttsx3", None)
    assert voz.hablar("hola") is False


def test_hablar_con_motor_falso(monkeypatch):
    class FakeVoice:
        name = "Microsoft Helena - Spanish"
        id = "HKEY...TTS_MS_ES-ES_HELENA_11.0"

    class FakeEngine:
        def __init__(self):
            self.said = []
            self.props = {}

        def setProperty(self, k, v):
            self.props[k] = v

        def getProperty(self, k):
            return [FakeVoice()] if k == "voices" else None

        def say(self, t):
            self.said.append(t)

        def runAndWait(self):
            pass

        def stop(self):
            pass

    engines = []

    class FakePyttsx3:
        def init(self):
            e = FakeEngine()
            engines.append(e)
            return e

    monkeypatch.setattr(voz, "pyttsx3", FakePyttsx3())
    assert voz.hablar("hola mundo") is True
    assert engines[0].said == ["hola mundo"]
    # Eligió la voz en español por su nombre.
    assert engines[0].props.get("voice") == "HKEY...TTS_MS_ES-ES_HELENA_11.0"


def test_hablar_motor_roto(monkeypatch):
    class FakePyttsx3:
        def init(self):
            raise RuntimeError("sin voces")

    monkeypatch.setattr(voz, "pyttsx3", FakePyttsx3())
    assert voz.hablar("hola") is False


def test_escuchar_sin_sounddevice(monkeypatch):
    monkeypatch.setattr(voz, "sd", None)
    texto, error = voz.escuchar()
    assert texto is None and "sounddevice" in error


def test_escuchar_sin_sr(monkeypatch):
    monkeypatch.setattr(voz, "sd", object())
    monkeypatch.setattr(voz, "sr", None)
    texto, error = voz.escuchar()
    assert texto is None and "SpeechRecognition" in error


# OBSIDIAN: escuchar() ya no graba 5 s fijos con sd.rec, sino por bloques
# (sd.RawInputStream) hasta que David deja de hablar. Los micrófonos falsos
# imitan ese flujo: entregan bloques de 100 ms (1600 muestras int16).
import array as _array


def _bloque(amplitud):
    return _array.array("h", [amplitud, -amplitud] * 800).tobytes()


VOZ = [_bloque(0)] * 3 + [_bloque(3000)] * 10 + [_bloque(0)] * 25   # habla y calla 2,5 s
SILENCIO = [_bloque(0)] * 90                                         # nunca habla


class FakeStream:
    def __init__(self, bloques, callback, **kw):
        self.bloques, self.callback, self.kw = bloques, callback, kw

    def __enter__(self):
        for b in self.bloques:
            self.callback(b, len(b) // 2, None, None)
        return self

    def __exit__(self, *a):
        return False


class FakeSD:
    def __init__(self, bloques=VOZ):
        self.bloques = bloques

    def RawInputStream(self, callback, **kw):
        return FakeStream(self.bloques, callback, **kw)


class FakeUnknown(Exception):
    pass


class FakeRequest(Exception):
    pass


class FakeRecognizer:
    def __init__(self, resultado=None, error=None):
        self.resultado = resultado
        self.error = error

    def record(self, src):
        return "datos"

    def recognize_google(self, datos, language="es-ES"):
        assert language == "es-ES"
        if self.error is not None:
            raise self.error
        return self.resultado


class FakeAudioFile:
    def __init__(self, ruta):
        pass

    def __enter__(self):
        return "fuente"

    def __exit__(self, *a):
        return False


class FakeSR:
    UnknownValueError = FakeUnknown
    RequestError = FakeRequest

    def __init__(self, resultado=None, error=None):
        self._resultado = resultado
        self._error = error

    def Recognizer(self):
        return FakeRecognizer(self._resultado, self._error)

    def AudioFile(self, ruta):
        return FakeAudioFile(ruta)


def test_escuchar_ok(monkeypatch):
    monkeypatch.setattr(voz, "sd", FakeSD())
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="que hora es"))
    texto, error = voz.escuchar()
    assert texto == "que hora es" and error is None


def test_escuchar_no_entiende(monkeypatch):
    monkeypatch.setattr(voz, "sd", FakeSD())
    monkeypatch.setattr(voz, "sr", FakeSR(error=FakeUnknown()))
    texto, error = voz.escuchar()
    assert texto is None and "No te entendí" in error


def test_escuchar_sin_respuesta_servicio(monkeypatch):
    monkeypatch.setattr(voz, "sd", FakeSD())
    monkeypatch.setattr(voz, "sr", FakeSR(error=FakeRequest()))
    texto, error = voz.escuchar()
    assert texto is None and "no responde" in error


def test_escuchar_sin_microfono(monkeypatch):
    class SDNoMic:
        def RawInputStream(self, *a, **k):
            raise OSError("sin micrófono")

        def wait(self):
            pass

    monkeypatch.setattr(voz, "sd", SDNoMic())
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="hola"))
    texto, error = voz.escuchar()
    assert texto is None and "micrófono" in error


# --- Micrófono (8 dic): el error dice la causa y cómo resolverla ---

class _SDQueFalla:
    def __init__(self, error, fallos=99):
        self.error, self.fallos, self.reinicios = error, fallos, 0

    def RawInputStream(self, callback, **kw):
        if self.fallos > 0:
            self.fallos -= 1
            raise self.error
        return FakeStream(VOZ, callback, **kw)

    def wait(self):
        pass

    def _terminate(self):
        self.reinicios += 1

    def _initialize(self):
        pass


def test_microfono_sin_dispositivo_dice_causa_y_arreglo(monkeypatch):
    sd = _SDQueFalla(OSError("Error querying device -1"))
    monkeypatch.setattr(voz, "sd", sd)
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="hola"))
    texto, error = voz.escuchar()
    assert texto is None
    assert "no tiene un micrófono de entrada por defecto" in error
    assert "Error querying device -1" in error and "Configuración > Sistema > Sonido" in error
    assert sd.reinicios == 1  # se reintentó una vez con la lista de dispositivos fresca


def test_microfono_bloqueado_por_privacidad_lo_dice(monkeypatch):
    monkeypatch.setattr(voz, "sd", _SDQueFalla(OSError("Unanticipated host error [PaErrorCode -9999]")))
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="hola"))
    _, error = voz.escuchar()
    assert "Privacidad y seguridad > Micrófono" in error


def test_microfono_que_vuelve_tras_reiniciar_portaudio(monkeypatch):
    # El micro cambió mientras la cara estaba abierta: al refrescar, graba.
    monkeypatch.setattr(voz, "sd", _SDQueFalla(OSError("Invalid device"), fallos=1))
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="que hora es"))
    assert voz.escuchar() == ("que hora es", None)


def test_silencio_total_se_explica(monkeypatch):
    # Solo ceros: silencio digital, no «hablaste bajo».
    monkeypatch.setattr(voz, "sd", FakeSD(SILENCIO))
    monkeypatch.setattr(voz, "sr", FakeSR(error=FakeUnknown()))
    _, error = voz.escuchar()
    assert "grabó silencio total" in error and "Configuración > Sistema > Sonido" in error


# --- OBSIDIAN: fin de frase por silencio (lógica pura, muestras simuladas) ---

def test_no_corta_a_mitad_de_frase_con_pausas_cortas():
    # Habla, pausa de 1 s (respirar), sigue hablando: no se corta.
    niveles = [50] * 3 + [3000] * 10 + [50] * 10 + [3000] * 5
    for n in range(1, len(niveles) + 1):
        assert not voz.fin_de_escucha(niveles[:n]), n


def test_cierra_tras_el_silencio_generoso():
    niveles = [50] * 3 + [3000] * 10
    assert not voz.fin_de_escucha(niveles + [50] * 17)  # 1,7 s: aún espera
    assert voz.fin_de_escucha(niveles + [50] * 18)      # 1,8 s: terminó
    assert 1.5 <= voz.SILENCIO_FIN <= 2.0


def test_si_nunca_habla_se_rinde_y_hay_tope():
    assert not voz.fin_de_escucha([50] * 79)
    assert voz.fin_de_escucha([50] * 80)                 # 8 s sin hablar
    assert voz.fin_de_escucha([3000] * int(voz.TOPE / voz.BLOQUE))  # 60 s hablando sin parar
    assert voz.TOPE >= 45


def test_el_umbral_sube_con_el_ruido_de_fondo():
    # Un ventilador a 900 de RMS no cuenta como voz; hablar encima sí.
    ruido = [900] * 30
    assert not voz.hubo_voz(ruido)
    assert voz.hubo_voz(ruido + [4000] * 5)


def test_al_nivel_recibe_cada_bloque(monkeypatch):
    niveles = []
    monkeypatch.setattr(voz, "sd", FakeSD())
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="hola"))
    assert voz.escuchar(al_nivel=niveles.append) == ("hola", None)
    assert len(niveles) == 3 + 10 + 18 and max(niveles) > 2000  # cerró a los 1,8 s callado


def test_nunca_hablo_lo_dice(monkeypatch):
    bajo = [_bloque(200)] * 90  # hay sonido (no es silencio digital) pero no voz
    monkeypatch.setattr(voz, "sd", FakeSD(bajo))
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="no debería"))
    assert voz.escuchar() == (None, "No te oí hablar. Pulsa el micrófono y habla cuando veas las ondas.")


# --- OBSIDIAN: voz neuronal, con la local de respaldo ---

def test_voz_neuronal_con_los_ajustes_y_los_tiempos_de_palabra(monkeypatch):
    recibido, palabras = {}, []

    def _neural(texto, prefs, al_palabra):
        recibido.update(texto=texto, voz=prefs["voz"], tono=prefs["voz_tono"])
        assert voz.hablando["motor"] == "neural"  # la cara enciende el indicador de nube
        al_palabra(0.4)

    monkeypatch.setattr(voz, "edge_tts", object())
    monkeypatch.setattr(voz, "_hablar_neural", _neural)
    assert voz.hablar("Sistemas en línea.", al_palabra=palabras.append) is True
    assert recibido == {"texto": "Sistemas en línea.", "voz": "es-ES-AlvaroNeural", "tono": "-6Hz"}
    assert palabras == [0.4] and voz.hablando["motor"] is None


def test_sin_red_cae_a_la_voz_de_windows(monkeypatch):
    usadas = []
    monkeypatch.setattr(voz, "edge_tts", object())
    monkeypatch.setattr(voz, "_hablar_neural", lambda *a: (_ for _ in ()).throw(OSError("sin red")))
    monkeypatch.setattr(voz, "pyttsx3", object())
    monkeypatch.setattr(voz, "_hablar_sistema", lambda texto, al: usadas.append(texto))
    assert voz.hablar("hola") is True and usadas == ["hola"]


def test_voz_local_no_manda_nada_a_la_nube(monkeypatch):
    import preferencias
    preferencias.guardar(voz_local=True, voz="es-CO-GonzaloNeural")
    monkeypatch.setattr(voz, "edge_tts", object())
    monkeypatch.setattr(voz, "_hablar_neural", lambda *a: pytest.fail("no debe ir a la nube"))
    monkeypatch.setattr(voz, "pyttsx3", object())
    monkeypatch.setattr(voz, "_hablar_sistema", lambda texto, al: None)
    assert voz.hablar("hola") is True


def test_preferencias_con_defecto_y_tolerantes(tmp_path):
    import preferencias
    assert preferencias.cargar()["voz"] == "es-ES-AlvaroNeural"  # sin archivo: el defecto
    open(preferencias.RUTA, "w").write('{"cerebro": "nemotron", "voz": 7, "voz_local": true}')
    p = preferencias.cargar()
    assert "cerebro" not in p and p["voz"] == "es-ES-AlvaroNeural" and p["voz_local"] is True
    open(preferencias.RUTA, "w").write("roto{")
    assert preferencias.cargar() == preferencias.DEFECTO


def test_detener_corta_la_escucha(monkeypatch):
    class SDQueSePara(FakeSD):
        def RawInputStream(self, callback, **kw):
            voz.detener.set()  # David pulsó MIC en la barra superior
            return FakeStream(VOZ, callback, **kw)

    monkeypatch.setattr(voz, "sd", SDQueSePara())
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="no debería"))
    assert voz.escuchar() == (None, "Escucha detenida.")


# --- Fase 11: sesión de voz que siempre termina, con MIC honesto ---

def test_mic_encendido_solo_mientras_graba_y_transcripcion_con_tope(monkeypatch):
    abierto_al_grabar, abierto_al_transcribir, reconocedores = [], [], []

    class SRConTope(FakeSR):
        def Recognizer(self):
            rec = super().Recognizer()
            reconocedores.append(rec)
            return rec

    monkeypatch.setattr(voz, "sd", FakeSD())
    monkeypatch.setattr(voz, "sr", SRConTope(resultado="hola"))
    texto = voz.escuchar(al_nivel=lambda n: abierto_al_grabar.append(voz.micro["abierto"]),
                         al_transcribir=lambda: abierto_al_transcribir.append(voz.micro["abierto"]))
    assert texto == ("hola", None)
    assert abierto_al_grabar and all(abierto_al_grabar)
    assert abierto_al_transcribir == [False]  # el micro ya se cerró: la cara sale de LISTENING
    # Google nunca puede dejar a Casper colgado: la transcripción tiene tope.
    assert reconocedores[0].operation_timeout == voz.RECONOCER_MAX
    assert voz.micro["abierto"] is False


def test_mic_se_apaga_aunque_la_grabacion_falle(monkeypatch):
    class SDQueSeCae(FakeSD):
        def RawInputStream(self, callback, **kw):
            class Roto(FakeStream):
                def __enter__(self):
                    raise OSError("Unanticipated host error")
            return Roto([], callback)

    monkeypatch.setattr(voz, "sd", SDQueSeCae())
    monkeypatch.setattr(voz, "sr", FakeSR(resultado="no"))
    monkeypatch.setattr(voz.sd, "_terminate", lambda: None, raising=False)
    monkeypatch.setattr(voz.sd, "_initialize", lambda: None, raising=False)
    llamado = []
    texto, error = voz.escuchar(al_transcribir=lambda: llamado.append(1))
    assert texto is None and "No pude acceder" in error
    assert voz.micro["abierto"] is False and llamado == []
