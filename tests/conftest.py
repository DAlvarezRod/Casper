"""Aislamiento de las pruebas: ningún test depende del entorno real.

Por qué existe este archivo: `src/main.py` carga el `.env` al
importarse (`load_dotenv()`), y pytest importa TODOS los archivos de
pruebas antes de ejecutar el primero. Sin este aislamiento, un `.env`
real con `CASPER_LLM=gemini` y una `GEMINI_API_KEY` válida cambia lo
que hacen las pruebas: el cerebro llama a la API de verdad y 12
pruebas fallan aunque el código esté bien (las de Ollama esperan el
proveedor por defecto, y las del dispatcher esperan que el cerebro
no esté disponible). Las pruebas deben pasar igual con o sin `.env`,
con o sin Ollama corriendo, y sin tocar la red: cada prueba que
necesita una respuesta falsa pone su propio `post_json`.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

import agente
import avatar
import boveda
import cerebro
import control
import ejecucion
import eventos
import investigacion
import juicio
import main
import memoria
import ojos
import perfil
import preferencias
import skills
import vivo
import voz
from conectores import base as conectores_base
from web import WebError


# Variables que cambian el comportamiento del cerebro o del modelo.
# Se borran antes de cada prueba; la prueba que necesita una en
# concreto la pone ella misma con monkeypatch.setenv (como hacen
# las pruebas de Gemini), que tiene prioridad sobre este fixture.
_VARS_CEREBRO = ("CASPER_LLM", "GEMINI_API_KEY", "GEMINI_MODEL", "GEMINI_MODEL_PRO",
                 "OLLAMA_URL", "OLLAMA_MODEL", "CASPER_DEBUG",
                 "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "SPOTIFY_CLIENT_ID",
                 "TAVILY_API_KEY", "NVIDIA_API_KEY", "NEMOTRON_MODEL", "NEMOTRON_THINKING",
                 "CASPER_LIMITE_GASTO_DIA", "CASPER_BOVEDA", "CASPER_CODIGO", "OPENAI_API_KEY")


def _sin_red(*args, **kwargs):
    # Si una prueba llega aquí sin haber puesto su propio post_json,
    # es que esperaba que el cerebro no estuviera disponible: sin red
    # es lo mismo que con Ollama caído o sin clave.
    raise WebError("sin conexión (pruebas sin red)")


@pytest.fixture(autouse=True)
def _entorno_limpio(monkeypatch, tmp_path):
    for var in _VARS_CEREBRO:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(cerebro, "post_json", _sin_red)
    # Conectores (Fase 13): ninguna prueba toca las APIs reales ni lee las
    # credenciales reales de credenciales/; cada prueba tiene las suyas.
    monkeypatch.setattr(conectores_base, "pedir", _sin_red)
    monkeypatch.setattr(investigacion, "pedir", _sin_red)  # Fase 14: nada de búsquedas reales
    monkeypatch.setattr(conectores_base, "RUTA_CREDENCIALES", str(tmp_path / "cuentas.json"))
    # Fase 20: la confirmación pendiente es juicio.pendiente (el mismo dict).
    for clave in juicio.pendiente:
        monkeypatch.setitem(juicio.pendiente, clave, None)
    monkeypatch.setitem(juicio.turno, "huellas", set())
    monkeypatch.setitem(juicio.turno, "desde", 0)
    juicio.parada.clear()
    # El cortocircuito del bucle agente es estado global: sin esto, una
    # prueba que falla por red dejaría el bucle saltado en la siguiente.
    monkeypatch.setitem(main._cortocircuito, "desde", None)
    # Fase 15: nunca la pantalla ni la cámara reales, ni la carpeta real de capturas.
    def _sin_ojos():
        raise OSError("captura real bloqueada en las pruebas")
    monkeypatch.setattr(ojos, "capturar_pantalla", _sin_ojos)
    monkeypatch.setattr(ojos, "capturar_camara", _sin_ojos)
    monkeypatch.setattr(ojos, "CARPETA_CAPTURAS", str(tmp_path / "capturas"))
    monkeypatch.setitem(ojos.turno, "mensaje", "")
    monkeypatch.setattr(ojos, "bloqueado", {"camara": False, "pantalla": False})
    # OBSIDIAN: nunca la voz neuronal real (red) ni el preferencias.json real.
    monkeypatch.setattr(voz, "edge_tts", None)
    monkeypatch.setattr(preferencias, "RUTA", str(tmp_path / "preferencias.json"))
    # Fase 16: nunca el casper.db real. Con episodios y preferencias en él,
    # el contexto del cerebro cambiaría según los datos de David.
    monkeypatch.setattr(memoria, "DB_PATH", str(tmp_path / "casper.db"))
    # Fase 25: nunca el PERFIL.md real, la carpeta skills/ real ni la bóveda real
    # (CASPER_BOVEDA se borra arriba). El aviso de «sin perfil» se da por dicho.
    monkeypatch.setattr(perfil, "RUTA", str(tmp_path / "PERFIL.md"))
    monkeypatch.setitem(perfil._avisado, "hecho", True)
    monkeypatch.setattr(skills, "CARPETA", str(tmp_path / "skills"))
    monkeypatch.setattr(boveda, "RESPALDOS", str(tmp_path / "respaldos_boveda"))
    # Fase 26: nunca el sandbox, los respaldos ni C:\Proyectos reales de David.
    monkeypatch.setattr(ejecucion, "SANDBOX", str(tmp_path / "sandbox"))
    monkeypatch.setattr(ejecucion, "RESPALDOS", str(tmp_path / "respaldos_ejecucion"))
    monkeypatch.setattr(ejecucion, "PROYECTOS_BASE", str(tmp_path / "Proyectos"))
    # Fase 23: nunca la cámara ni la pantalla reales en vivo, ni hilos de sesión;
    # cada prueba empieza sin sesiones y los avisos no se imprimen.
    def _sin_vivo(fuente):
        raise OSError("visión en vivo real bloqueada en las pruebas")
    monkeypatch.setattr(vivo, "abrir", _sin_vivo)
    monkeypatch.setattr(vivo, "_lanzar", lambda sesion: None)
    monkeypatch.setattr(vivo, "sesiones", {})
    monkeypatch.setattr(vivo, "al_avisar", lambda texto: None)
    # Estado global de un turno a otro: el modelo usado y la forma manual.
    monkeypatch.setitem(agente.ultimo_turno, "modelos", [])
    monkeypatch.setitem(avatar.forma_manual, "forma", None)
    # Nunca el volumen real de Windows: cada prueba pone sus altavoces falsos.
    def _sin_altavoces():
        raise OSError("volumen real bloqueado en las pruebas")
    monkeypatch.setattr(main, "_altavoces", _sin_altavoces)
    # Fase 24: nada toca el sistema real (brillo, ventanas, procesos, ratón,
    # teclado, UI Automation) ni la API de Terra; cada prueba pone sus falsos.
    def _sin_sistema(*args, **kwargs):
        raise OSError("sistema real bloqueado en las pruebas")
    for nombre in control.PRIMITIVAS:
        monkeypatch.setattr(control, nombre, _sin_sistema)
    # Fase 28: ninguna fuente real de eventos (correo, batería, USB...), ningún
    # toast real ni hilo vigilante; cada prueba pone sus fuentes falsas.
    monkeypatch.setattr(eventos, "fuentes", {**{k: _sin_sistema for k in eventos.fuentes},
                                             "reloj": eventos.fuentes["reloj"]})
    monkeypatch.setattr(eventos, "_toast", _sin_sistema)
    monkeypatch.setattr(eventos, "al_avisar", lambda texto: None)
    monkeypatch.setattr(eventos, "es_frontal", lambda: False)
    monkeypatch.setattr(eventos, "iniciar", lambda: None)
    eventos.reiniciar_estado()
    monkeypatch.setattr(ojos, "en_uso", {"camara": False, "pantalla": False})
