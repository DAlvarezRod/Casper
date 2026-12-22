# Avatar de Casper: las cuatro formas (assets/casper-*.png).
#
# Las cuatro son el mismo Casper según lo que está haciendo, no skins:
# - CORE: la habitual (conversación, asistencia, tareas del día).
# - INDUSTRIAL: programa o ejecuta procesos complejos (muchas herramientas).
# - ENCUBIERTO: investiga o lee información (investigar, correo, documentos).
# - SINTÉTICO: razonamiento complejo (escala a otro modelo, o turno largo).
#
# Tkinter no hace morph 3D. Lo que sí se puede, con PIL y honesto:
# crossfade entre formas con una leve contracción de escala (las placas
# "se recolocan"), brillo de ojos según el estado (reposo, escuchando,
# pensando, hablando), parpadeo, y la inclinación de cabeza del gesto de
# "mirada fija". Todo lo que decide algo es puro y está en tests/test_avatar.py.
import math
import os
import re

import diseno

FORMAS = ("core", "industrial", "encubierto", "sintetico")
CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")

# Herramientas que son "leer o investigar información".
INVESTIGA = frozenset({"investigar", "wikipedia", "correo_bandeja", "correo_buscar",
                       "correo_leer", "drive_buscar", "drive_leer", "github_archivo",
                       "ver_pantalla", "boveda_buscar"})
# Herramientas que son "programar o ejecutar": con una basta.
PROGRAMA = frozenset({"ejecutar_python", "repo_rama", "repo_revisar", "documento_crear",
                      "documento_sobrescribir"})
# Fase 24: controlar la computadora (ratón, teclado, controles, Terra) es INDUSTRIAL
# desde el primer uso; una sesión de Terra larga escala a SINTÉTICO como cualquier turno.
CONTROL = frozenset({"ui_leer", "raton_clic", "teclado_escribir", "tecla_combo", "control_pantalla"})
MUCHAS_HERRAMIENTAS = 3  # desde aquí el turno es un proceso, no una consulta
TURNO_LARGO = 15.0       # s pensando con pocas herramientas: razonamiento profundo


def forma_para(herramientas, modelos, segundos):
    # herramientas: nombres usados en el turno (en orden). modelos: qué
    # modelo respondió cada paso (agente). segundos: lo que lleva el turno.
    escalo = len(set(modelos)) > 1  # Pro o Nemotron entraron a mitad del turno
    if escalo or (segundos >= TURNO_LARGO and len(herramientas) <= 1):
        return "sintetico"
    if any(h in CONTROL for h in herramientas):
        return "industrial"
    if any(h in INVESTIGA for h in herramientas):
        return "encubierto"
    if len(herramientas) >= MUCHAS_HERRAMIENTAS or any(h in PROGRAMA for h in herramientas):
        return "industrial"
    return "core"


# --- Forma manual (OBSIDIAN): «entra en modo sintético» cambia la cara ---
# None = automática (forma_para decide). La pone main.process_message y la
# leen la cara (para dibujar) y el agente (para que Casper sepa cómo está).
forma_manual = {"forma": None}
NOMBRES = {"core": "CORE", "industrial": "INDUSTRIAL", "encubierto": "ENCUBIERTO",
           "sintetico": "SINTÉTICO"}
_FORMA = r"(core|industrial|encubierto|sintetico)"
# Con verbo, «modo»/«forma» es opcional («vuelve a core»); sin verbo, obligatorio
# («modo industrial»), para que «core» suelto o «explicame...» no cambien la cara.
_VERBO = (r"(?:entra|pasa|cambia|ponte|activa|usa|vuelve|regresa)"
          r"(?: a| en| al)? (?:el |la |tu )?(?:(?:modo|forma) )?")
_PIDE_FORMA = re.compile(r"^(?:casper,? )?(?:" + _VERBO + r"|(?:modo|forma) )" + _FORMA + r"\b")
_PIDE_AUTO = re.compile(r"^(?:casper,? )?(?:" + _VERBO + r"|(?:el |la )?(?:modo|forma) )"
                        r"automatic[oa]\b")


def pedir_forma(mensaje):
    # mensaje normalizado (minúsculas, sin tildes). Devuelve la forma pedida,
    # "auto" o None si el mensaje no pide cambiar de forma. Pura.
    m = (mensaje or "").strip()
    if _PIDE_AUTO.search(m):
        return "auto"
    encontrada = _PIDE_FORMA.search(m)
    return encontrada.group(1) if encontrada else None


def forma_visible(automatica):
    # La manual manda hasta que David pida otra o vuelva a automático.
    return forma_manual["forma"] or automatica


# --- Máquina de estados del avatar (OBSIDIAN) ---
# Cada estado nace de un evento real de Casper (lo emite la cara): nada se
# enciende para aparentar actividad.
#   reposo (IDLE)           arranque, fin de turno
#   escuchando (LISTENING)  el micrófono graba
#   pensando (THINKING)     el turno empezó y el modelo piensa
#   analizando (ANALYZING)  corre una herramienta de leer/investigar
#   ejecutando (EXECUTING)  corre cualquier otra herramienta
#   hablando (SPEAKING)     la voz suena (los ojos siguen cada palabra)
#   satisfecho (SATISFIED)  turno con herramientas que salió bien (breve)
#   sarcasmo (SARCASM)      la mirada fija (marca ⟨mirada⟩ o un error, rara vez)
#   confuso (CONFUSED)      el despachador no entendió el mensaje
#   alerta (ALERT)          hay una acción pendiente de «sí/no»
#   error (ERROR)           la respuesta es un error (breve)
#   dormido (SLEEP)         5 min sin actividad
#   desconectado (OFFLINE)  el bucle está en pausa por falta de red
ESTADOS = ("reposo", "escuchando", "pensando", "analizando", "ejecutando", "hablando",
           "satisfecho", "sarcasmo", "confuso", "alerta", "error", "dormido", "desconectado")
ETIQUETAS = {"reposo": "IDLE", "escuchando": "LISTENING", "pensando": "THINKING",
             "analizando": "ANALYZING", "ejecutando": "EXECUTING", "hablando": "SPEAKING",
             "satisfecho": "SATISFIED", "sarcasmo": "SARCASM", "confuso": "CONFUSED",
             "alerta": "ALERT", "error": "ERROR", "dormido": "SLEEP", "desconectado": "OFFLINE"}

_EVENTOS = {
    "arranque": "reposo", "listo": "reposo", "expira": "reposo",
    "escuchar": "escuchando", "turno": "pensando",
    "herramienta_lee": "analizando", "herramienta": "ejecutando",
    "hablar": "hablando", "respuesta_ok": "satisfecho",
    "mirada": "sarcasmo", "desconocido": "confuso", "confirmacion": "alerta",
    "error": "error", "sin_red": "desconectado",
}
# Estados que duran un momento y vuelven solos a reposo (segundos).
TRANSITORIOS = {"satisfecho": 1.2, "error": 0.9, "confuso": 2.0}
INACTIVIDAD = 300.0  # s en reposo antes de dormirse


def siguiente_estado(estado, evento):
    # Pura. Eventos con condición: dormirse solo desde reposo; despertar o
    # recuperar la red solo sacan de su propio estado.
    if evento == "inactivo":
        return "dormido" if estado == "reposo" else estado
    if evento == "despertar":
        return "reposo" if estado == "dormido" else estado
    if evento == "red":
        return "reposo" if estado == "desconectado" else estado
    if evento == "expira":
        return "reposo" if estado in TRANSITORIOS else estado
    if evento not in _EVENTOS:
        raise ValueError(f"evento desconocido: {evento}")
    return _EVENTOS[evento]


def evento_de_herramienta(nombre):
    return "herramienta_lee" if nombre in INVESTIGA else "herramienta"


# Ojos por estado: (color, base, amplitud, periodo en s). Blanco frío es la
# actividad; el rojo solo para alerta y error. Sin boca: los ojos lo dicen todo.
_BLANCO, _ROJO, _ACERO = diseno.BLANCO, diseno.ROJO_VIVO, diseno.ACERO
OJOS = {
    "reposo":       (_BLANCO, 0.25, 0.10, 4.0),
    "escuchando":   (_BLANCO, 0.75, 0.12, 1.2),
    "pensando":     (_BLANCO, 0.50, 0.30, 0.7),
    "analizando":   (_BLANCO, 0.65, 0.20, 0.4),
    "ejecutando":   (_BLANCO, 0.60, 0.25, 0.3),
    "hablando":     (_BLANCO, 0.45, 0.10, 0.5),  # + el pulso de cada palabra
    "satisfecho":   (_BLANCO, 0.85, 0.10, 1.5),
    "sarcasmo":     (_BLANCO, 0.80, 0.00, 1.0),
    "confuso":      (_BLANCO, 0.45, 0.35, 0.25),
    "alerta":       (_ROJO, 0.70, 0.30, 0.8),
    "error":        (_ROJO, 0.80, 0.20, 0.15),
    "dormido":      (_BLANCO, 0.06, 0.04, 6.0),
    "desconectado": (_ACERO, 0.00, 0.00, 1.0),
}
# Gesto de cabeza y ojo por estado: (grados, apertura del ojo derecho, efecto).
GESTOS = {
    "sarcasmo": (0.0, 0.35, None),     # la inclinación la pone la mirada fija
    "confuso": (-7.0, 0.7, None),
    "analizando": (0.0, 1.0, "escaneo"),
    "pensando": (0.0, 1.0, "placas"),
    "error": (0.0, 1.0, "glitch"),
    "desconectado": (0.0, 1.0, "apagado"),
    "dormido": (2.5, 0.6, None),
}


def gesto(estado):
    return GESTOS.get(estado, (0.0, 1.0, None))


def brillo_ojos(estado, t, pulso=0.0):
    # 0..1. pulso (0..1) es la palabra que suena ahora mismo al hablar.
    _, base, amp, periodo = OJOS[estado]
    onda = math.sin(2 * math.pi * t / periodo)
    return max(0.0, min(1.0, base + amp * onda + 0.5 * pulso))


TRANSICION = 0.6  # s del crossfade entre formas
ENCOGE = 0.06     # cuánto se contrae a mitad del cambio


def escala_transicion(f):
    # 1 -> 1-ENCOGE -> 1 a lo largo del crossfade (f de 0 a 1).
    return 1 - ENCOGE * math.sin(math.pi * min(1.0, max(0.0, f)))


# Gesto: se queda mirando fijo y ladea la cabeza antes de responder.
MIRADA_FIJA = 2.0         # s quieto, sin parpadear, ojos encendidos
MIRADA_INCLINA = 0.4      # s que tarda en ladear la cabeza
MIRADA_TOTAL = MIRADA_FIJA + MIRADA_INCLINA + 0.4
INCLINACION = 9.0         # grados
MIRADA_CADA = 180.0       # s mínimos entre dos miradas: raro, no en cada turno
MIRADA_PROB_ERROR = 0.25  # tras un error, solo a veces


def mirada_toca(pidio_gesto, fue_error, ahora, ultima, azar):
    # pidio_gesto: el modelo marcó la petición como absurda (⟨mirada⟩).
    # azar: un número en [0, 1) que pone quien llama (random.random()).
    if ultima is not None and ahora - ultima < MIRADA_CADA:
        return False
    return pidio_gesto or (fue_error and azar < MIRADA_PROB_ERROR)


def inclinacion(t):
    # Grados de la cabeza t segundos después de empezar la mirada.
    if t < MIRADA_FIJA:
        return 0.0
    x = min(1.0, (t - MIRADA_FIJA) / MIRADA_INCLINA)
    return INCLINACION * (3 * x * x - 2 * x ** 3)  # smoothstep: sin tirón


def es_error(respuesta):
    r = (respuesta or "").lstrip()
    return r.startswith(("ERROR", "Error:", "No pude", "No entendí")) or "no funcionó" in r


# --- Render (PIL). Cara lo convierte a PhotoImage. ---
# Lo que tkinter no tiene (3D, reflejos, máscaras con alfa) se aproxima con
# capas de imagen: los ojos son una máscara sacada de la propia lámina, el
# halo es esa máscara difuminada y teñida, y los efectos (escaneo, placas,
# glitch) desplazan o iluminan franjas de la imagen. Ninguno finge un 3D.

def _franjas(img, fondo, semilla, n, dx_max, alto_max):
    # Desplaza n franjas horizontales: glitch (fuerte) o placas (sutil).
    import random
    from PIL import Image
    rng = random.Random(semilla)
    w, h = img.size
    salida = img.copy()
    for _ in range(n):
        y = rng.randrange(0, max(1, h - alto_max))
        alto = rng.randint(2, alto_max)
        dx = rng.choice((-1, 1)) * rng.randint(1, dx_max)
        franja = img.crop((0, y, w, y + alto))
        hueco = Image.new("RGB", (w, alto), fondo)
        hueco.paste(franja, (dx, 0))
        salida.paste(hueco, (0, y))
    return salida


class Avatar:
    def __init__(self, alto=190, fondo=diseno.NEGRO, carpeta=CARPETA):
        from PIL import Image, ImageChops, ImageFilter
        self.fondo = fondo
        self.capas = {}
        self.ojos, self.halo = {}, {}  # máscaras completas (compatibilidad y tests)
        for forma in FORMAS:
            img = Image.open(os.path.join(carpeta, f"casper-{forma}.png")).convert("RGB")
            img = img.resize((round(img.width * alto / img.height), alto), Image.LANCZOS)
            # El negro de la lámina pasa al fondo de la app (aclarar: el metal no cambia).
            img = ImageChops.lighter(img, Image.new("RGB", img.size, fondo))
            gris = img.convert("L")
            # Los ojos son lo único casi blanco de cada forma: esa es la máscara.
            ojos = gris.point(lambda v: 255 if v > 215 else 0)
            w = img.width
            izq = ojos.copy()
            izq.paste(0, (w // 2, 0, w, img.height))
            der = ImageChops.subtract(ojos, izq)
            radio = alto / 28
            cara = gris.point(lambda v: 255 if v > 24 else 0)  # dónde hay metal
            self.capas[forma] = {
                "img": img, "ojo_i": izq, "ojo_d": der, "cara": cara,
                "halo_i": izq.filter(ImageFilter.GaussianBlur(radio)),
                "halo_d": der.filter(ImageFilter.GaussianBlur(radio))}
            self.ojos[forma] = ojos
            self.halo[forma] = ojos.filter(ImageFilter.GaussianBlur(radio))
        self.tam = self.capas["core"]["img"].size

    def _mezcla(self, desde, hacia, f):
        from PIL import Image
        if desde == hacia or f >= 1:
            return self.capas[hacia]
        a, b = self.capas[desde], self.capas[hacia]
        return {k: Image.blend(a[k], b[k], f) for k in a}

    def cuadro(self, desde, hacia, f, estado, t, apertura=1.0, angulo=0.0, brillo=None,
               pulso=0.0, ojo_der=None):
        from PIL import Image, ImageChops, ImageEnhance
        f = min(1.0, max(0.0, f))
        c = self._mezcla(desde, hacia, f)
        img = c["img"]
        color = OJOS[estado][0]
        k = brillo_ojos(estado, t, pulso) if brillo is None else brillo
        giro, der, efecto = gesto(estado)
        der = der if ojo_der is None else ojo_der
        a_i, a_d = apertura, apertura * der
        if estado == "desconectado":
            a_i = a_d = 0.0  # ojos apagados: no está, y no se finge que está
        if a_i < 1 or a_d < 1:
            # Parpadeo y ojo entrecerrado: los ojos se apagan (no hay párpados).
            apagar = ImageChops.add(c["ojo_i"].point(lambda v: v * 0.9 * (1 - a_i)),
                                    c["ojo_d"].point(lambda v: v * 0.9 * (1 - a_d)))
            img = ImageChops.subtract(img, apagar.convert("RGB"))
        halo = ImageChops.add(c["halo_i"].point(lambda v: v * a_i),
                              c["halo_d"].point(lambda v: v * a_d))
        tinte = ImageChops.multiply(halo.convert("RGB"), Image.new("RGB", img.size, color))
        img = ImageChops.add(img, ImageEnhance.Brightness(tinte).enhance(2.4 * k))
        if efecto == "apagado":
            img = ImageEnhance.Brightness(img).enhance(0.55)
        elif efecto == "escaneo":
            # Una línea de luz recorre el metal de arriba abajo.
            w, h = img.size
            y = int((t % 1.4) / 1.4 * h)
            banda = Image.new("L", img.size, 0)
            banda.paste(90, (0, y, w, min(h, y + 3)))
            banda = ImageChops.multiply(banda, c["cara"])
            img = ImageChops.add(img, banda.convert("RGB"))
        elif efecto == "placas" and (t % 0.9) < 0.12:
            img = _franjas(img, self.fondo, int(t / 0.9), 2, 2, max(4, img.height // 25))
        elif efecto == "glitch":
            img = _franjas(img, self.fondo, int(t * 15), 4, max(3, img.width // 25),
                           max(4, img.height // 18))
        if hacia == "sintetico" and efecto != "glitch" and (t % 2.3) < 0.1:
            # SINTÉTICO: fragmentación controlada, breve y de vez en cuando.
            img = _franjas(img, self.fondo, int(t * 7), 2, max(2, img.width // 40), 6)
        s = escala_transicion(f) if desde != hacia else 1.0
        if s != 1.0:
            w, h = self.tam
            chico = img.resize((round(w * s), round(h * s)), Image.BILINEAR)
            img = Image.new("RGB", self.tam, self.fondo)
            img.paste(chico, ((w - chico.width) // 2, (h - chico.height) // 2))
        angulo = angulo + giro
        if angulo:
            img = img.rotate(angulo, resample=Image.BICUBIC, fillcolor=self.fondo)
        return img

    def ensamblar(self, forma, p):
        # Arranque: las placas llegan desde fuera, escalonadas, y luego los
        # ojos se encienden poco a poco. p va de 0 a 1.
        import random
        from PIL import Image, ImageChops
        c = self.capas[forma]
        if p >= 1:
            return self.cuadro(forma, forma, 1, "reposo", 0, brillo=OJOS["reposo"][1])
        w, h = self.tam
        sin_ojos = ImageChops.subtract(c["img"], ImageChops.add(c["ojo_i"], c["ojo_d"]).convert("RGB"))
        fondo = Image.new("RGB", self.tam, self.fondo)
        lienzo = fondo.copy()
        cols, filas = 5, 6
        rng = random.Random(7)  # siempre el mismo ensamblaje: es la firma de Casper
        piezas = [(x, y) for y in range(filas) for x in range(cols)]
        for n, (x, y) in enumerate(piezas):
            caja = (x * w // cols, y * h // filas, (x + 1) * w // cols, (y + 1) * h // filas)
            retraso = 0.55 * n / len(piezas)
            q = min(1.0, max(0.0, (p - retraso) / 0.35))
            q = 1 - (1 - q) ** 3  # frena al llegar
            if q <= 0:
                continue
            dx = rng.uniform(-0.6, 0.6) * w * (1 - q)
            dy = rng.uniform(-0.4, 0.4) * h * (1 - q)
            pieza = Image.blend(fondo.crop(caja), sin_ojos.crop(caja), q)
            lienzo.paste(pieza, (int(caja[0] + dx), int(caja[1] + dy)))
        encendido = max(0.0, (p - 0.75) / 0.25)
        if encendido:
            ojos = ImageChops.add(c["ojo_i"], c["ojo_d"]).point(lambda v: v * encendido)
            lienzo = ImageChops.add(lienzo, ojos.convert("RGB"))
        return lienzo
