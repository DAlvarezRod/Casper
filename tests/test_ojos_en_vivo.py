"""Fase 23: ojos en vivo (src/vivo.py).

Todo simulado: ni cámara ni pantalla reales (lectores falsos), ni hilos
(conftest anula vivo._lanzar y cada prueba da los pasos a mano), ni APIs
reales (post_json o ojos._describir falsos).
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest
from PIL import Image

import cara
import cerebro
import main
import memoria
import ojos
import vivo
from web import WebError


def _imagen(color=(20, 20, 20)):
    return Image.new("RGB", (320, 180), color)


class _Lector:
    # Una cámara/pantalla de mentira: devuelve imágenes y apunta si se cerró.
    def __init__(self):
        self.cerrado = False

    def leer(self):
        return _imagen()

    def cerrar(self):
        self.cerrado = True


@pytest.fixture
def lectores(monkeypatch):
    abiertos = {}

    def _abrir(fuente):
        abiertos[fuente] = _Lector()
        return abiertos[fuente]
    monkeypatch.setattr(vivo, "abrir", _abrir)
    return abiertos


def _miradas(monkeypatch, respuestas):
    # ojos._describir falso: devuelve (o lanza) las respuestas en orden y apunta las preguntas.
    preguntas, guion = [], list(respuestas)

    def _describir(imagen, pregunta):
        preguntas.append(pregunta)
        r = guion.pop(0) if len(guion) > 1 else guion[0]
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(ojos, "_describir", _describir)
    return preguntas


# --- Frases: qué arranca y qué para ---

@pytest.mark.parametrize("mensaje, esperado", [
    ("mirame en vivo", ("iniciar", ["camara"])),
    ("casper, mirame en vivo", ("iniciar", ["camara"])),
    ("mira mi camara en vivo", ("iniciar", ["camara"])),
    ("mira mi pantalla en vivo", ("iniciar", ["pantalla"])),
    ("ve lo que estoy viendo", ("iniciar", ["pantalla"])),
    ("observa mi pantalla en tiempo real", ("iniciar", ["pantalla"])),
    ("mira mi camara y mi pantalla en vivo", ("iniciar", ["camara", "pantalla"])),
    ("quiero que me mires en vivo", ("iniciar", ["camara"])),
    ("deja de mirar", ("parar", None)),
    ("para de ver", ("parar", None)),
    ("deja de mirarme", ("parar", ["camara"])),
    ("deja de mirar la pantalla", ("parar", ["pantalla"])),
    ("apaga la camara", ("apagar", ["camara"])),
    ("avisame si alguien entra", ("avisar", "alguien entra")),
    ("guarda esto", ("guardar", None)),
    ("sesiones en vivo", ("sesiones", None)),
    # Lo que no es: sigue su camino de siempre.
    ("quiero ver un partido en vivo", None),
    ("mira el partido en vivo", None),
    ("que ves en la camara", None),
    ("que hay en mi pantalla", None),
    ("hola", None),
])
def test_pedir(mensaje, esperado):
    assert vivo.pedir(mensaje) == esperado


# --- Máquina de estados: arranque y parada ---

def test_arranque_y_parada_por_texto(lectores):
    r = main.process_message("mirame en vivo")
    assert r.startswith("Mirando la cámara en vivo") and "CAM queda en rojo" in r
    assert vivo.activas() == ["camara"] and vivo.transcurrido("camara") == "00:00"
    sesion = vivo.sesiones["camara"]
    r = main.process_message("deja de mirar")
    # Inmediata y sin preguntar: fuera del estado ya, y el hilo recibe la orden de soltar.
    assert r.startswith("Dejo de mirar la cámara") and vivo.activas() == []
    assert sesion.parada.is_set()


def test_parada_por_clic_es_por_fuente(lectores):
    main.process_message("mira mi camara y mi pantalla en vivo")
    assert vivo.activas() == ["camara", "pantalla"]
    # El clic en el indicador llama a vivo.parar([fuente]) (cara.detener).
    assert vivo.parar(["pantalla"]).startswith("Dejo de mirar la pantalla")
    assert vivo.activas() == ["camara"]
    main.process_message("apaga la camara")
    assert vivo.activas() == []


def test_el_hilo_suelta_la_camara_al_parar(lectores):
    main.process_message("mirame en vivo")
    sesion = vivo.sesiones["camara"]
    vivo.parar()
    vivo._bucle(sesion)  # el hilo ve la parada en su siguiente vuelta y cierra
    assert lectores["camara"].cerrado


def test_sin_sesion_las_frases_de_parar_no_se_interceptan(monkeypatch):
    monkeypatch.setattr(main, "_procesar", lambda m: "respuesta normal")
    assert main.process_message("tengo que parar de ver series") == "respuesta normal"
    assert main.process_message("avisame si llueve") == "respuesta normal"
    assert main.process_message("guarda esto") == "respuesta normal"


def test_no_arranca_si_esta_bloqueada_o_no_abre(monkeypatch):
    monkeypatch.setitem(ojos.bloqueado, "camara", True)
    assert main.process_message("mirame en vivo").startswith("No empecé a mirar: la cámara está bloqueada")
    monkeypatch.setitem(ojos.bloqueado, "camara", False)
    r = main.process_message("mirame en vivo")  # conftest: abrir() falla como sin cámara
    assert r.startswith("No empecé a mirar: no pude abrir la cámara") and vivo.activas() == []


def test_registro_de_sesiones_solo_tiempos(lectores):
    main.process_message("mira mi pantalla en vivo")
    vivo.paso(vivo.sesiones["pantalla"], _imagen(), 1.0)
    main.process_message("deja de mirar")
    (fuente, inicio, fin), = memoria.sesiones_vivo()
    assert fuente == "pantalla" and inicio and fin
    assert main.process_message("sesiones en vivo").startswith("Cuándo estuve mirando en vivo:\n- pantalla:")


# --- Muestreo: lógica pura con fotogramas falsos ---

def test_sin_alertas_la_nube_no_se_toca_aunque_todo_cambie(monkeypatch):
    preguntas = _miradas(monkeypatch, ["NO"])
    s = vivo.Sesion("camara", _Lector(), 0.0)
    for i, color in enumerate([(0, 0, 0), (255, 255, 255), (0, 0, 0)]):
        assert vivo.paso(s, _imagen(color), 10.0 * i) == []
    assert preguntas == [] and s.percepcion["movimiento"] == 1.0  # local sí lo vio


def test_con_alerta_mira_al_cambiar_y_por_muestreo_pero_no_mas_seguido(monkeypatch):
    monkeypatch.setenv("CASPER_VIVO_MUESTREO", "30")
    preguntas = _miradas(monkeypatch, ["NO"])
    s = vivo.Sesion("camara", _Lector(), 0.0)
    s.alertas.append("alguien entra")
    negro, blanco = _imagen((0, 0, 0)), _imagen((255, 255, 255))
    vivo.paso(s, negro, 0.0)        # primera referencia: mira
    vivo.paso(s, blanco, 1.0)       # cambió, pero hace < 4 s: no
    vivo.paso(s, blanco, 5.0)       # cambió respecto a la última mirada y pasaron 4 s: mira
    vivo.paso(s, blanco, 20.0)      # nada cambió y no llegó al muestreo: no
    vivo.paso(s, blanco, 35.1)      # 30 s sin mirar: mirada de control
    assert len(preguntas) == 3 and "alguien entra" in preguntas[0]


def test_una_alerta_cumplida_avisa_una_vez(monkeypatch):
    _miradas(monkeypatch, ["SI\nUna persona entra por la puerta."])
    s = vivo.Sesion("camara", _Lector(), 0.0)
    s.alertas.append("alguien entra")
    assert vivo.paso(s, _imagen(), 0.0) == ["Ojo, David (cámara): Una persona entra por la puerta."]
    assert s.alertas == [] and vivo.paso(s, _imagen((200, 0, 0)), 10.0) == []


def test_mano_levantada_con_landmarks_de_pose():
    class P:
        def __init__(self, y):
            self.y = y
    puntos = [P(0.5)] * 33
    assert not vivo.mano_levantada(puntos)
    arriba = list(puntos)
    arriba[15] = P(0.2)  # muñeca izquierda por encima del hombro (y crece hacia abajo)
    assert vivo.mano_levantada(arriba) and not vivo.mano_levantada(None)
    s = vivo.Sesion("camara", _Lector(), 0.0)
    vivo.paso(s, _imagen(), 0.0, pose=lambda img, t: arriba)
    assert s.percepcion["presente"] and s.percepcion["mano_levantada"]
    vivo.paso(s, _imagen(), 1.0, pose=lambda img, t: None)
    assert s.percepcion["presente"] is False


# --- Cuota: pausa con aviso honesto, la percepción local sigue ---

def test_cuota_diaria_agotada_pausa_la_nube_y_lo_dice(monkeypatch):
    preguntas = _miradas(monkeypatch, [WebError("HTTP 429: GenerateRequestsPerDayPerProject")])
    s = vivo.Sesion("pantalla", _Lector(), 0.0)
    s.alertas.append("sale un error en rojo")
    aviso, = vivo.paso(s, _imagen((0, 0, 0)), 0.0)
    assert aviso.startswith("Gemini agotó la cuota diaria: sigo percibiendo la pantalla en local")
    assert "No voy a fingir" in aviso
    vivo.paso(s, _imagen((255, 255, 255)), 100.0)
    assert len(preguntas) == 1                          # la nube no se vuelve a tocar
    assert s.percepcion["movimiento"] == 1.0            # pero en local sigue viendo cambios


def test_limite_por_minuto_pausa_un_rato_y_vuelve(monkeypatch):
    preguntas = _miradas(monkeypatch, [WebError("HTTP 429: per minute"), "NO"])
    s = vivo.Sesion("camara", _Lector(), 0.0)
    s.alertas.append("x")
    assert "límite por minuto" in vivo.paso(s, _imagen((0, 0, 0)), 0.0)[0]
    vivo.paso(s, _imagen((255, 255, 255)), 30.0)   # en pausa
    vivo.paso(s, _imagen((0, 0, 0)), 61.0)         # pausa cumplida y hubo cambio: mira
    assert len(preguntas) == 2


def test_sin_clave_de_gemini_solo_percibe_en_local_y_lo_dice(lectores):
    r = main.process_message("mira mi pantalla en vivo")
    assert "falta GEMINI_API_KEY, así que solo percibo en local" in r
    assert main.process_message("avisame si sale un error").startswith(
        "Para avisarte de eso tendría que entender la imagen y falta GEMINI_API_KEY")


# --- Preguntas durante la sesión: la sesión es el permiso ---

def _gemini(texto=None, llamada=None):
    parte = ({"functionCall": {"name": llamada, "args": {}}, "thoughtSignature": "f"} if llamada
             else {"text": texto})
    return {"candidates": [{"content": {"role": "model", "parts": [parte]}}]}


def test_con_sesion_pregunta_sin_permiso_explicito_y_nada_va_a_nemotron(monkeypatch, lectores):
    main.process_message("mirame en vivo")
    vivo.paso(vivo.sesiones["camara"], _imagen((90, 60, 30)), 0.0)
    enviadas, bucle = [], [_gemini(llamada="ver_camara"), _gemini("Tienes una taza en la mano.")]

    def _post(url, cuerpo, headers=None, timeout=None):
        destino = "nvidia" if "nvidia.com" in url else "gemini"
        enviadas.append((destino, json.dumps(cuerpo, ensure_ascii=False)))
        if destino == "nvidia":
            return {"choices": [{"message": {"content": "no debería"}}]}
        if "inline_data" in enviadas[-1][1]:
            return _gemini("Una mano sosteniendo una taza.")
        return bucle.pop(0)
    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-prueba")
    monkeypatch.setenv("CASPER_LLM", "nemotron")  # aun forzado: con sesión, el turno es personal
    r = main.process_message("que tengo en la mano ahora")
    assert r == "Tienes una taza en la mano."
    assert not any(d == "nvidia" for d, _ in enviadas)              # ni un paso a NVIDIA
    assert [d for d, c in enviadas if "inline_data" in c] == ["gemini"]  # el fotograma, solo a Gemini
    assert "Sesión en vivo activa: CÁMARA" in enviadas[0][1]       # el bucle sabe que está mirando
    assert vivo.sesiones["camara"].ultima_mirada[1] == "Una mano sosteniendo una taza."


def test_sin_sesion_sigue_haciendo_falta_pedirlo(monkeypatch):
    assert ojos.ver_camara().startswith("ERROR: no capturo la cámara porque David no lo pidió")


# --- Nada se guarda sin pedirlo ---

def test_nada_se_guarda_sin_pedirlo_y_guarda_esto_dice_la_ruta(monkeypatch, lectores):
    _miradas(monkeypatch, ["NO"])
    main.process_message("mira mi pantalla en vivo")
    s = vivo.sesiones["pantalla"]
    s.alertas.append("x")
    for i in range(3):
        vivo.paso(s, _imagen((i * 80, 0, 0)), 10.0 * i)
    assert not os.path.exists(ojos.CARPETA_CAPTURAS)
    r = main.process_message("guarda esto")
    ruta = r.removeprefix("Guardado: ")
    assert r.startswith("Guardado: ") and os.path.exists(ruta) and "pantalla_" in ruta
    assert len(os.listdir(ojos.CARPETA_CAPTURAS)) == 1


# --- La cara ---

def test_indicador_y_forma_durante_la_sesion():
    assert cara.texto_indicador("CAM", True, "03:12") == "CAM ● 03:12"
    assert cara.texto_indicador("CAM", False, "") == "CAM"
    assert cara.forma_con_vivo("core", True) == "encubierto"
    assert cara.forma_con_vivo("industrial", True) == "industrial"
    assert cara.forma_con_vivo("core", False) == "core"


def test_panel_dice_que_ve_desde_cuando_y_el_ultimo_analisis(lectores):
    main.process_message("mirame en vivo")
    vivo.anotar_mirada("camara", "Una persona frente al portátil.")
    panel = vivo.estado_panel()
    assert panel.startswith("CÁMARA  desde ") and "último análisis" in panel
    assert "Una persona frente al portátil." in panel
    vivo.parar()
    assert vivo.estado_panel() == ""


# --- Ronda 2: vista en vivo con HUD y avatar flotante ---

class _P:
    # Un landmark de mentira (MediaPipe da x, y normalizados de 0 a 1).
    def __init__(self, x, y):
        self.x, self.y = x, y


def _pose():
    return [_P(0.3 + 0.01 * i, 0.2 + 0.015 * i) for i in range(33)]


def test_que_se_dibuja_segun_la_sesion():
    marcas = {"pose": _pose(), "manos": [[_P(0.5, 0.5)] * 21], "rostro": []}
    assert vivo.que_dibujar("camara", marcas) == ["pose", "manos"]  # sin rostro en este cuadro
    assert vivo.que_dibujar("camara", {}) == []                    # nadie: la imagen tal cual
    assert vivo.que_dibujar("pantalla", marcas) == []              # pantalla: la captura tal cual


def test_el_hud_dibuja_encima_en_camara_y_no_toca_la_pantalla():
    imagen = _imagen((0, 0, 0))
    limpia = vivo.dibujar_hud("pantalla", imagen, {"pose": _pose()}, (320, 180))
    assert limpia.getextrema() == ((0, 0), (0, 0), (0, 0))       # tal cual: todo negro
    hud = vivo.dibujar_hud("camara", imagen, {"pose": _pose(), "manos": [], "rostro": []}, (320, 180))
    assert hud.size == (320, 180) and hud.getextrema() != limpia.getextrema()
    assert imagen.getextrema() == ((0, 0), (0, 0), (0, 0))        # el original no se toca


def test_la_vista_aparece_con_la_sesion_y_se_va_al_parar(lectores):
    assert vivo.contenido_vista(True) is None                    # sin sesión: el chat como siempre
    main.process_message("mira mi camara y mi pantalla en vivo")
    assert vivo.contenido_vista(True) is None                    # aún sin fotograma
    marcas = {"pose": _pose()}
    vivo.paso(vivo.sesiones["pantalla"], _imagen((9, 9, 9)), 0.0)
    assert vivo.contenido_vista(True)[0] == "pantalla"
    vivo.paso(vivo.sesiones["camara"], _imagen(), 0.0, percibir=lambda img, t: marcas)
    fuente, imagen, dibujo = vivo.contenido_vista(True)
    assert fuente == "camara" and dibujo is marcas               # con las dos, la cámara (lleva HUD)
    assert vivo.contenido_vista(False) is None                   # desactivada por David
    main.process_message("deja de mirar")
    assert vivo.contenido_vista(True) is None                    # al parar, el chat vuelve a su sitio


def test_percepcion_con_manos_y_rostro_da_presencia():
    s = vivo.Sesion("camara", _Lector(), 0.0)
    vivo.paso(s, _imagen(), 0.0, percibir=lambda img, t: {"pose": None, "manos": [],
                                                          "rostro": [[_P(0.5, 0.5)]]})
    assert s.percepcion["presente"] and s.n == 1                 # el rostro basta para "hay alguien"
    vivo.paso(s, _imagen(), 0.1, percibir=lambda img, t: {"pose": None, "manos": [], "rostro": []})
    assert s.percepcion["presente"] is False and s.n == 2


@pytest.mark.parametrize("pantalla, al_frente, mini, visible", [
    (True, False, False, True),    # mira la pantalla y David está en otra app: presencia visible
    (True, True, False, False),    # la ventana de Casper delante: no hace falta
    (True, False, True, False),    # el MINI ya es esa presencia
    (False, False, False, False),  # sin sesión de pantalla (o al parar): desaparece
])
def test_cuando_aparece_el_avatar_flotante(pantalla, al_frente, mini, visible):
    assert cara.ver_flotante(pantalla, al_frente, mini) is visible


# --- Ronda 3: fluidez (desacople, interpolación, fps medidos) ---

def test_fps_configurable_con_valor_fluido_por_defecto(monkeypatch):
    assert vivo.fps_objetivo() == 30
    monkeypatch.setenv("CASPER_VIVO_FPS", "24")
    assert vivo.fps_objetivo() == 24 and vivo.fps_captura("camara") == 24
    assert vivo.fps_captura("pantalla") == 1          # la pantalla no cambia
    monkeypatch.setenv("CASPER_VIVO_FPS", "500")
    assert vivo.fps_objetivo() == 60                   # con tope
    monkeypatch.setenv("CASPER_VIVO_FPS", "rapido")
    assert vivo.fps_objetivo() == 30


def test_medidor_da_fps_reales_y_cero_si_la_fuente_se_calla():
    m = vivo.Medidor(ventana=2.0)
    assert m.fps() == 0.0
    for i in range(31):
        m.marcar(10 + i / 30)                          # 30 marcas por segundo
    assert round(m.fps(11.0)) == 30
    assert m.fps(20.0) == 0.0                          # nada desde hace 9 s: no se inventa
    lento = vivo.Medidor()
    for i in range(11):
        lento.marcar(i / 10)
    assert round(lento.fps(1.0)) == 10


def test_nota_de_fps_honesta():
    assert vivo.nota_fps("camara", 30, 29.6, 10, 28.4) == \
        "vista 28 fps · captura 30 fps · percepción 10 fps (objetivo 30)"
    poca_luz = vivo.nota_fps("camara", 30, 14.8, 10, 14.5)
    assert "la cámara no da más de 15 fps (poca luz o el límite del dispositivo)" in poca_luz
    lenta = vivo.nota_fps("camara", 30, 30, 10, 12)
    assert "la vista va por detrás de la cámara" in lenta
    assert "\n" not in vivo.nota_fps("pantalla", 1, 1, 1, 1)


def test_interpolacion_entre_pasadas_del_modelo():
    ant = {"pose": [_P(0.0, 0.0)] * 33, "manos": [[_P(0.2, 0.2)] * 21], "rostro": []}
    act = {"pose": [_P(1.0, 0.5)] * 33, "manos": [[_P(0.4, 0.4)] * 21], "rostro": []}
    # Pasadas a t=0,0 y t=0,1: la mezcla dura medio intervalo (0,05 s).
    medio = vivo.interpolar(ant, act, 0.0, 0.1, 0.125)
    assert medio["pose"][0] == pytest.approx((0.5, 0.25))
    assert medio["manos"][0][0] == pytest.approx((0.3, 0.3))
    assert vivo.interpolar(ant, act, 0.0, 0.1, 0.1)["pose"][0] == (0.0, 0.0)   # recién llegada
    assert vivo.interpolar(ant, act, 0.0, 0.1, 0.2) is act                      # ya la última
    assert vivo.interpolar(None, act, None, 0.1, 0.12) is act                   # primera pasada
    cambia = dict(act, manos=[[_P(0.4, 0.4)] * 21] * 2)                         # apareció otra mano
    assert vivo.interpolar(ant, cambia, 0.0, 0.1, 0.125)["manos"] is cambia["manos"]


def test_desacople_la_imagen_no_espera_al_modelo(lectores):
    main.process_message("mirame en vivo")
    s = vivo.sesiones["camara"]
    viejo, nuevo = _imagen((10, 10, 10)), _imagen((200, 200, 200))
    marcas = {"pose": _pose()}
    # El hilo de captura ya entregó un fotograma más nuevo que el que el modelo procesa.
    s.fotograma, s.n_captura = nuevo, 5
    vivo.paso(s, viejo, 1.0, percibir=lambda img, t: marcas)
    assert s.fotograma is nuevo                        # la percepción no hace retroceder la vista
    fuente, imagen, dibujo = vivo.contenido_vista(True, ahora=1.5)
    assert imagen is nuevo and dibujo is marcas        # imagen fresca + últimos landmarks


def test_el_hilo_de_captura_no_corre_modelos_y_mide_fps(lectores, monkeypatch):
    main.process_message("mirame en vivo")
    s = vivo.sesiones["camara"]
    leidos = []

    class Contador(_Lector):
        def leer(self):
            leidos.append(1)
            if len(leidos) == 5:
                s.parada.set()                         # parar tras 5 fotogramas
            return _imagen()
    s.lector = Contador()
    monkeypatch.setattr(vivo, "paso", lambda *a, **k: pytest.fail("la captura no percibe"))
    monkeypatch.setenv("CASPER_VIVO_FPS", "60")
    vivo._bucle(s)
    assert s.n_captura == 5 and len(s.medidor_captura.marcas) == 5
    assert s.n == 0                                    # ninguna pasada de modelo en este hilo
