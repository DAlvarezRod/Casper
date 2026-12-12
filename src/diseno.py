# Sistema de diseño CASPER // OBSIDIAN — «Intelligence has a face».
#
# Todo lo visual de la cara sale de aquí: paleta, tipografías, tiempos de
# animación y medidas. Ningún color ni fuente se escribe a mano en cara.py.
#
# Dirección: dark minimalism, industrial, brutalista. Negros profundos,
# grafito y acero; el blanco frío es el color de la actividad; el rojo solo
# para alertas, errores y estados operativos concretos. Nada de saturados,
# degradados multicolor, neón ni botones redondeados de interfaz gaming.
import os

# --- Paleta ---
NEGRO = "#050505"        # fondo absoluto
CARBON = "#0C0C0C"       # paneles
GRAFITO = "#151515"      # superficies elevadas (entrada, mensajes de Casper)
METAL = "#252525"        # bordes, separadores, hover
ACERO = "#454545"        # texto apagado, iconos inactivos
PLATA = "#A6A6A6"        # texto secundario
BLANCO = "#EEEEEE"       # texto principal y actividad (ojos, indicadores encendidos)
ROJO = "#8B0000"         # alerta (fondo de avisos, acentos INDUSTRIAL)
ROJO_VIVO = "#E32636"    # actividad crítica: error, privacidad en uso, ALERT

PALETA = {"negro": NEGRO, "carbon": CARBON, "grafito": GRAFITO, "metal": METAL,
          "acero": ACERO, "plata": PLATA, "blanco": BLANCO, "rojo": ROJO, "rojo_vivo": ROJO_VIVO}
# Fase 23: no es un color de la paleta sino la "clave" que Windows vuelve
# transparente en el avatar flotante (-transparentcolor). Casi negro, para
# que el borde suavizado del rostro no deje halo de color.
TRANSPARENTE = "#010101"

# --- Tipografía ---
# rol -> (familia que se carga de assets/fonts, respaldo del sistema).
# Space Grotesk: títulos. IBM Plex Mono: lo técnico (modelo, registro).
# Inter: la conversación. Rajdhani: indicadores y estados.
CARPETA_FUENTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "fonts")
FUENTES = {
    "titulo": ("Space Grotesk", "Bahnschrift"),
    "tecnica": ("IBM Plex Mono", "Consolas"),
    "texto": ("Inter", "Segoe UI"),
    "indicador": ("Rajdhani SemiBold", "Bahnschrift SemiCondensed"),
}
ARCHIVOS_FUENTES = ("SpaceGrotesk.ttf", "IBMPlexMono-Regular.ttf", "IBMPlexMono-Medium.ttf",
                    "Inter.ttf", "Rajdhani-Medium.ttf", "Rajdhani-SemiBold.ttf")

# --- Movimiento (segundos) ---
# Interacciones 150-350 ms; más largo solo al arrancar y al cambiar de forma.
RAPIDA = 0.15
MEDIA = 0.25
LENTA = 0.35
CAMBIO_FORMA = 0.6
ARRANQUE = 1.8          # las placas ensamblan el rostro y se encienden los ojos
FPS = 30                # cuando hace algo (escuchar, pensar, hablar...)
FPS_REPOSO = 20         # en reposo solo respira: menos cuadros, menos CPU
FPS_REDUCIDO = 8        # con «reducir animaciones»

# --- Medidas (px a 96 ppp; la cara es DPI-aware) ---
ALTO_AVATAR = {"inicio": 300, "chat": 150, "voz": 340, "compacto": 120}
BARRA_SUPERIOR = 46
LATERAL_ABIERTO = 188
LATERAL_CERRADO = 52
PANEL_DERECHO = 300


def titulo_espaciado(texto):
    # Tk no tiene tracking: «CASPER» -> «C A S P E R».
    return " ".join(texto.upper())


def cargar_fuentes(carpeta=CARPETA_FUENTES):
    # Registra las fuentes de assets/fonts SOLO para este proceso (no las
    # instala en Windows ni pide permisos). Devuelve cuántas cargó.
    try:
        import ctypes
        gdi = ctypes.windll.gdi32
    except Exception:
        return 0  # fuera de Windows: quedan los respaldos
    cargadas = 0
    for nombre in ARCHIVOS_FUENTES:
        ruta = os.path.abspath(os.path.join(carpeta, nombre))
        if os.path.exists(ruta) and gdi.AddFontResourceExW(ruta, 0x10, 0):  # FR_PRIVATE
            cargadas += 1
    return cargadas


def familia(rol, disponibles):
    # La familia del rol si Tk la ve; si no, el respaldo del sistema.
    propia, respaldo = FUENTES[rol]
    return propia if propia in disponibles else respaldo


def fuente(rol, tam, peso="normal", disponibles=None):
    # (familia, tamaño, peso) listo para tkinter.
    fam = familia(rol, disponibles) if disponibles is not None else FUENTES[rol][0]
    return (fam, tam, peso) if peso != "normal" else (fam, tam)
