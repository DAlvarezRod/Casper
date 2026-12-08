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

FORMAS = ("core", "industrial", "encubierto", "sintetico")
CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets")

# Herramientas que son "leer o investigar información".
INVESTIGA = frozenset({"investigar", "wikipedia", "correo_bandeja", "correo_buscar",
                       "correo_leer", "drive_buscar", "drive_leer", "github_archivo",
                       "ver_pantalla"})
MUCHAS_HERRAMIENTAS = 3  # desde aquí el turno es un proceso, no una consulta
TURNO_LARGO = 15.0       # s pensando con pocas herramientas: razonamiento profundo


def forma_para(herramientas, modelos, segundos):
    # herramientas: nombres usados en el turno (en orden). modelos: qué
    # modelo respondió cada paso (agente). segundos: lo que lleva el turno.
    escalo = len(set(modelos)) > 1  # Pro o Nemotron entraron a mitad del turno
    if escalo or (segundos >= TURNO_LARGO and len(herramientas) <= 1):
        return "sintetico"
    if any(h in INVESTIGA for h in herramientas):
        return "encubierto"
    if len(herramientas) >= MUCHAS_HERRAMIENTAS:
        return "industrial"
    return "core"


# --- Forma manual (OBSIDIAN): «entra en modo sintético» cambia la cara ---
# None = automática (forma_para decide). La pone main.process_message y la
# leen la cara (para dibujar) y el agente (para que Casper sepa cómo está).
forma_manual = {"forma": None}
NOMBRES = {"core": "CORE", "industrial": "INDUSTRIAL", "encubierto": "ENCUBIERTO",
           "sintetico": "SINTÉTICO"}
_FORMA = r"(core|industrial|encubierto|sintetico)"
_PIDE_FORMA = re.compile(r"^(?:casper,? )?(?:(?:entra|pasa|cambia|ponte|activa|usa|vuelve)"
                         r"(?: a| en| al)? (?:el |la |tu )?)?(?:modo|forma) " + _FORMA + r"\b")
_PIDE_AUTO = re.compile(r"^(?:casper,? )?(?:(?:vuelve|pasa|ponte|cambia)(?: a| en| al)? )?"
                        r"(?:el |la )?(?:modo|forma) automatic[oa]\b")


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


# Brillo de los ojos por estado: (color, base, amplitud, periodo en s).
OJOS = {
    "reposo":     ("#FFFFFF", 0.25, 0.10, 4.0),
    "escuchando": ("#5FE3E3", 0.70, 0.20, 0.9),
    "pensando":   ("#FFFFFF", 0.55, 0.35, 0.6),
    "hablando":   ("#FFC53D", 0.60, 0.30, 0.35),
}


def brillo_ojos(estado, t):
    # 0..1. Hablando suma dos senos para que no parezca un metrónomo.
    _, base, amp, periodo = OJOS[estado]
    onda = math.sin(2 * math.pi * t / periodo)
    if estado == "hablando":
        onda = 0.6 * onda + 0.4 * math.sin(2 * math.pi * t / (periodo * 2.7))
    return max(0.0, min(1.0, base + amp * onda))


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

class Avatar:
    def __init__(self, alto=190, fondo="#14161A", carpeta=CARPETA):
        from PIL import Image, ImageChops, ImageFilter
        self.fondo = fondo
        self.formas, self.ojos, self.halo = {}, {}, {}
        for forma in FORMAS:
            img = Image.open(os.path.join(carpeta, f"casper-{forma}.png")).convert("RGB")
            img = img.resize((round(img.width * alto / img.height), alto), Image.LANCZOS)
            # El negro de la lámina pasa al fondo de la app (aclarar: el metal no cambia).
            img = ImageChops.lighter(img, Image.new("RGB", img.size, fondo))
            # Los ojos son lo único casi blanco de cada forma: esa es la máscara.
            ojos = img.convert("L").point(lambda v: 255 if v > 215 else 0)
            self.formas[forma] = img
            self.ojos[forma] = ojos
            self.halo[forma] = ojos.filter(ImageFilter.GaussianBlur(alto / 28))
        self.tam = self.formas["core"].size

    def cuadro(self, desde, hacia, f, estado, t, apertura=1.0, angulo=0.0, brillo=None):
        from PIL import Image, ImageChops, ImageEnhance
        f = min(1.0, max(0.0, f))
        if desde == hacia or f >= 1:
            img, ojos, halo = self.formas[hacia], self.ojos[hacia], self.halo[hacia]
        else:
            img = Image.blend(self.formas[desde], self.formas[hacia], f)
            ojos = Image.blend(self.ojos[desde], self.ojos[hacia], f)
            halo = Image.blend(self.halo[desde], self.halo[hacia], f)
        color = OJOS[estado][0]
        k = brillo_ojos(estado, t) if brillo is None else brillo
        if apertura < 1:
            # Parpadeo: los ojos se apagan en vez de cerrarse (no hay párpados).
            apagar = ImageEnhance.Brightness(ojos.convert("RGB")).enhance(0.9 * (1 - apertura))
            img = ImageChops.subtract(img, apagar)
            k *= apertura
        tinte = ImageChops.multiply(halo.convert("RGB"), Image.new("RGB", img.size, color))
        img = ImageChops.add(img, ImageEnhance.Brightness(tinte).enhance(2.4 * k))
        s = escala_transicion(f) if desde != hacia else 1.0
        if s != 1.0:
            w, h = self.tam
            chico = img.resize((round(w * s), round(h * s)), Image.BILINEAR)
            img = Image.new("RGB", self.tam, self.fondo)
            img.paste(chico, ((w - chico.width) // 2, (h - chico.height) // 2))
        if angulo:
            img = img.rotate(angulo, resample=Image.BICUBIC, fillcolor=self.fondo)
        return img
