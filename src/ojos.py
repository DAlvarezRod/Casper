# Ojos de Casper (Fase 15): ver la pantalla y un fotograma de la cámara.
#
# Las imágenes van a Gemini como entrada multimodal (misma clave, misma API
# que el resto del cerebro): no hay otra API de visión.
#
# Privacidad, la regla más importante de esta fase:
# - Solo se captura si David lo pidió EN ESTE TURNO. main.process_message
#   anota el mensaje del turno en `turno`; si ese mensaje no habla de la
#   pantalla o la cámara, la herramienta se niega aunque el modelo la pida.
#   Fuera de un turno (temporizadores, recordatorios, segundo plano) el
#   mensaje está vacío: nunca hay captura.
# - Nada se guarda por defecto: la imagen vive en memoria, va al modelo y se
#   descarta. Solo con guardar=True se escribe un archivo, y se dice la ruta.
# - Cámara: UN fotograma por petición. Nunca vídeo, nunca grabación. La
#   sesión en vivo (Fase 23, vivo.py) lee de forma continua solo porque David
#   la abrió, y tampoco graba: guarda el último fotograma en memoria.
# - No se identifica a nadie por nombre (decisión aparte, para otra fase).
# - La visión es SOLO de Gemini. Los bytes de la imagen nunca van a
#   Nemotron/NVIDIA (su nivel gratis registra entradas y salidas), ni en
#   escalada ni en respaldo: aunque sea Nemotron quien pide la herramienta,
#   aquí se mira con Gemini y al bucle solo vuelve la descripción en texto.
#   Si Gemini no está, se dice; la imagen no se manda a ningún otro modelo.
import base64
import io
import os
import re
import time
from datetime import datetime

import cerebro
from web import WebError

LADO_MAXIMO = 1600  # px: suficiente para leer texto sin inundar el contexto
PAUSA_REINTENTO = 2  # s antes de reintentar un 503 (Gemini saturado)
CARPETA_CAPTURAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "capturas")

# OBSIDIAN: la cara enseña cuándo se captura (en_uso) y deja a David
# bloquear cámara o pantalla para toda la sesión (bloqueado).
bloqueado = {"camara": False, "pantalla": False}
en_uso = {"camara": False, "pantalla": False}

# Mensaje del turno en curso (lo pone y lo borra main.process_message).
turno = {"mensaje": ""}

# Frases que cuentan como "David pidió mirar". El mensaje llega normalizado
# (minúsculas, sin tildes).
_PIDE_PANTALLA = re.compile(r"pantalla|ventana|monitor|escritorio|captura|"
                            r"este error|ese error|que error|lee esto|lee este|lee esta|"
                            r"mira esto|lo que (?:ves|veo|tengo abierto)|que ves|que tengo abierto")
_PIDE_CAMARA = re.compile(r"camara|webcam|detras de mi|que ves|lo que ves|mirame")

INSTRUCCIONES = (
    "Eres los ojos de Casper, el asistente de David. Describe en español SOLO lo que "
    "realmente se ve en la imagen. Si algo no se lee bien o no se distingue, dilo en vez "
    "de adivinar. Si te piden leer texto, transcríbelo tal cual. No identifiques a "
    "ninguna persona por su nombre ni adivines quién es: describe en términos generales. "
    "NUNCA transcribas contraseñas, claves, tokens, códigos de verificación ni otras "
    "credenciales visibles en la imagen, aunque te pidan leer todo el texto: no los "
    "reproduzcas, ni completos ni en parte. En su lugar avisa: «Ojo, David: hay "
    "credenciales visibles en tu pantalla» y di solo de qué tipo son y dónde están "
    "(por ejemplo, «una lista de contraseñas en un Bloc de notas»).")


def _lo_pidio(patron):
    return bool(patron.search(turno["mensaje"] or ""))


def capturar_pantalla():
    # Pantalla principal. Pillow (ImageGrab) ya era dependencia desde la Fase 9.
    from PIL import ImageGrab
    return ImageGrab.grab()


def capturar_camara():
    # Un solo fotograma de la cámara por defecto, y la cámara se suelta enseguida.
    import cv2
    from PIL import Image
    camara = cv2.VideoCapture(0, cv2.CAP_DSHOW)  # DirectShow: abre rápido en Windows
    try:
        if not camara.isOpened():
            raise OSError("no hay cámara disponible o la está usando otra app")
        ok, fotograma = False, None
        for _ in range(5):  # los primeros fotogramas suelen salir negros mientras ajusta la luz
            ok, fotograma = camara.read()
        if not ok:
            raise OSError("la cámara no entregó imagen")
    finally:
        camara.release()
    return Image.fromarray(cv2.cvtColor(fotograma, cv2.COLOR_BGR2RGB))


def _a_jpeg(imagen):
    # Reducida y en memoria: nada toca el disco.
    imagen = imagen.convert("RGB")
    imagen.thumbnail((LADO_MAXIMO, LADO_MAXIMO))
    buf = io.BytesIO()
    imagen.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _guardar(imagen, prefijo):
    os.makedirs(CARPETA_CAPTURAS, exist_ok=True)
    ruta = os.path.abspath(os.path.join(
        CARPETA_CAPTURAS, f"{prefijo}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"))
    imagen.save(ruta)
    return ruta


def _describir(imagen, pregunta):
    cuerpo = {"system_instruction": {"parts": [{"text": INSTRUCCIONES}]},
              "contents": [{"role": "user", "parts": [
                  {"text": pregunta or "¿Qué se ve en esta imagen?"},
                  {"inline_data": {"mime_type": "image/jpeg", "data": _a_jpeg(imagen)}}]}]}
    # Solo Gemini: nunca llamar_nemotron con imágenes.
    try:
        datos = cerebro.llamar_gemini(cuerpo)
    except WebError as e:
        # 503 = Gemini saturado ("alta demanda"): es pasajero y en la prueba en
        # vivo el siguiente intento respondió en 2-3 s. Un reintento, a Gemini.
        if "HTTP 503" not in str(e):
            raise
        time.sleep(PAUSA_REINTENTO)
        datos = cerebro.llamar_gemini(cuerpo)
    candidatos = datos.get("candidates") or []
    partes = ((candidatos[0].get("content") or {}).get("parts") or []) if candidatos else []
    return "".join(p.get("text", "") for p in partes if not p.get("thought")).strip()


def _ver(que, patron, capturar, prefijo, pregunta, guardar):
    if bloqueado[prefijo]:
        return (f"ERROR: David bloqueó la {que} desde la cara; no capturo nada hasta que "
                "la desbloquee (indicador de la barra superior).")
    # Fase 23: con una sesión en vivo, la sesión ES el permiso (David la abrió
    # y la cierra cuando quiere) y se mira su último fotograma: la cámara ya
    # está abierta por la sesión.
    import vivo  # aquí y no arriba: vivo importa ojos
    en_vivo = vivo.activa(prefijo)
    if not en_vivo and not _lo_pidio(patron):
        return (f"ERROR: no capturo la {que} porque David no lo pidió en este mensaje. "
                f"Solo se mira la {que} cuando él lo pide explícitamente.")
    if en_vivo:
        capturar = lambda: vivo.fotograma(prefijo)  # noqa: E731
    # Se mira siempre con Gemini, decida el turno el modelo que decida: la
    # imagen nunca va a NVIDIA. Solo el Ollama forzado en el .env lo impide.
    if os.environ.get("CASPER_LLM", "").strip().lower() == "ollama":
        # Ollama es solo texto: no hay imagen que mirar, y no se inventa.
        return (f"ERROR: no puedo ver la {que} con el cerebro local (Ollama solo entiende "
                "texto). Para ver, quita CASPER_LLM=ollama del .env (o pon CASPER_LLM=gemini).")
    if not os.environ.get("GEMINI_API_KEY"):
        return (f"ERROR: no puedo ver la {que}: la visión solo usa Gemini y falta "
                "GEMINI_API_KEY. Por privacidad la imagen no se envía a otro modelo.")
    en_uso[prefijo] = True
    try:
        resultado = _capturar_y_describir(que, capturar, prefijo, pregunta, guardar)
    finally:
        en_uso[prefijo] = False
    if en_vivo and not resultado.startswith("ERROR"):
        vivo.anotar_mirada(prefijo, resultado)  # «último fotograma analizado» en la cara
    return resultado


def _capturar_y_describir(que, capturar, prefijo, pregunta, guardar):
    try:
        imagen = capturar()
    except Exception as e:
        return f"ERROR: no pude capturar la {que}: {e}"
    ruta = _guardar(imagen, prefijo) if guardar else None
    try:
        descripcion = _describir(imagen, pregunta)
    except WebError as e:
        descripcion = (f"ERROR: tomé la {que} pero Gemini, el único modelo que la mira, no "
                       f"respondió ({e}). Por privacidad la imagen no se envía a otro modelo "
                       "y ya se descartó.")
    if not descripcion:
        descripcion = f"ERROR: tomé la {que} pero el modelo no devolvió ninguna descripción."
    return descripcion + (f"\n(Captura guardada en {ruta})" if ruta else "")


def ver_pantalla(pregunta="", guardar=False):
    return _ver("pantalla", _PIDE_PANTALLA, capturar_pantalla, "pantalla", pregunta, guardar)


def ver_camara(pregunta="", guardar=False):
    return _ver("cámara", _PIDE_CAMARA, capturar_camara, "camara", pregunta, guardar)
