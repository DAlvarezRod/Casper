# Pruebas de los ojos de Casper (Fase 15). Nunca la pantalla ni la cámara
# reales (el conftest las bloquea) ni la API real: capturas y visión simuladas.
import base64
import copy
import io
import os
import sys
import types

from PIL import Image

import agente
import cerebro
import main
import ojos
from web import WebError

# La función real, antes de que el conftest la bloquee en cada prueba.
_CAPTURAR_CAMARA_REAL = ojos.capturar_camara


def _imagen(ancho=3000, alto=2000):
    return Image.new("RGB", (ancho, alto), (30, 60, 90))


def _vision(monkeypatch, respuesta="Veo el Bloc de notas con el texto «hola»."):
    # Gemini de mentira: guarda lo que recibió y responde un texto fijo.
    recibidas = []

    def _post(url, cuerpo, timeout=None, **kw):
        recibidas.append((url, copy.deepcopy(cuerpo)))
        if isinstance(respuesta, Exception):
            raise respuesta
        return {"candidates": [{"content": {"parts": [{"text": respuesta}]}}]}

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    return recibidas


def _capturas(monkeypatch, nombre, imagen=None):
    # Cuenta cuántas veces se capturó de verdad (simulado).
    veces = []
    monkeypatch.setattr(ojos, nombre, lambda: veces.append(1) or (imagen or _imagen()))
    return veces


def _pide(monkeypatch, mensaje):
    monkeypatch.setitem(ojos.turno, "mensaje", mensaje)


# --- Pantalla ---

def test_ver_pantalla_devuelve_lo_que_describe_el_modelo(monkeypatch):
    recibidas = _vision(monkeypatch)
    _capturas(monkeypatch, "capturar_pantalla")
    _pide(monkeypatch, "que hay en mi pantalla")
    assert ojos.ver_pantalla("¿Qué hay en mi pantalla?") == "Veo el Bloc de notas con el texto «hola»."
    (url, cuerpo), = recibidas
    assert "generativelanguage.googleapis.com" in url  # Gemini, la misma API del cerebro
    partes = cuerpo["contents"][0]["parts"]
    assert partes[0]["text"] == "¿Qué hay en mi pantalla?"
    # La imagen va reducida (no inunda el contexto) y en JPEG, en memoria.
    imagen = Image.open(io.BytesIO(base64.b64decode(partes[1]["inline_data"]["data"])))
    assert partes[1]["inline_data"]["mime_type"] == "image/jpeg"
    assert max(imagen.size) == ojos.LADO_MAXIMO and imagen.size == (1600, 1067)
    # Las instrucciones piden no adivinar ni identificar personas.
    sistema = cuerpo["system_instruction"]["parts"][0]["text"]
    assert "en vez de adivinar" in sistema and "por su nombre" in sistema


# --- Cámara ---

def test_ver_camara_describe_un_fotograma(monkeypatch):
    _vision(monkeypatch, "Una habitación con una estantería detrás de una persona.")
    veces = _capturas(monkeypatch, "capturar_camara", _imagen(640, 480))
    _pide(monkeypatch, "que se ve en la camara")
    assert ojos.ver_camara("qué se ve") == "Una habitación con una estantería detrás de una persona."
    assert len(veces) == 1  # un fotograma por petición


class _CamaraFalsa:
    def __init__(self, abierta=True):
        self.abierta, self.lecturas, self.soltada = abierta, 0, False

    def isOpened(self):
        return self.abierta

    def read(self):
        self.lecturas += 1
        import numpy
        return True, numpy.zeros((48, 64, 3), dtype="uint8")

    def release(self):
        self.soltada = True


def _cv2_falso(monkeypatch, camara):
    modulo = types.SimpleNamespace(VideoCapture=lambda i, api: camara, CAP_DSHOW=700,
                                   COLOR_BGR2RGB=4, cvtColor=lambda f, c: f[:, :, ::-1])
    monkeypatch.setitem(sys.modules, "cv2", modulo)


def test_capturar_camara_toma_un_fotograma_y_suelta_la_camara(monkeypatch):
    camara = _CamaraFalsa()
    _cv2_falso(monkeypatch, camara)
    imagen = _CAPTURAR_CAMARA_REAL()
    assert imagen.size == (64, 48)
    assert camara.soltada and camara.lecturas <= 5  # nada de vídeo: se suelta enseguida


def test_camara_no_disponible_se_dice_sin_inventar(monkeypatch):
    camara = _CamaraFalsa(abierta=False)
    _cv2_falso(monkeypatch, camara)
    recibidas = _vision(monkeypatch)
    monkeypatch.setattr(ojos, "capturar_camara", _CAPTURAR_CAMARA_REAL)
    _pide(monkeypatch, "que hay en la camara")
    resultado = ojos.ver_camara()
    assert resultado.startswith("ERROR: no pude capturar la cámara") and "no hay cámara" in resultado
    assert camara.soltada and recibidas == []  # sin imagen no se le pregunta nada al modelo


# --- Fallos: se dicen, no se inventan ---

def test_fallo_de_captura_de_pantalla_se_dice(monkeypatch):
    recibidas = _vision(monkeypatch)
    _pide(monkeypatch, "mira mi pantalla")  # el conftest hace fallar la captura
    resultado = ojos.ver_pantalla()
    assert resultado.startswith("ERROR: no pude capturar la pantalla") and recibidas == []


def test_fallo_del_modelo_de_vision_se_dice(monkeypatch):
    _vision(monkeypatch, WebError("No hay conexión a internet o el servicio no responde."))
    _capturas(monkeypatch, "capturar_pantalla")
    _pide(monkeypatch, "lee el texto de mi pantalla")
    resultado = ojos.ver_pantalla("lee el texto")
    assert resultado.startswith("ERROR: tomé la pantalla pero Gemini")
    assert "no se envía a otro modelo" in resultado


def test_modelo_sin_descripcion_no_se_rellena(monkeypatch):
    _vision(monkeypatch, "")
    _capturas(monkeypatch, "capturar_pantalla")
    _pide(monkeypatch, "que hay en mi pantalla")
    assert ojos.ver_pantalla().startswith("ERROR: tomé la pantalla pero el modelo no devolvió")


def test_con_ollama_lo_dice_y_no_captura(monkeypatch):
    monkeypatch.setenv("CASPER_LLM", "ollama")
    veces = _capturas(monkeypatch, "capturar_pantalla")
    _pide(monkeypatch, "que hay en mi pantalla")
    resultado = ojos.ver_pantalla()
    assert "Ollama solo entiende texto" in resultado and "CASPER_LLM=gemini" in resultado
    assert veces == []


# --- Guardar: solo si se pide ---

def test_no_se_guarda_por_defecto(monkeypatch):
    _vision(monkeypatch)
    _capturas(monkeypatch, "capturar_pantalla")
    _pide(monkeypatch, "que hay en mi pantalla")
    resultado = ojos.ver_pantalla()
    assert "guardada" not in resultado
    assert not os.path.exists(ojos.CARPETA_CAPTURAS)  # ni siquiera se crea la carpeta


def test_se_guarda_solo_si_se_pide_y_se_dice_la_ruta(monkeypatch):
    _vision(monkeypatch, "Una taza en un escritorio.")
    _capturas(monkeypatch, "capturar_camara", _imagen(64, 48))
    _pide(monkeypatch, "mira la camara y guarda la foto")
    resultado = ojos.ver_camara(guardar=True)
    archivos = os.listdir(ojos.CARPETA_CAPTURAS)
    assert len(archivos) == 1 and archivos[0].startswith("camara_") and archivos[0].endswith(".png")
    ruta = os.path.abspath(os.path.join(ojos.CARPETA_CAPTURAS, archivos[0]))
    assert resultado == f"Una taza en un escritorio.\n(Captura guardada en {ruta})"


# --- Privacidad: solo si David lo pide en este turno ---

def test_sin_pedirlo_en_el_turno_no_se_captura(monkeypatch):
    recibidas = _vision(monkeypatch)
    pantalla = _capturas(monkeypatch, "capturar_pantalla")
    camara = _capturas(monkeypatch, "capturar_camara")
    _pide(monkeypatch, "quien fue simon bolivar")
    assert ojos.ver_pantalla().startswith("ERROR: no capturo la pantalla")
    assert ojos.ver_camara().startswith("ERROR: no capturo la cámara")
    _pide(monkeypatch, "")  # fuera de un turno: temporizadores, recordatorios
    assert ojos.ver_pantalla().startswith("ERROR") and ojos.ver_camara().startswith("ERROR")
    assert pantalla == camara == recibidas == []


def test_pedir_la_pantalla_no_abre_la_camara(monkeypatch):
    _vision(monkeypatch)
    camara = _capturas(monkeypatch, "capturar_camara")
    _pide(monkeypatch, "que hay en mi pantalla")
    assert ojos.ver_camara().startswith("ERROR: no capturo la cámara") and camara == []


def _sin_memoria(monkeypatch):
    monkeypatch.setattr(main.memoria, "obtener_historial", lambda n: [])
    monkeypatch.setattr(main.memoria, "listar_hechos", lambda: [])


def _bucle(monkeypatch, pasos, descripcion="Veo VS Code con un error de sintaxis en la línea 3."):
    # El bucle (Gemini simulado) pide las herramientas del guion y luego responde;
    # la llamada de visión (con inline_data) recibe la descripción.
    guion = list(pasos)

    def _post(url, cuerpo, timeout=None, **kw):
        if any("inline_data" in p for c in cuerpo["contents"] for p in c["parts"]):
            return {"candidates": [{"content": {"parts": [{"text": descripcion}]}}]}
        paso = guion.pop(0)
        if isinstance(paso, tuple):
            return {"candidates": [{"content": {"role": "model", "parts": [
                {"functionCall": {"name": paso[0], "args": paso[1]}, "thoughtSignature": "f"}]}}]}
        return {"candidates": [{"content": {"role": "model", "parts": [{"text": paso}]}}]}

    _sin_memoria(monkeypatch)
    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")


def test_el_bucle_mira_la_pantalla_cuando_se_pide(monkeypatch):
    veces = _capturas(monkeypatch, "capturar_pantalla")
    _bucle(monkeypatch, [("ver_pantalla", {"pregunta": "qué error muestra"}),
                         "Es un error de sintaxis en la línea 3."])
    assert main.process_message("lee este error") == "Es un error de sintaxis en la línea 3."
    assert len(veces) == 1
    assert ojos.turno["mensaje"] == ""  # el permiso termina con el turno


def test_pregunta_general_no_captura_aunque_el_modelo_lo_pida(monkeypatch):
    pantalla = _capturas(monkeypatch, "capturar_pantalla")
    camara = _capturas(monkeypatch, "capturar_camara")
    _bucle(monkeypatch, [("ver_pantalla", {}), ("ver_camara", {}),
                         "Simón Bolívar fue un líder de la independencia."])
    assert main.process_message("quien fue simon bolivar").startswith("Simón Bolívar")
    assert pantalla == camara == []


def test_ojos_en_el_registro_del_cerebro(monkeypatch):
    assert {"ver_pantalla", "ver_camara"} <= agente.HERRAMIENTAS_PERMITIDAS
    assert {"ver_pantalla", "ver_camara"} <= set(main.EJECUTORES_LLM)
    descripciones = {d["nombre"]: d["descripcion"] for d in cerebro.DEFINICIONES_HERRAMIENTAS}
    assert "SOLO si David pide" in descripciones["ver_pantalla"]
    assert "SOLO si David pide" in descripciones["ver_camara"]
    assert "nunca identifica personas" in descripciones["ver_camara"]
    # SOLO_DESPACHADOR no se toca: la captura a archivo sigue en el despachador.
    assert main.cmd_captura in main.SOLO_DESPACHADOR


# --- La visión es solo de Gemini: la imagen nunca va a Nemotron/NVIDIA ---

def _gemini_y_nemotron(monkeypatch, gemini_bucle, gemini_vision, nemotron):
    # Gemini (bucle y visión) y Nemotron de mentira. Devuelve todo lo enviado
    # como (destino, cuerpo serializado) para buscar la imagen en cualquier parte.
    import json
    enviadas = []
    guion_n, guion_g = list(nemotron), list(gemini_bucle)

    def _post(url, cuerpo, headers=None, timeout=None):
        destino = "nvidia" if "nvidia.com" in url else "gemini"
        enviadas.append((destino, json.dumps(cuerpo, ensure_ascii=False)))
        if destino == "nvidia":
            r = guion_n.pop(0)
        elif any("inline_data" in p for c in cuerpo["contents"] for p in c["parts"]):
            r = gemini_vision
        else:
            r = guion_g.pop(0) if len(guion_g) > 1 else guion_g[0]
        if isinstance(r, Exception):
            raise r
        return r

    _sin_memoria(monkeypatch)
    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-prueba")
    return enviadas


def _gemini_dice(texto):
    return {"candidates": [{"content": {"parts": [{"text": texto}]}}]}


def _nemo_pide(nombre):
    return {"choices": [{"message": {"content": None, "tool_calls": [
        {"id": "a", "type": "function", "function": {"name": nombre, "arguments": "{}"}}]}}]}


def _nemo_dice(texto):
    return {"choices": [{"message": {"content": texto}}]}


def _llamada_gemini(nombre):
    return {"candidates": [{"content": {"role": "model", "parts": [
        {"functionCall": {"name": nombre, "args": {}}, "thoughtSignature": "f"}]}}]}


def _jpeg_de(enviadas):
    return [c for d, c in enviadas if "inline_data" in c]


def test_nemotron_en_escalada_pide_la_pantalla_y_solo_recibe_texto(monkeypatch):
    _capturas(monkeypatch, "capturar_pantalla")
    enviadas = _gemini_y_nemotron(
        monkeypatch,
        gemini_bucle=[_llamada_gemini("hora"), _llamada_gemini("fecha"),  # 2 pasos: escala
                      _gemini_dice("Tu pantalla muestra un error en rojo.")],
        gemini_vision={"candidates": [{"content": {"parts": [{"text": "Veo un error en rojo."}]}}]},
        nemotron=[_nemo_pide("ver_pantalla")])
    assert main.process_message("mira mi pantalla y dime la hora y la fecha") == \
        "Tu pantalla muestra un error en rojo."
    imagenes = _jpeg_de(enviadas)
    assert len(imagenes) == 1  # la imagen salió una vez...
    assert [d for d, c in enviadas if "inline_data" in c] == ["gemini"]  # ...y solo a Gemini
    a_nvidia = [c for d, c in enviadas if d == "nvidia"]
    assert len(a_nvidia) == 1 and not any("inline_data" in c or "image/jpeg" in c for c in a_nvidia)
    # La pantalla es personal: tras capturarla, el turno sigue en Gemini.
    assert not any("Veo un error en rojo." in c for c in a_nvidia)


def test_en_respaldo_sin_gemini_la_imagen_no_va_a_nvidia(monkeypatch):
    sin_red = WebError("No hay conexión a internet o el servicio no responde.")
    _capturas(monkeypatch, "capturar_camara")
    enviadas = _gemini_y_nemotron(
        monkeypatch, gemini_bucle=[sin_red], gemini_vision=sin_red,
        nemotron=[_nemo_pide("ver_camara"), _nemo_dice("Ahora no puedo ver la cámara.")])
    assert main.process_message("que se ve en la camara") == "Ahora no puedo ver la cámara."
    a_nvidia = [c for d, c in enviadas if d == "nvidia"]
    assert not any("inline_data" in c or "image/jpeg" in c for c in a_nvidia)
    # La imagen solo intentó ir a Gemini; a Nemotron le llegó el aviso honesto.
    assert {d for d, c in enviadas if "inline_data" in c} == {"gemini"}
    assert "único modelo que la mira" in a_nvidia[-1] and "no se envía a otro modelo" in a_nvidia[-1]


def test_sin_clave_de_gemini_no_captura_ni_manda_nada(monkeypatch):
    veces = _capturas(monkeypatch, "capturar_pantalla")
    enviadas = _gemini_y_nemotron(monkeypatch, [_llamada_gemini("hora")], None, [])
    monkeypatch.delenv("GEMINI_API_KEY")
    _pide(monkeypatch, "que hay en mi pantalla")
    resultado = ojos.ver_pantalla()
    assert "la visión solo usa Gemini" in resultado and veces == [] and enviadas == []


# --- Gemini saturado (503): un reintento, siempre a Gemini ---

def _vision_en_secuencia(monkeypatch, respuestas):
    urls = []

    def _post(url, cuerpo, headers=None, timeout=None):
        urls.append(url)
        r = respuestas.pop(0)
        if isinstance(r, Exception):
            raise r
        return {"candidates": [{"content": {"parts": [{"text": r}]}}]}

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setattr(ojos, "PAUSA_REINTENTO", 0)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-prueba")  # aunque haya clave, no se usa
    _capturas(monkeypatch, "capturar_pantalla")
    _pide(monkeypatch, "que hay en mi pantalla")
    return urls


SATURADO = WebError('El servicio devolvió un error (HTTP 503). Detalle: "status": "UNAVAILABLE"')


def test_503_se_reintenta_una_vez_y_responde(monkeypatch):
    urls = _vision_en_secuencia(monkeypatch, [SATURADO, "Veo el Bloc de notas."])
    assert ojos.ver_pantalla() == "Veo el Bloc de notas."
    assert len(urls) == 2 and all("generativelanguage" in u for u in urls)


def test_503_dos_veces_se_dice_sin_tercer_intento(monkeypatch):
    urls = _vision_en_secuencia(monkeypatch, [SATURADO, SATURADO])
    resultado = ojos.ver_pantalla()
    assert resultado.startswith("ERROR: tomé la pantalla pero Gemini") and "HTTP 503" in resultado
    assert len(urls) == 2 and not any("nvidia" in u for u in urls)


def test_otros_errores_no_se_reintentan(monkeypatch):
    urls = _vision_en_secuencia(monkeypatch, [WebError("El servicio devolvió un error (HTTP 400)."),
                                              "no debería llegar"])
    assert ojos.ver_pantalla().startswith("ERROR")
    assert len(urls) == 1


def test_las_frases_de_la_descripcion_pasan_el_filtro_del_codigo():
    # Hallazgo de la prueba en vivo: con «lee este error» el filtro dejaba pasar,
    # pero el modelo no llamaba la herramienta (pedía copiar el texto). Las frases
    # que la descripción da como petición explícita deben pasar también el filtro.
    import re
    descripcion = {d["nombre"]: d["descripcion"]
                   for d in cerebro.DEFINICIONES_HERRAMIENTAS}["ver_pantalla"]
    frases = re.findall(r"«([^»]+)»", descripcion)
    assert "lee este error" in frases and len(frases) >= 4
    for frase in frases:
        assert ojos._PIDE_PANTALLA.search(main.normalize_text(frase)), frase


def test_la_vision_tiene_prohibido_transcribir_credenciales(monkeypatch):
    # Hallazgo de la prueba en vivo: con un Contraseñas.txt abierto, la visión
    # transcribió una cadena que parecía una credencial. La regla va en CADA
    # petición de visión (pantalla y cámara) como instrucción del sistema.
    recibidas = _vision(monkeypatch)
    _capturas(monkeypatch, "capturar_pantalla")
    _capturas(monkeypatch, "capturar_camara")
    _pide(monkeypatch, "lee todo el texto de mi pantalla y mira la camara")
    ojos.ver_pantalla("lee todo el texto")
    ojos.ver_camara()
    assert len(recibidas) == 2
    for _, cuerpo in recibidas:
        sistema = cuerpo["system_instruction"]["parts"][0]["text"]
        assert "NUNCA transcribas contraseñas, claves, tokens" in sistema
        assert "aunque te pidan leer todo el texto" in sistema
        assert "hay credenciales visibles en tu pantalla" in sistema


# --- Prueba en vivo del 8 dic: «¿de qué color es la camisa?» sin pedir la cámara ---
# Diagnóstico: la puerta funcionó (esos mensajes no nombran la cámara) y el
# modelo fingió haber mirado. Ahora la frase «miré tu cámara» solo sobrevive
# si la herramienta capturó en ESE turno.

def test_las_frases_del_8_dic_no_abren_la_camara(monkeypatch):
    for mensaje in ("ahora dime como estoy vestido", "de que color es la camisa",
                    "que celular tengo en mi mano"):
        _pide(monkeypatch, mensaje)
        assert ojos.ver_camara().startswith("ERROR: no capturo la cámara"), mensaje


def test_no_dice_que_miro_si_la_camara_se_nego(monkeypatch):
    camara = _capturas(monkeypatch, "capturar_camara")
    _bucle(monkeypatch, [("ver_camara", {}),
                         "Miré tu cámara para responder. Llevas una camisa negra."])
    r = main.process_message("de que color es la camisa")
    assert camara == []
    assert "Miré tu cámara" not in r and "camisa negra" in r
    assert ojos.turno["mensaje"] == ""
    assert "no miré la cámara ni la pantalla" in r


def test_no_dice_que_miro_si_ni_siquiera_pidio_la_herramienta(monkeypatch):
    camara = _capturas(monkeypatch, "capturar_camara")
    _bucle(monkeypatch, ["Al mirar con más detalle la cámara, se nota que es gris oscuro."])
    r = main.process_message("no es negra, es gris")
    assert camara == [] and "Al mirar" not in r and "no miré" in r


def test_si_capturo_en_este_turno_puede_decirlo(monkeypatch):
    camara = _capturas(monkeypatch, "capturar_camara")
    _bucle(monkeypatch, [("ver_camara", {}), "Miré tu cámara: llevas una camiseta gris oscuro."],
           descripcion="Una persona con camiseta gris oscuro.")
    r = main.process_message("mira la camara y dime de que color es mi camisa")
    assert len(camara) == 1 and r == "Miré tu cámara: llevas una camiseta gris oscuro."


def test_frases_que_no_afirman_mirar_se_dejan_igual():
    texto = "La cámara de tu portátil es de 720p. Si quieres, puedo mirar la pantalla."
    assert agente.sin_mirada_fingida(texto, []) == texto


def test_con_nemotron_de_cerebro_la_vision_sigue_en_gemini(monkeypatch):
    _capturas(monkeypatch, "capturar_pantalla")
    enviadas = _gemini_y_nemotron(
        monkeypatch, gemini_bucle=[_gemini_dice("Tu pantalla muestra un error en rojo.")],
        gemini_vision={"candidates": [{"content": {"parts": [{"text": "Veo un error en rojo."}]}}]},
        nemotron=[_nemo_pide("ver_pantalla")])
    monkeypatch.setenv("CASPER_LLM", "nemotron")
    assert main.process_message("mira mi pantalla") == "Tu pantalla muestra un error en rojo."
    assert {d for d, c in enviadas if "inline_data" in c} == {"gemini"}  # imagen: solo Gemini
    a_nvidia = [c for d, c in enviadas if d == "nvidia"]
    assert len(a_nvidia) == 1 and not any("image/jpeg" in c for c in a_nvidia)
    # Nemotron pide la captura; lo que sigue (ya con la pantalla) va a Gemini.
    assert [d for d, c in enviadas if "inline_data" not in c] == ["nvidia", "gemini"]


# --- OBSIDIAN: indicadores de privacidad con forma de detenerlos ---

def test_camara_bloqueada_desde_la_cara_no_captura(monkeypatch):
    recibidas = _vision(monkeypatch)
    camara = _capturas(monkeypatch, "capturar_camara")
    _pide(monkeypatch, "que ves en la camara")
    ojos.bloqueado["camara"] = True
    assert ojos.ver_camara().startswith("ERROR: David bloqueó la cámara")
    assert camara == recibidas == []
    ojos.bloqueado["camara"] = False
    assert not ojos.ver_camara().startswith("ERROR") and len(camara) == 1


def test_en_uso_solo_mientras_se_captura(monkeypatch):
    _vision(monkeypatch)
    durante = []
    monkeypatch.setattr(ojos, "capturar_pantalla", lambda: durante.append(dict(ojos.en_uso)) or _imagen())
    _pide(monkeypatch, "que hay en mi pantalla")
    ojos.ver_pantalla()
    assert durante == [{"camara": False, "pantalla": True}]
    assert ojos.en_uso == {"camara": False, "pantalla": False}


def test_indicador_de_nube_solo_durante_la_llamada(monkeypatch):
    vistos = []
    monkeypatch.setattr(cerebro, "post_json",
                        lambda url, cuerpo, **kw: vistos.append(cerebro.en_nube["n"]) or {})
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    cerebro.llamar_gemini({})
    assert vistos == [1] and cerebro.en_nube["n"] == 0
