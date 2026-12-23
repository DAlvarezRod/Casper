# Ojos en vivo de Casper (Fase 23): «mírame en vivo», «mira mi pantalla en
# vivo», y Casper sigue viendo hasta que David dice que pare.
#
# Arquitectura (la que sugirió David el 11 dic): percepción LOCAL + comprensión
# en la NUBE solo cuando hace falta.
# - Local, gratis, en su máquina: la cámara se lee a ~8 fps y la pantalla a
#   1 fps. MediaPipe (pose) dice si David está y si levanta la mano; la
#   diferencia entre fotogramas dice si se mueve o si cambió la pantalla.
#   Nota honesta: MediaPipe en Python/Windows corre en CPU (unos 10 ms por
#   fotograma), no en la RTX 3050: su GPU solo está en otras plataformas.
# - Nube (Gemini, la misma visión de la Fase 15): solo cuando David pregunta
#   («¿qué tengo en la mano?») o cuando hay una alerta suya («avísame si...»)
#   y la percepción local vio un cambio. Nunca se sube vídeo continuo.
# - Por qué no la Gemini Live API (11 dic): la clave de David sí tiene
#   modelos Live, pero suben vídeo sin parar, cortan la sesión de audio+vídeo
#   a los 2 min sin compresión (y la conexión a ~10 min), sustituirían al
#   bucle agente con sus herramientas y reglas, y pedían websockets y un SDK
#   nuevo. Muestrear un fotograma cuando importa cuesta 1-2,5 s por mirada.
#
# Reglas que no cambian: los fotogramas solo van a Gemini (nunca a NVIDIA);
# nada se guarda salvo «guarda esto»; nunca se transcriben credenciales;
# nadie se identifica por nombre (ojos.INSTRUCCIONES). La sesión es el
# permiso: mientras está activa, Casper mira sin preguntar cada vez.
import os
import re
import threading
import time
import urllib.request
from collections import deque, namedtuple

import diseno
import memoria
import ojos
from web import WebError

FUENTES = ("camara", "pantalla")
NOMBRE = {"camara": "cámara", "pantalla": "pantalla"}
INDICADOR = {"camara": "CAM", "pantalla": "PANT"}
# Ronda 3: captura y percepción van desacopladas. La cámara se lee (y se
# muestra) a CASPER_VIVO_FPS; los modelos corren a su ritmo sobre el último
# fotograma. La pantalla sigue a 1 fps (capturarla cuesta y casi no cambia).
FPS_PERCEPCION = {"camara": 10, "pantalla": 1}
FPS_POR_DEFECTO = 30


def fps_objetivo():
    # fps de captura y vista de la cámara. Configurable (CASPER_VIVO_FPS); 30
    # es lo que entrega la webcam de David (medido: 30,3 fps a 640x480).
    try:
        return min(60.0, max(5.0, float(os.environ.get("CASPER_VIVO_FPS", FPS_POR_DEFECTO))))
    except ValueError:
        return float(FPS_POR_DEFECTO)


def fps_captura(fuente):
    return fps_objetivo() if fuente == "camara" else 1.0


class Medidor:
    # fps REALES (no prometidos) en una ventana deslizante de marcas de tiempo.
    def __init__(self, ventana=2.0):
        self.ventana = ventana
        self.marcas = deque()

    def marcar(self, t):
        self.marcas.append(t)
        while self.marcas and t - self.marcas[0] > self.ventana:
            self.marcas.popleft()

    def fps(self, ahora=None):
        marcas = list(self.marcas)
        if len(marcas) < 2 or (ahora is not None and ahora - marcas[-1] > self.ventana):
            return 0.0  # pocas marcas, o la fuente se quedó callada
        return (len(marcas) - 1) / (marcas[-1] - marcas[0]) if marcas[-1] > marcas[0] else 0.0


def nota_fps(fuente, objetivo, captura, percepcion, vista):
    # Lo que el panel CONTEXTO dice de la fluidez, con los fps medidos. Pura.
    texto = (f"vista {vista:.0f} fps · captura {captura:.0f} fps · percepción "
             f"{percepcion:.0f} fps (objetivo {objetivo:.0f})")
    if fuente != "camara":
        return texto
    if 0 < captura < 0.8 * objetivo:
        return (texto + f"\nla cámara no da más de {captura:.0f} fps (poca luz o el límite del "
                "dispositivo): lo que ves es lo que entrega")
    if 0 < vista < 0.8 * min(objetivo, captura or objetivo):
        return texto + "\nla vista va por detrás de la cámara: el equipo está ocupado"
    return texto


Punto = namedtuple("Punto", "x y")


def _mezclar(ant, act, a):
    if not ant or not act or len(ant) != len(act):
        return act
    return [Punto(p.x + (q.x - p.x) * a, p.y + (q.y - p.y) * a) for p, q in zip(ant, act)]


def interpolar(ant, act, t_ant, t_act, ahora):
    # Landmarks entre dos pasadas de modelo: de la anterior a la última en medio
    # intervalo (≈50 ms a 10 fps), y luego la última tal cual. El esqueleto se
    # mueve suave a los fps de la vista sin esperar al modelo. Pura.
    if not ant or not act or t_ant is None or t_act is None or t_act <= t_ant:
        return act
    a = (ahora - t_act) / ((t_act - t_ant) * 0.5)
    if a >= 1:
        return act
    a = max(0.0, a)
    mezcla = {}
    for capa, valor in act.items():
        previo = ant.get(capa)
        if capa == "pose":
            mezcla[capa] = _mezclar(previo, valor, a)
        elif previo and valor and len(previo) == len(valor):
            mezcla[capa] = [_mezclar(p, q, a) for p, q in zip(previo, valor)]
        else:
            mezcla[capa] = valor
    return mezcla
LADO_LOCAL = 96            # px de la miniatura gris con la que se compara: barata y suficiente
UMBRAL_CAMBIO = 0.06       # diferencia media (0..1) desde la última mirada que cuenta como cambio
UMBRAL_MOVIMIENTO = 0.02   # entre dos fotogramas seguidos: David se está moviendo
MIN_ENTRE_MIRADAS = 4.0    # s: ni con cambios constantes se pregunta a Gemini más seguido
PAUSA_MINUTO = 60.0        # s sin nube tras un 429 por minuto
PAUSA_SIN_RED = 30.0
CARPETA_MODELOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "modelos")
# Modelos de MediaPipe (se descargan una vez, ~17 MB entre los tres). Los tres
# juntos cuestan ~22 ms por fotograma en CPU: de sobra para 8 fps.
_URL = "https://storage.googleapis.com/mediapipe-models/"
MODELOS = {"pose": ("pose_landmarker_lite.task",
                    _URL + "pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"),
           "manos": ("hand_landmarker.task",
                     _URL + "hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"),
           "rostro": ("face_landmarker.task",
                      _URL + "face_landmarker/face_landmarker/float16/latest/face_landmarker.task")}


def muestreo():
    # s entre miradas de control con una alerta activa aunque nada cambie.
    # Configurable (CASPER_VIVO_MUESTREO en el .env); 30 s cuida la cuota gratis.
    try:
        return max(MIN_ENTRE_MIRADAS, float(os.environ.get("CASPER_VIVO_MUESTREO", 30)))
    except ValueError:
        return 30.0


# Quién recibe los avisos que salen del hilo de la sesión (alertas, cuota,
# cámara perdida). La CLI imprime; la cara lo cambia por su aviso.
al_avisar = print

sesiones = {}  # fuente -> Sesion activa
_cerrojo = threading.Lock()


class Sesion:
    def __init__(self, fuente, lector, ahora):
        self.fuente = fuente
        self.lector = lector          # objeto con leer() -> PIL.Image y cerrar()
        self.inicio = ahora           # time.monotonic()
        self.desde = time.strftime("%H:%M")  # hora de reloj, para la cara
        self.parada = threading.Event()
        self.fotograma = None         # el último, solo en memoria; se sobrescribe
        # Ronda 3: landmarks de las dos últimas pasadas de modelo (para
        # interpolar) con su tiempo, y fps medidos de captura, percepción y vista.
        self.marcas, self.t_marcas = {}, None      # {"pose", "manos", "rostro"}
        self.marcas_ant, self.t_ant = None, None
        self.n = 0                    # pasadas de percepción
        self.n_captura = 0            # fotogramas del hilo de captura
        self.ultima_percibida = None
        self.medidor_captura, self.medidor_percepcion, self.medidor_vista = (
            Medidor(), Medidor(), Medidor())
        self.anterior = None          # miniatura del fotograma anterior (movimiento)
        self.referencia = None        # miniatura de la última mirada a la nube (cambio)
        self.percepcion = {"presente": None, "mano_levantada": False,
                           "movimiento": 0.0, "cambio": 0.0}
        self.sin_pose = False         # cámara sin MediaPipe: solo movimiento
        self.alertas = []             # condiciones de «avísame si...», en texto
        self.ultimo_envio = -1e9      # monotonic de la última mirada a Gemini
        self.ultima_mirada = None     # (hora "HH:MM:SS", texto) de lo último que vio Gemini
        self.pausa_hasta = 0.0        # sin nube hasta este monotonic (cuota, sin red)
        self.motivo_pausa = ""
        self.registro = None          # id en memoria.sesiones_vivo


# --- Frases de David (mensaje normalizado: minúsculas, sin tildes) ---

_EN_VIVO = re.compile(r"\ben (?:vivo|directo|tiempo real)\b|\bsin parar\b|\btodo el rato\b")
_LO_QUE_VEO = re.compile(r"\b(?:ve|mira|observa) lo que (?:estoy viendo|veo|tengo en (?:la )?pantalla)\b")
_VERBO = re.compile(r"\b(?:mirame|observame|vigilame|veme|mira|ve|observa|vigila|mires|veas|"
                    r"observes|vigiles|activa|enciende|abre)\b")
_A_CAMARA = re.compile(r"camara|webcam|\bmirame\b|\bobservame\b|\bvigilame\b|\bveme\b|"
                       r"\bme (?:mires|veas|observes)\b|\b(?:mirarme|verme|observarme|vigilarme)\b")
_A_PANTALLA = re.compile(r"pantalla|monitor|escritorio|lo que (?:estoy viendo|veo)\b")
_PARAR = re.compile(r"\b(?:deja|para|dejar|parar|termina|detente|deten) de (?:mirar|ver|observar|vigilar)"
                    r"(?:me|la|lo)?\b|\bno (?:me )?mires mas\b|\bya no (?:me )?mires\b")
_APAGAR = re.compile(r"\b(?:apaga|cierra|corta|quita|suelta) (?:la |mi |el )?(camara|webcam|pantalla)\b")
_AVISAR = re.compile(r"^(?:casper,? )?avisame (?:si|cuando) (.+)$")
_SIN_AVISOS = re.compile(r"\b(?:deja de avisarme|ya no me avises|quita (?:los|las) (?:avisos|alertas))\b")
_GUARDAR = re.compile(r"^(?:casper,? )?guarda (?:esto|eso|este fotograma|lo que ves|la imagen)$")
_SESIONES = re.compile(r"^(?:sesiones en vivo|cuando estuviste mirando|cuando me estuviste mirando)$")


def _fuentes(m):
    return [f for f, p in (("camara", _A_CAMARA), ("pantalla", _A_PANTALLA)) if p.search(m)]


def pedir(m):
    # Qué pide el mensaje respecto a la visión en vivo. Pura. Devuelve
    # ("iniciar", [fuentes]), ("parar", [fuentes] o None = todas),
    # ("apagar", [fuente]), ("avisar", condición), ("sin_avisos", None),
    # ("guardar", None), ("sesiones", None) o None si no va con esto.
    m = (m or "").strip()
    if _SESIONES.search(m):
        return "sesiones", None
    if _PARAR.search(m):
        return "parar", _fuentes(m) or None
    apagar = _APAGAR.search(m)
    if apagar:
        return "apagar", ["pantalla" if apagar.group(1) == "pantalla" else "camara"]
    if _SIN_AVISOS.search(m):
        return "sin_avisos", None
    aviso = _AVISAR.search(m)
    if aviso:
        return "avisar", aviso.group(1).strip()
    if _GUARDAR.search(m):
        return "guardar", None
    if _LO_QUE_VEO.search(m):
        return "iniciar", _fuentes(m) or ["pantalla"]
    if _EN_VIVO.search(m) and _VERBO.search(m) and _fuentes(m):
        return "iniciar", _fuentes(m)
    return None


# --- Percepción local: lógica pura, probada con fotogramas falsos ---

def miniatura(imagen):
    # Gris y pequeña: comparar dos de estas cuesta microsegundos.
    import numpy as np
    return np.asarray(imagen.convert("L").resize((LADO_LOCAL, LADO_LOCAL)), dtype=np.float32)


def diferencia(a, b):
    # Diferencia media entre dos miniaturas, de 0 (iguales) a 1. Sin referencia, 1.
    if a is None or b is None:
        return 1.0
    return float(abs(a - b).mean() / 255.0)


def mano_levantada(puntos):
    # puntos: landmarks de pose de MediaPipe (y crece hacia abajo). Una muñeca
    # (15, 16) por encima de su hombro (11, 12) = mano levantada.
    if not puntos or len(puntos) < 17:
        return False
    return puntos[15].y < puntos[11].y or puntos[16].y < puntos[12].y


def debe_mirar(ahora, sesion, intervalo=None):
    # ¿Toca mirar con Gemini? Solo con alertas de David, nunca en pausa de
    # cuota, nunca más seguido que MIN_ENTRE_MIRADAS; y entonces si la
    # percepción local vio un cambio o pasó el intervalo de muestreo.
    if not sesion.alertas or ahora < sesion.pausa_hasta:
        return False
    desde = ahora - sesion.ultimo_envio
    if desde < MIN_ENTRE_MIRADAS:
        return False
    return sesion.percepcion["cambio"] >= UMBRAL_CAMBIO or desde >= (intervalo or muestreo())


def paso(sesion, imagen, ahora, pose=None, percibir=None):
    # Un fotograma: percepción local y, si toca, una mirada a la nube por las
    # alertas. percibir(imagen, ahora) -> {"pose", "manos", "rostro"} con los
    # landmarks de MediaPipe (pose(imagen, ahora) -> solo la pose, o None si
    # no hay MediaPipe). Devuelve los avisos que generó este paso.
    actual = miniatura(imagen)
    if sesion.n_captura == 0:
        # Sin hilo de captura (pruebas) el paso trae el fotograma; con él, no se
        # pisa: el de captura ya va por uno más nuevo y la vista no retrocede.
        sesion.fotograma = imagen
    sesion.medidor_percepcion.marcar(ahora)
    sesion.percepcion["movimiento"] = diferencia(sesion.anterior, actual)
    sesion.percepcion["cambio"] = diferencia(sesion.referencia, actual)
    sesion.anterior = actual
    marcas = percibir(imagen, ahora) if percibir else (
        {"pose": pose(imagen, ahora)} if pose else {})
    if percibir or pose:
        sesion.percepcion["presente"] = bool(marcas.get("pose") or marcas.get("rostro"))
        sesion.percepcion["mano_levantada"] = mano_levantada(marcas.get("pose"))
        sesion.marcas_ant, sesion.t_ant = sesion.marcas, sesion.t_marcas
        sesion.marcas, sesion.t_marcas = marcas, ahora
    sesion.n += 1
    if not debe_mirar(ahora, sesion):
        return []
    sesion.ultimo_envio, sesion.referencia = ahora, actual
    return _comprobar_alertas(sesion, imagen, ahora)


def _comprobar_alertas(sesion, imagen, ahora):
    avisos = []
    for condicion in list(sesion.alertas):
        pregunta = (f"David pidió que le avises si pasa esto: «{condicion}». Mira la imagen y "
                    "responde en la primera línea solo SI o NO. Si es SI, en la segunda línea "
                    "di en una frase qué ves.")
        try:
            respuesta = ojos._describir(imagen, pregunta)
        except WebError as e:
            return avisos + [_pausar_nube(sesion, e, ahora)]
        sesion.ultima_mirada = (time.strftime("%H:%M:%S"), respuesta)
        lineas = [x.strip() for x in respuesta.splitlines() if x.strip()]
        if lineas and memoria._plano(lineas[0]).startswith("si"):
            sesion.alertas.remove(condicion)  # una vez: avisar sin parar sería ruido
            detalle = " ".join(lineas[1:]) or condicion
            avisos.append(f"Ojo, David ({NOMBRE[sesion.fuente]}): {detalle}")
    return avisos


def _pausar_nube(sesion, error, ahora):
    # Cuota o red: la percepción local sigue; la nube espera. Se dice, una vez.
    texto = str(error)
    if "429" in texto and "PerDay" in texto:
        sesion.pausa_hasta, motivo = float("inf"), "Gemini agotó la cuota diaria"
    elif "429" in texto:
        sesion.pausa_hasta, motivo = ahora + PAUSA_MINUTO, "Gemini cortó por cuota (límite por minuto)"
    else:
        sesion.pausa_hasta, motivo = ahora + PAUSA_SIN_RED, "Gemini no responde"
    sesion.motivo_pausa = motivo
    if "cuota" in motivo:
        import eventos  # Fase 28: la regla «la cuota» lo oye
        eventos.emitir("cuota", motivo)
    return (f"{motivo}: sigo percibiendo la {NOMBRE[sesion.fuente]} en local (si estás, si "
            "algo se mueve), pero no entiendo lo que veo hasta que vuelva. No voy a fingir que lo veo.")


# --- Fuentes reales (las pruebas las sustituyen) ---

class _Camara:
    def __init__(self):
        import cv2
        self.cv2 = cv2
        self.cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
        if not self.cap.isOpened():
            self.cap.release()
            raise OSError("no hay cámara disponible o la está usando otra app")

    def leer(self):
        from PIL import Image
        ok, fotograma = self.cap.read()
        if not ok:
            raise OSError("la cámara dejó de entregar imagen")
        return Image.fromarray(self.cv2.cvtColor(fotograma, self.cv2.COLOR_BGR2RGB))

    def cerrar(self):
        self.cap.release()


class _Pantalla:
    def leer(self):
        return ojos.capturar_pantalla()

    def cerrar(self):
        pass


def abrir(fuente):
    # La cámara se abre aquí (no en el hilo) para decir enseguida si falla.
    return _Camara() if fuente == "camara" else _Pantalla()


def _modelo(clave):
    nombre, url = MODELOS[clave]
    ruta = os.path.join(CARPETA_MODELOS, nombre)
    if not os.path.exists(ruta):
        os.makedirs(CARPETA_MODELOS, exist_ok=True)
        urllib.request.urlretrieve(url, ruta)  # una sola vez
    return ruta


def _percepcion_local():
    # MediaPipe en modo VIDEO: pose, manos y rostro. Devuelve percibir(imagen,
    # ahora) -> {"pose": puntos|None, "manos": [puntos...], "rostro": [puntos...]},
    # o None si no hay MediaPipe (la percepción se queda en movimiento y se dice).
    # Un modelo que no carga se omite; los otros siguen.
    try:
        os.environ.setdefault("GLOG_minloglevel", "2")
        import mediapipe as mp
        import numpy as np
    except Exception:
        return None
    v, base, modo = mp.tasks.vision, mp.tasks.BaseOptions, mp.tasks.vision.RunningMode.VIDEO
    fabricas = {
        "pose": lambda r: v.PoseLandmarker.create_from_options(v.PoseLandmarkerOptions(
            base_options=base(model_asset_path=r), running_mode=modo, num_poses=1)),
        "manos": lambda r: v.HandLandmarker.create_from_options(v.HandLandmarkerOptions(
            base_options=base(model_asset_path=r), running_mode=modo, num_hands=2)),
        "rostro": lambda r: v.FaceLandmarker.create_from_options(v.FaceLandmarkerOptions(
            base_options=base(model_asset_path=r), running_mode=modo, num_faces=1)),
    }
    detectores = {}
    for clave, fabrica in fabricas.items():
        try:
            detectores[clave] = fabrica(_modelo(clave))
        except Exception:
            pass
    if not detectores:
        return None

    def percibir(imagen, ahora):
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(imagen.convert("RGB")))
        t = int(ahora * 1000)
        marcas = {}
        if "pose" in detectores:
            r = detectores["pose"].detect_for_video(mp_img, t)
            marcas["pose"] = r.pose_landmarks[0] if r.pose_landmarks else None
        if "manos" in detectores:
            marcas["manos"] = list(detectores["manos"].detect_for_video(mp_img, t).hand_landmarks)
        if "rostro" in detectores:
            marcas["rostro"] = list(detectores["rostro"].detect_for_video(mp_img, t).face_landmarks)
        return marcas
    percibir.cerrar = lambda: [d.close() for d in detectores.values()]
    return percibir


# --- HUD: los landmarks dibujados sobre lo que ve (solo local, nunca se sube) ---

def que_dibujar(fuente, marcas):
    # Capas del HUD según la sesión: en pantalla, la captura tal cual (nada);
    # en cámara, las capas que MediaPipe encontró en este fotograma. Pura.
    if fuente != "camara" or not marcas:
        return []
    return [c for c in ("pose", "manos", "rostro") if marcas.get(c)]


def _conexiones():
    import mediapipe as mp
    v = mp.tasks.vision
    return {"pose": v.PoseLandmarksConnections.POSE_LANDMARKS,
            "manos": v.HandLandmarksConnections.HAND_CONNECTIONS,
            "rostro": v.FaceLandmarksConnections.FACE_LANDMARKS_CONTOURS}


HUD_COLOR = {"pose": diseno.BLANCO, "manos": diseno.ROJO_VIVO, "rostro": diseno.PLATA}


def dibujar_hud(fuente, imagen, marcas, tam):
    # La imagen ajustada a tam (ancho, alto) con los landmarks encima, estilo
    # HUD de OBSIDIAN: blanco la pose, rojo las manos, plata el rostro.
    from PIL import Image, ImageDraw
    # Un solo resize por fotograma, bilineal (thumbnail costaba 2,8 ms; esto
    # ~1,5), y los landmarks se dibujan una vez sobre la imagen ya ajustada.
    escala = min(tam[0] / imagen.width, tam[1] / imagen.height)
    vista = imagen.convert("RGB").resize((max(1, round(imagen.width * escala)),
                                          max(1, round(imagen.height * escala))), Image.BILINEAR)
    capas = que_dibujar(fuente, marcas)
    if not capas:
        return vista
    w, h = vista.size
    lapiz = ImageDraw.Draw(vista)
    try:
        conexiones = _conexiones()
    except ImportError:
        conexiones = {}  # sin MediaPipe no hay líneas: solo los puntos
    for capa in capas:
        grupos = [marcas[capa]] if capa == "pose" else marcas[capa]
        color, grosor = HUD_COLOR[capa], 1 if capa == "rostro" else 2
        for puntos in grupos:
            xy = [(p.x * w, p.y * h) for p in puntos]
            for c in conexiones.get(capa, ()):
                if c.start < len(xy) and c.end < len(xy):
                    lapiz.line([xy[c.start], xy[c.end]], fill=color, width=grosor)
            if capa != "rostro" or not conexiones:
                for x, y in xy:
                    lapiz.ellipse([x - 2, y - 2, x + 2, y + 2], outline=color)
    return vista


def contenido_vista(mostrar, ahora=None):
    # Qué enseña la vista en vivo del chat: None (sin sesión o desactivada) o
    # (fuente, imagen, marcas): el fotograma MÁS RECIENTE de la captura con los
    # landmarks interpolados a este instante. Con las dos sesiones, la cámara
    # (es la que lleva HUD). Pura sobre el estado de las sesiones.
    if not mostrar:
        return None
    ahora = time.monotonic() if ahora is None else ahora
    for fuente in FUENTES:
        s = sesiones.get(fuente)
        if s is not None and s.fotograma is not None:
            return fuente, s.fotograma, interpolar(s.marcas_ant, s.marcas, s.t_ant, s.t_marcas, ahora)
    return None


def marcar_vista(fuente):
    # La cara avisa de cada cuadro que pinta: así se miden los fps de la vista.
    s = sesiones.get(fuente)
    if s is not None:
        s.medidor_vista.marcar(time.monotonic())


def _bucle(sesion):
    # Hilo de CAPTURA: lee al ritmo de la fuente (hasta fps_captura) y solo
    # espera lo que sobra del intervalo. Antes leía, corría los modelos y
    # además esperaba 1/8 s fijo: 6,6 fps reales con una cámara de 30.
    intervalo = 1.0 / fps_captura(sesion.fuente)
    try:
        while not sesion.parada.is_set():
            inicio = time.monotonic()
            try:
                imagen = sesion.lector.leer()
            except Exception as e:
                if not sesion.parada.is_set():
                    parar([sesion.fuente])
                    al_avisar(f"Dejé de ver la {NOMBRE[sesion.fuente]}: {e}")
                return
            sesion.fotograma, sesion.n_captura = imagen, sesion.n_captura + 1
            sesion.medidor_captura.marcar(time.monotonic())
            sesion.parada.wait(max(0.0, intervalo - (time.monotonic() - inicio)))
    finally:
        sesion.lector.cerrar()  # la cámara se suelta en cuanto se para


def _bucle_percepcion(sesion):
    # Hilo de PERCEPCIÓN: modelos, movimiento y alertas sobre el último
    # fotograma, a su ritmo (FPS_PERCEPCION). Nunca frena a la imagen.
    percibir = _percepcion_local() if sesion.fuente == "camara" else None
    sesion.sin_pose = sesion.fuente == "camara" and percibir is None
    intervalo = 1.0 / FPS_PERCEPCION[sesion.fuente]
    try:
        while not sesion.parada.is_set():
            inicio = time.monotonic()
            imagen = sesion.fotograma
            if imagen is not None and imagen is not sesion.ultima_percibida:
                sesion.ultima_percibida = imagen
                for aviso in paso(sesion, imagen, inicio, percibir=percibir):
                    al_avisar(aviso)
            sesion.parada.wait(max(0.005, intervalo - (time.monotonic() - inicio)))
    finally:
        if percibir is not None:
            percibir.cerrar()


def _lanzar(sesion):
    for bucle in (_bucle, _bucle_percepcion):
        threading.Thread(target=bucle, args=(sesion,), daemon=True).start()


# --- Sesiones: arrancar, parar, consultar ---

def activa(fuente):
    return fuente in sesiones


def activas():
    return [f for f in FUENTES if f in sesiones]


def transcurrido(fuente, ahora=None):
    # "MM:SS" desde que empezó la sesión (lo que muestra el indicador).
    s = sesiones.get(fuente)
    if s is None:
        return ""
    seg = int((ahora if ahora is not None else time.monotonic()) - s.inicio)
    return f"{seg // 60:02d}:{seg % 60:02d}"


def sin_nube():
    # Motivo por el que en vivo solo se percibe en local, o "" si Gemini puede mirar.
    if os.environ.get("CASPER_LLM", "").strip().lower() == "ollama":
        return "el cerebro está en Ollama, que no ve"
    if not os.environ.get("GEMINI_API_KEY"):
        return "falta GEMINI_API_KEY"
    return ""


def iniciar(fuentes):
    partes, errores = [], []
    for fuente in fuentes:
        if fuente in sesiones:
            partes.append(f"ya estaba mirando la {NOMBRE[fuente]}")
            continue
        if ojos.bloqueado[fuente]:
            errores.append(f"la {NOMBRE[fuente]} está bloqueada desde la cara")
            continue
        try:
            lector = abrir(fuente)
        except Exception as e:
            errores.append(f"no pude abrir la {NOMBRE[fuente]}: {e}")
            continue
        sesion = Sesion(fuente, lector, time.monotonic())
        sesion.registro = memoria.inicio_sesion_vivo(fuente)
        with _cerrojo:
            sesiones[fuente] = sesion
        _lanzar(sesion)
        partes.append(f"mirando la {NOMBRE[fuente]} en vivo")
    if not partes:
        return "No empecé a mirar: " + "; ".join(errores) + "."
    texto = (" y ".join(partes).capitalize() + ". " + " y ".join(
        INDICADOR[f] for f in activas()) + " queda en rojo mientras miro; «deja de mirar» o un "
             "clic en el indicador lo para al instante. No guardo nada salvo que digas «guarda "
             "esto». Pregúntame lo que quieras sobre lo que veo.")
    if errores:
        texto += " Pero " + "; ".join(errores) + "."
    motivo = sin_nube()
    if motivo:
        texto += (f" Ojo: {motivo}, así que solo percibo en local (si estás, si algo se mueve "
                  "o cambia); no entiendo lo que veo.")
    return texto


def parar(fuentes=None):
    # Parada inmediata: la sesión sale del estado YA (indicador apagado) y el
    # hilo suelta la cámara en su siguiente vuelta (< 1/8 s).
    paradas = []
    with _cerrojo:
        for fuente in [f for f in (fuentes or FUENTES) if f in sesiones]:
            sesion = sesiones.pop(fuente)
            sesion.parada.set()
            memoria.fin_sesion_vivo(sesion.registro)
            seg = int(time.monotonic() - sesion.inicio)
            paradas.append(f"la {NOMBRE[fuente]} ({seg // 60} min {seg % 60:02d} s)")
    if not paradas:
        return "No estaba mirando nada."
    return "Dejo de mirar " + " y ".join(paradas) + ". No guardé nada."


def fotograma(fuente):
    # El último fotograma de la sesión, para responder una pregunta (ojos._ver).
    s = sesiones.get(fuente)
    if s is None or s.fotograma is None:
        raise OSError(f"aún no tengo ningún fotograma de la {NOMBRE[fuente]}")
    return s.fotograma


def anotar_mirada(fuente, texto):
    s = sesiones.get(fuente)
    if s is not None:
        s.ultima_mirada = (time.strftime("%H:%M:%S"), texto)


def avisar_si(condicion):
    motivo = sin_nube()
    if motivo:
        return (f"Para avisarte de eso tendría que entender la imagen y {motivo}. "
                "En local solo noto si estás, si te mueves o si cambia la pantalla.")
    for fuente in activas():
        sesiones[fuente].alertas.append(condicion)
    return (f"Te aviso si {condicion}. Miro con Gemini solo cuando algo cambia en local (y "
            f"como mucho cada {int(MIN_ENTRE_MIRADAS)} s), más una mirada de control cada "
            f"{int(muestreo())} s. «Deja de avisarme» lo quita.")


def quitar_avisos():
    n = sum(len(s.alertas) for s in sesiones.values())
    for s in sesiones.values():
        s.alertas.clear()
    return "Ya no vigilo nada." if n else "No tenía ningún aviso pendiente."


def guardar_fotograma():
    # Solo cuando David lo pide: el último fotograma de cada sesión, a capturas/.
    rutas = []
    for fuente in activas():
        try:
            rutas.append(ojos._guardar(fotograma(fuente), fuente))
        except OSError:
            pass
    if not rutas:
        return "Aún no tengo ningún fotograma que guardar."
    return "Guardado: " + "; ".join(rutas)


def describir_percepcion(fuente):
    # Lo que la percepción local sabe ahora, en una línea (para el prompt y la cara).
    s = sesiones.get(fuente)
    if s is None:
        return ""
    p = s.percepcion
    partes = []
    if fuente == "camara":
        if s.sin_pose:
            partes.append("sin MediaPipe: solo noto movimiento")
        elif p["presente"] is not None:
            partes.append("hay una persona" if p["presente"] else "no veo a nadie")
            if p["mano_levantada"]:
                partes.append("mano levantada")
        partes.append("movimiento" if p["movimiento"] >= UMBRAL_MOVIMIENTO else "quieto")
    else:
        partes.append("la pantalla cambia" if p["movimiento"] >= UMBRAL_MOVIMIENTO
                      else "pantalla estable")
    if s.motivo_pausa and time.monotonic() < s.pausa_hasta:
        partes.append(f"nube en pausa: {s.motivo_pausa}")
    return ", ".join(partes)


def estado_panel():
    # Panel CONTEXTO de la cara: qué ve, desde cuándo, último fotograma analizado.
    bloques = []
    for f in activas():
        s = sesiones[f]
        mirada = (f"{s.ultima_mirada[0]}  {s.ultima_mirada[1][:140]}" if s.ultima_mirada
                  else "ninguno aún (solo percepción local)")
        ahora = time.monotonic()
        fps = nota_fps(f, fps_captura(f), s.medidor_captura.fps(ahora),
                       s.medidor_percepcion.fps(ahora), s.medidor_vista.fps(ahora))
        bloques.append(f"{NOMBRE[f].upper()}  desde {s.desde} ({transcurrido(f)})\n"
                       f"fps     {fps}\n"
                       f"local   {describir_percepcion(f)}\n"
                       f"último análisis  {mirada}"
                       + (f"\navisos  {'; '.join(s.alertas)}" if s.alertas else ""))
    return "\n\n".join(bloques)


def nota_prompt():
    # Para el prompt PRIVADO del bucle (nunca el de Nemotron): qué está viendo.
    if not activas():
        return ""
    lineas = [f"{NOMBRE[f].upper()} desde hace {transcurrido(f)} (percepción local: "
              f"{describir_percepcion(f)})" for f in activas()]
    return ("\nSesión en vivo activa: " + "; ".join(lineas) + ". David te dio permiso mientras "
            "dure: para responder sobre lo que se ve AHORA usa ver_camara o ver_pantalla, que "
            "miran el último fotograma de la sesión. Si la nube está en pausa, dilo y no "
            "inventes lo que ves.")


def listar_sesiones():
    filas = memoria.sesiones_vivo()
    if not filas:
        return "No he mirado en vivo ninguna vez."
    return "Cuándo estuve mirando en vivo:\n" + "\n".join(
        f"- {NOMBRE[f]}: {ini} → {fin or 'ahora'}" for f, ini, fin in filas)
