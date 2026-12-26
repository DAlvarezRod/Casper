# Preferencias de Casper que David cambia desde la cara (OBSIDIAN): voz,
# animaciones reducidas, siempre encima. Un JSON junto a notas.json, fuera
# de git. Nunca claves: esas viven solo en el .env.
import json

RUTA = "preferencias.json"

DEFECTO = {
    "voz": "es-ES-AlvaroNeural",  # neuronal de Edge: grave y medida (ver voz.py)
    "voz_velocidad": "-8%",
    "voz_tono": "-6Hz",
    "voz_local": False,           # True = solo la voz de Windows (nada sale a la nube)
    "animaciones_reducidas": False,
    "siempre_encima": False,
    "pantalla_completa": True,    # sin la barra de título de Windows; F11 la quita y la pone
    "vista_vivo": True,           # Fase 23: vista en vivo (con HUD) en la sección de chat
    "atajo": "Ctrl+Alt+C",        # Fase 11: atajo global que trae la cara al frente
    "autoarranque": False,        # Fase 11: arrancar con Windows (minimizado a la bandeja)
    "silbido": False,             # Fase 11: despertar con el silbido (micro abierto: apagado por defecto)
    "silbido_sensibilidad": 5,    # Fase 11: 1-10; 5 calibrado con la prueba real del 23 dic
}


def cargar():
    # Un archivo roto, ajeno o de una versión vieja (p. ej. {"cerebro": ...},
    # del selector que ya no existe) se ignora clave a clave.
    try:
        with open(RUTA, encoding="utf-8") as f:
            guardadas = json.load(f)
    except (OSError, ValueError):
        guardadas = {}
    if not isinstance(guardadas, dict):
        guardadas = {}
    return {k: guardadas[k] if type(guardadas.get(k)) is type(v) else v
            for k, v in DEFECTO.items()}


def guardar(**cambios):
    actuales = cargar()
    actuales.update({k: v for k, v in cambios.items() if k in DEFECTO})
    with open(RUTA, "w", encoding="utf-8") as f:
        json.dump(actuales, f, ensure_ascii=False, indent=1)
    return actuales
