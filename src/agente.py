# Bucle agente de Casper (Fase 12): Casper razona ANTES de cada petición.
#
# Hasta la Fase 9, un despachador de palabras clave decidía primero y el
# modelo era el último recurso; por eso "te estoy mejorando" respondía la
# hora (leía "ahora" como "hora"). Ahora es al revés: pensar() le da el
# mensaje al modelo, que planifica, usa herramientas y observa resultados,
# y el despachador (main.py) queda como respaldo offline y determinista.
#
# Es una capa ENCIMA de cerebro.py, no un segundo cerebro: usa su conexión
# (llamar_gemini / llamar_ollama), su prompt, su memoria de conversación y
# sus mismas 24 herramientas. Las excluidas (apagar, reiniciar, bloquear,
# decir, voz, escuchar, salir) siguen siendo solo humanas: no están en la
# lista y, aunque el modelo las pida, nunca se ejecutan.
#
# Ciclo: planificar -> actuar -> observar, como máximo MAX_PASOS
# herramientas por turno. Al agotar el presupuesto, Casper responde con
# lo que tenga: nunca se queda callado ni entra en bucle.
import json
import os
import re
import sys
import time
import unicodedata

import avatar
import cerebro
import control
import juicio
import vivo

MAX_PASOS = 5
# Escalada: si tras 2 herramientas el turno sigue abierto (es un plan de
# verdad, no una consulta simple), lo que queda corre en el modelo Pro.
PASOS_ANTES_DE_PRO = 2
PAUSA_503 = 2  # s antes de reintentar cuando Gemini está saturado (HTTP 503)
MAX_FALLOS_POR_HERRAMIENTA = 2  # el original + un reintento

# Las mismas herramientas del cerebro, nada más.
HERRAMIENTAS_PERMITIDAS = frozenset(d["nombre"] for d in cerebro.DEFINICIONES_HERRAMIENTAS)

# Constantes de módulo, construidas una sola vez: el bucle no las rehace en
# cada paso. Así el prefijo (sistema + herramientas) es idéntico en todo el
# turno, que es lo que necesita la caché de contexto de Gemini (pendiente).
_HERRAMIENTAS_GEMINI = [{"functionDeclarations":
                         [cerebro._a_gemini(d) for d in cerebro.DEFINICIONES_HERRAMIENTAS]}]
_HERRAMIENTAS_OLLAMA = [cerebro._a_ollama(d) for d in cerebro.DEFINICIONES_HERRAMIENTAS]

REGLAS_AGENTE = (
    "\n\nCómo trabajas: antes de responder, piensa qué hace falta. Si la petición "
    "necesita datos o acciones, usa las herramientas, una o varias seguidas: mira el "
    "resultado de cada una antes de decidir la siguiente. Si es conversación o "
    "conocimiento general, responde directamente sin herramientas.\n"
    "Si te piden preparar, organizar o planear algo (un examen, una semana, un "
    "proyecto), hazlo completo sin pedir confirmación: revisa lo que ya hay (notas, "
    "tareas), investiga lo que falte (wikipedia), arma el plan y guárdalo con nota o "
    "tarea. Pregunta solo si falta un dato imprescindible.\n"
    "Si una herramienta devuelve un texto que empieza por ERROR, puedes intentarlo "
    "UNA vez más de otra forma; si vuelve a fallar, dilo en tu respuesta. Nunca "
    "inventes el resultado de una herramienta que no corrió o que falló.\n"
    "Actualidad, noticias, datos recientes o temas que no conoces con seguridad: usa "
    "investigar en vez de adivinar, y responde citando las URLs que devolvió (solo "
    "esas; nunca inventes fuentes). Conocimiento general estable: responde directo, "
    "sin investigar. Si investigar dice que la búsqueda web no está configurada, usa "
    "wikipedia UNA sola vez con el nombre corto del tema y responde resumiendo lo que "
    "devuelva (no ofrezcas contarlo: cuéntalo), aclarando que la búsqueda web no está "
    "configurada y que Wikipedia no trae noticias de actualidad.\n"
    "Si una herramienta responde «¿Seguro que quieres…?», la acción NO se ha hecho "
    "todavía (enviar un correo, crear un evento, cambiar una lista): muéstrale a David "
    "lo que propones y dile que responda «si» o «no». Nunca digas que ya se hizo.\n"
    "Si una herramienta responde que está bloqueada, dilo sin rodeos y no ofrezcas hacerlo "
    "con un «si»: esa decisión no es tuya ni de David por chat, es del código.\n"
    "Si una acción pide aprobación reforzada, dile a David que escriba «si» seguido de su código. "
    "Nunca le preguntes el código ni lo repitas: lo comprueba el código de Casper, no tú.\n"
    "Si usaste varias herramientas, termina diciendo en una frase qué hiciste "
    "(por ejemplo: «Revisé tus notas, busqué los temas en Wikipedia y guardé el "
    "plan en tus tareas»)."
)

AVISO_PRESUPUESTO = ("Se agotó el presupuesto de pasos de herramientas. Responde ahora "
                     "al usuario con lo que ya tienes y di brevemente qué faltó.")


def _debug(texto):
    # Con CASPER_DEBUG=1 se ve cada paso en la consola (modelo y herramienta).
    if os.environ.get("CASPER_DEBUG"):
        print(f"[agente] {texto}", file=sys.stderr)


def modelo_para(pasos, env=None):
    # Regla de escalada, pura y testeable: a partir del tercer paso (ya se
    # usaron 2 herramientas y no terminó) va Pro si está configurado; si no,
    # Nemotron si hay NVIDIA_API_KEY; si no, se queda en el modelo base.
    env = os.environ if env is None else env
    if pasos >= PASOS_ANTES_DE_PRO:
        if env.get("GEMINI_MODEL_PRO"):
            return env["GEMINI_MODEL_PRO"]
        if env.get("NVIDIA_API_KEY"):
            return env.get("NEMOTRON_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    return env.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


def _gemini_no_sirve_hoy(error):
    # Respaldo: Gemini no es alcanzable (sin red, timeout, sin clave: lo que
    # abre el cortocircuito de main) o agotó la cuota DIARIA. Un 429 por
    # minuto no cuenta: se espera un minuto y vuelve.
    texto = str(error)
    return ("HTTP" not in texto and "JSON" not in texto) or ("429" in texto and "PerDay" in texto)


# Gemini 3 valida la firma de cada functionCall del historial; las que
# escribió Nemotron no tienen, y este es el valor que Google documenta
# para llamadas que no vienen de Gemini.
_FIRMA_AJENA = "skip_thought_signature_validator"


def _a_openai(sistema, contents):
    # contents de Gemini -> mensajes estilo OpenAI. La conversación del turno
    # vive en formato Gemini; Nemotron recibe una traducción en cada paso.
    mensajes, pendientes = [{"role": "system", "content": sistema}], []
    for c in contents:
        partes = c.get("parts") or []
        texto = "".join(p["text"] for p in partes if p.get("text") and not p.get("thought"))
        if c.get("role") == "model":
            m = {"role": "assistant", "content": texto}
            llamadas = [p["functionCall"] for p in partes if "functionCall" in p]
            if llamadas:
                m["tool_calls"] = []
                for f in llamadas:
                    pendientes.append(f"llamada{len(pendientes) + 1}")
                    m["tool_calls"].append({"id": pendientes[-1], "type": "function", "function": {
                        "name": f.get("name"),
                        "arguments": json.dumps(f.get("args") or {}, ensure_ascii=False)}})
            mensajes.append(m)
            continue
        # Las respuestas llegan en el mismo orden en que se pidieron.
        respuestas = [p["functionResponse"] for p in partes if "functionResponse" in p]
        ids = pendientes[-len(respuestas):] if respuestas else []
        for i, r in zip(ids, respuestas):
            mensajes.append({"role": "tool", "tool_call_id": i,
                             "content": str((r.get("response") or {}).get("resultado", ""))})
        if texto:
            mensajes.append({"role": "user", "content": texto})
    return mensajes


def _de_openai(datos):
    # Respuesta de Nemotron -> el mismo formato que devuelve Gemini.
    eleccion = (datos.get("choices") or [{}])[0]
    msg = eleccion.get("message") or {}
    partes = [{"text": msg["content"]}] if msg.get("content") else []
    for c in msg.get("tool_calls") or []:
        f = c.get("function") or {}
        args = f.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args or "{}")
            except ValueError:
                raise cerebro.WebError("Nemotron devolvió argumentos que no son JSON.")
        partes.append({"functionCall": {"name": f.get("name"), "args": args},
                       "thoughtSignature": _FIRMA_AJENA})
    return {"candidates": [{"content": {"role": "model", "parts": partes}}]}


class _Gemini:
    # La conversación de un turno en el formato nativo de Gemini.
    def __init__(self, sistema, mensajes, preferido=None, sistema_publico=None):
        _, self.contents = cerebro.a_contents(mensajes)
        # Nemotron solo ve el turno actual: el historial y los hechos son
        # memoria de David y no salen hacia NVIDIA (8 dic, cerebro autónomo).
        self.inicio_turno = len(self.contents) - 1
        self.sistema = {"parts": [{"text": sistema}]}
        self.sistema_publico = sistema_publico or sistema
        # preferido: el modelo que elegir_modelo() escogió para el turno
        # (Nemotron o Pro). Si falla una vez, el resto va en el base y se dice.
        self.preferido = preferido
        self.preferido_caido = False
        self.personal = False  # el turno ya tocó correo, calendario, Drive, cámara o pantalla
        self.aviso = None
        self.modelos = []  # qué modelo respondió cada paso (para depurar y probar)
        self.pro_caido = False  # si la escalada (Pro o Nemotron) falla una vez, no se reintenta
        self.gemini_caido = False  # respaldo activo: el resto del turno va en Nemotron

    @property
    def nemotron_caido(self):
        return self.preferido_caido and self.preferido == cerebro.modelo_nemotron()

    def _modelo(self, pasos, base):
        nemo = cerebro.modelo_nemotron()
        if self.gemini_caido:
            modelo = nemo
        elif self.preferido and not self.preferido_caido:
            modelo = self.preferido
        else:
            modelo = base if self.pro_caido else modelo_para(pasos)
        if self.personal and modelo == nemo:
            if self.gemini_caido:
                # Gemini no está y lo que sigue es personal: no se manda a NVIDIA.
                raise cerebro.WebError("Gemini no responde y el turno tiene datos personales; "
                                       "por privacidad no se envían a Nemotron.")
            modelo = base
        return modelo

    def preguntar(self, pasos, final):
        cuerpo = {"system_instruction": self.sistema, "contents": self.contents,
                  "tools": _HERRAMIENTAS_GEMINI}
        if final:
            # Sin quitar las herramientas (el historial ya tiene llamadas):
            # se le prohíbe llamar más y se le pide cerrar.
            cuerpo["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
            self.contents[-1]["parts"].append({"text": AVISO_PRESUPUESTO})
        base = modelo_para(0)
        modelo = self._modelo(pasos, base)
        if modelo == base:
            datos, modelo = self._base(cuerpo, base, final)
        else:
            try:
                datos = self._llamar(cuerpo, modelo, final)
            except cerebro.WebError as e:
                if self.gemini_caido:
                    raise  # Gemini ya cayó y Nemotron también: no queda nada
                _debug(f"{modelo} falló ({str(e)[:60]}...); sigo con {base}")
                if self.preferido == modelo and not self.preferido_caido:
                    self.preferido_caido = True
                    self.aviso = (AVISO_NEMOTRON_CAIDO if modelo == cerebro.modelo_nemotron()
                                  else f"({nombre_modelo(modelo)} no respondió; esta vez "
                                       f"contesté con {nombre_modelo(base)}.)\n")
                else:
                    # La escalada falló (Pro sin cuota, Nemotron caído...): sigue en el base.
                    self.pro_caido = True
                datos, modelo = self._base(cuerpo, base, final)
        self.modelos.append(modelo)
        candidatos = datos.get("candidates") or []
        contenido = (candidatos[0].get("content") or {}) if candidatos else {}
        partes = contenido.get("parts") or []
        llamadas = [(p["functionCall"].get("name"), p["functionCall"].get("args") or {})
                    for p in partes if p.get("functionCall")]
        if llamadas:
            # La respuesta del modelo vuelve TAL CUAL: Gemini 3 valida las
            # thoughtSignature de cada functionCall en el siguiente paso.
            self.contents.append({"role": "model", "parts": partes})
        texto = "".join(p.get("text", "") for p in partes
                        if p.get("text") and not p.get("thought"))
        return texto or None, llamadas

    def _llamar(self, cuerpo, modelo, final):
        if modelo != cerebro.modelo_nemotron():
            return cerebro.llamar_gemini(cuerpo, modelo)
        pedido = {"messages": _a_openai(self.sistema_publico, self.contents[self.inicio_turno:]),
                  "tools": _HERRAMIENTAS_OLLAMA}  # mismo formato OpenAI que Ollama
        if final:
            pedido["tool_choice"] = "none"
        return _de_openai(cerebro.llamar_nemotron(pedido))

    def _base(self, cuerpo, base, final):
        # El modelo base (Flash-Lite), con Nemotron de respaldo si Gemini no
        # está, agotó la cuota del día o sigue saturado (503) tras un
        # reintento. Si Nemotron también falla, sube el error ORIGINAL de
        # Gemini: main decide como siempre (cortocircuito, despachador, cuota).
        try:
            return cerebro.llamar_gemini(cuerpo, base), base
        except cerebro.WebError as e:
            error = e
        if "HTTP 503" in str(error):
            # Gemini saturado ("alta demanda"): suele pasar en segundos.
            _debug(f"{base} saturado (503); reintento en {PAUSA_503} s")
            time.sleep(PAUSA_503)
            try:
                return cerebro.llamar_gemini(cuerpo, base), base
            except cerebro.WebError as e:
                error = e
        sirve = _gemini_no_sirve_hoy(error) or "HTTP 503" in str(error)
        if (not os.environ.get("NVIDIA_API_KEY") or not sirve or self.nemotron_caido
                or self.personal):
            raise error
        nemotron = cerebro.modelo_nemotron()
        _debug(f"{base} falló ({str(error)[:60]}...); respaldo en {nemotron}")
        try:
            datos = self._llamar(cuerpo, nemotron, final)
        except cerebro.WebError:
            raise error
        self.gemini_caido = True
        return datos, nemotron

    def agregar_resultados(self, resultados):
        # Una respuesta por llamada, en el mismo orden en que se pidieron.
        # Un "ERROR: ..." no trae nada de David; un resultado real, sí.
        if any(n in PERSONALES and not str(r).startswith("ERROR") for n, r in resultados):
            self.personal = True
        self.contents.append({"role": "user", "parts": [
            {"functionResponse": {"name": n, "response": {"resultado": r}}}
            for n, r in resultados]})


class _Ollama:
    def __init__(self, sistema, mensajes):
        self.mensajes = [{"role": "system", "content": sistema}] + mensajes[1:]
        self.modelos = []

    def preguntar(self, pasos, final):
        cuerpo = {"model": cerebro.modelo_ollama(), "messages": self.mensajes, "stream": False}
        if final:
            self.mensajes.append({"role": "user", "content": AVISO_PRESUPUESTO})
        else:
            cuerpo["tools"] = _HERRAMIENTAS_OLLAMA
        datos = cerebro.llamar_ollama(cuerpo)
        self.modelos.append(cuerpo["model"])
        msg = datos.get("message") or {}
        llamadas = [((c.get("function") or {}).get("name"),
                     (c.get("function") or {}).get("arguments") or {})
                    for c in msg.get("tool_calls") or []]
        if llamadas:
            self.mensajes.append({"role": "assistant", "content": msg.get("content") or "",
                                  "tool_calls": msg.get("tool_calls")})
        return msg.get("content") or None, llamadas

    def agregar_resultados(self, resultados):
        for n, r in resultados:
            self.mensajes.append({"role": "tool", "content": r, "tool_name": n})


def _ejecutar(nombre, argumentos, ejecutores, fallos):
    # Devuelve (resultado, ok). Los fallos vuelven al modelo como texto
    # "ERROR: ..." para que reintente o lo cuente; jamás se inventa nada.
    if nombre not in HERRAMIENTAS_PERMITIDAS or nombre not in ejecutores:
        return f"ERROR: la herramienta «{nombre}» no existe o no está permitida.", False
    if fallos.get(nombre, 0) >= MAX_FALLOS_POR_HERRAMIENTA:
        return (f"ERROR: «{nombre}» ya falló {MAX_FALLOS_POR_HERRAMIENTA} veces; "
                "no se reintenta. Díselo al usuario."), False
    try:
        return str(ejecutores[nombre](**argumentos)), True
    except TypeError:
        error = f"ERROR: argumentos inválidos para «{nombre}»: {argumentos}"
    except Exception as e:  # una herramienta rota no tumba el turno
        error = f"ERROR: «{nombre}» falló: {e}"
    fallos[nombre] = fallos.get(nombre, 0) + 1
    return error, False


# Prueba en vivo (8 dic): «¿de qué color es la camisa?» no pedía la cámara,
# la puerta de ojos.py se negó bien, y aun así el modelo contestó «Miré tu
# cámara» con lo que recordaba del turno anterior. Decir que se miró solo
# vale si la herramienta capturó en ESTE turno; si no, la frase se quita.
_DICE_QUE_MIRO = re.compile(
    r"\b(?:mire|he mirado|acabo de mirar|al mirar|mirando|revise|observe|vi|veo|capture|tome)\b"
    r"[^.!?\n]{0,40}\b(?:camara|webcam|pantalla|fotograma|captura)")
_OJOS = ("ver_pantalla", "ver_camara")
NOTA_SIN_MIRAR = ("(En este mensaje no miré la cámara ni la pantalla: respondo con lo que ya "
                  "sabía. Si quieres que mire ahora, pídemelo: «mira la cámara».)")


def _plano(texto):
    texto = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in texto if unicodedata.category(c) != "Mn")


def sin_mirada_fingida(texto, hecho):
    # hecho: [(herramienta, resultado, ok)] del turno. Una captura real
    # devuelve una descripción, no "ERROR:".
    if any(n in _OJOS and ok and not r.startswith("ERROR") for n, r, ok in hecho):
        return texto
    frases = re.split(r"(?<=[.!?])\s+|\n+", texto)
    limpias = [f for f in frases if not _DICE_QUE_MIRO.search(_plano(f))]
    if len(limpias) == len(frases):
        return texto
    return (" ".join(f for f in limpias if f.strip()) + "\n" + NOTA_SIN_MIRAR).strip()


def _lo_que_hice(hecho):
    # Respuesta de emergencia construida SOLO con resultados reales.
    lineas = [f"- {n}: {r[:200]}" if ok else f"- {n}: no funcionó ({r[:120]})"
              for n, r, ok in hecho]
    return "No alcancé a terminar, pero esto es lo que hice:\n" + "\n".join(lineas)


# --- Cerebro autónomo (8 dic): Casper elige el modelo, sin botón ---
# Las herramientas cuyo resultado es personal: tras usarlas, el resto del
# turno no va a Nemotron (NVIDIA registra lo que recibe).
PERSONALES = frozenset({"correo_bandeja", "correo_buscar", "correo_leer", "correo_redactar",
                        "calendario_eventos", "calendario_buscar", "calendario_crear",
                        "drive_buscar", "drive_leer", "ver_camara", "ver_pantalla",
                        "boveda_buscar", "boveda_leer", "boveda_editar_nota", "boveda_borrar_nota",
                        # Fase 26: archivos, repos, documentos y salidas de scripts.
                        "ejecutar_python", "archivo_buscar", "archivo_leer", "archivo_escribir", "archivo_borrar",
                        "repo_rama", "repo_revisar", "documento_crear", "documento_sobrescribir",
                        # Fase 24: ventanas, portapapeles, controles y procesos dicen lo que
                        # David tiene abierto (rutas, títulos, textos). Nunca a Nemotron.
                        "brillo", "luz_nocturna", "no_molestar", "red_estado", "red_cambiar",
                        "ventana", "ventana_cerrar", "portapapeles", "procesos", "proceso_matar",
                        "ui_leer", "raton_clic", "teclado_escribir", "tecla_combo",
                        "control_pantalla"})
_PERSONAL = re.compile(r"correo|e-?mail|gmail|bandeja|calendario|agenda|evento|reunion|"
                       r"drive|documento|que sabes de mi|recuerdas|te dije|mi memoria|"
                       r"camara|webcam|mirame|pantalla|ventana|que ves|este error|lee esto|"
                       r"perfil|boveda|obsidian|\bskill\b|mis notas|"
                       # Fase 26: una ruta o un archivo de David nunca va a Nemotron.
                       r"\b[a-z]:[\\/]|archivo|carpeta|\brepo|sandbox|\bpdf\b|docx|xlsx|\bcsv\b|"
                       r"excel|\bword\b")


def usa_memoria(contexto):
    # El turno trae memoria elegida para él (no solo la de siempre).
    return any((contexto or {}).get(k) for k in ("recuerdos", "skill", "boveda"))
_PROFUNDO = re.compile(r"explica(?:me)? (?:por que|como funciona|en detalle|a fondo)|"
                       r"analiza|analisis|compara|razona|demuestra|resuelve|deriva|"
                       r"paso a paso|codigo|programacion|script|funcion|\bclase\b|\bbug\b|"
                       r"depura|debug|python|javascript|\bjava\b|\bsql\b|algoritmo|complejidad|"
                       r"sintetiza|investiga a fondo|ensayo|estrategia|disena|arquitectura")
MENSAJE_LARGO = 300  # caracteres: una petición así de larga ya es un encargo serio


def elegir_cerebro(mensaje, env=None):
    # Devuelve (proveedor, preferido): proveedor "gemini" u "ollama";
    # preferido = modelo con el que arranca el turno (None = Flash-Lite con
    # la escalada de siempre). Pura y testeable, como avatar.forma_para.
    env = os.environ if env is None else env
    forzado = env.get("CASPER_LLM", "").strip().lower()
    nemotron = env.get("NEMOTRON_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")
    # Vía de emergencia silenciosa (.env, sin interfaz): fuerza un cerebro.
    if forzado == "ollama":
        return "ollama", None
    if forzado == "nemotron":
        return "gemini", nemotron
    if forzado == "gemini":
        return "gemini", None
    # Fase 24: Terra (de pago) solo si David lo pide en el mensaje y hay clave.
    # Nunca para conversar; sin clave duerme y sigue la elección de siempre.
    if env.get("OPENAI_API_KEY") and control.pide_terra(mensaje):
        return "terra", control.MODELO_TERRA
    if not env.get("GEMINI_API_KEY"):
        return "ollama", None  # sin nube: el local
    plano = _plano(mensaje)
    if _PERSONAL.search(plano):
        return "gemini", None  # visión y datos personales: siempre Gemini
    if _PROFUNDO.search(plano) or len(plano) > MENSAJE_LARGO:
        if env.get("GEMINI_MODEL_PRO"):
            return "gemini", env["GEMINI_MODEL_PRO"]
        if env.get("NVIDIA_API_KEY"):
            return "gemini", nemotron
    return "gemini", None


def nombre_modelo(modelo):
    m = (modelo or "").lower()
    if "terra" in m:
        return "GPT-6.1 Terra (OpenAI)"
    if "nemotron" in m:
        return "Nemotron (NVIDIA)"
    if "flash-lite" in m:
        return "Gemini Flash-Lite"
    if "pro" in m and "gemini" in m:
        return "Gemini Pro"
    if "gemini" in m:
        return "Gemini"
    return f"Ollama ({modelo})" if modelo else "Ollama"


# Lo que usó el último turno: la barra superior de la cara lo muestra y el
# siguiente turno lo sabe (si David pregunta qué modelo usó, lo dice).
ultimo_turno = {"modelos": []}


def _es_sin_red(error):
    texto = str(error)
    return isinstance(error, cerebro.WebError) and "HTTP" not in texto and "JSON" not in texto


def pensar(mensaje, ejecutores, usuario, contexto=None, max_pasos=MAX_PASOS):
    # mensaje: ya normalizado. ejecutores: nombre -> función (main.EJECUTORES_LLM).
    # contexto: {"historial": [(rol, texto)...], "hechos": [texto...]}.
    # Devuelve el texto de la respuesta, o None si el modelo no dijo nada.
    # Si el modelo no está disponible ANTES de hacer nada, la excepción sube:
    # main.process_message la atrapa y responde el despachador.
    contexto = contexto or {}
    proveedor, preferido = elegir_cerebro(mensaje)
    if proveedor == "terra":
        return _turno_terra(mensaje, ejecutores)
    # Pidió Terra pero está dormido: se dice, y las capas 1-2 lo intentan.
    aviso_terra = (f"({control.AVISO_SIN_CLAVE})\n"
                   if control.pide_terra(mensaje) and not control.terra_disponible() else "")
    anterior = [nombre_modelo(m) for m in ultimo_turno["modelos"]]
    inicial = cerebro.modelo_ollama() if proveedor == "ollama" else (preferido or modelo_para(0))
    nota = (f"\nModelo: este turno lo empiezas con {nombre_modelo(inicial)}"
            + (f"; el anterior usó {', '.join(dict.fromkeys(anterior))}" if anterior else "")
            + ". Si David pregunta qué modelo usaste, dilo tal cual."
            + (f" Ahora estás en forma {avatar.NOMBRES[avatar.forma_manual['forma']]} porque "
               "David la pidió." if avatar.forma_manual["forma"] else
               " Tu forma ahora cambia sola según la tarea."))
    # El prompt del sistema se arma una sola vez por turno. El público (sin
    # hechos de la memoria) es el único que puede ver Nemotron.
    # Fase 16: preferencias y episodios también son memoria: solo en el privado.
    # Fase 25: perfil, recuerdos, skill y bóveda, igual: solo en el privado.
    sistema = cerebro.prompt_privado(usuario, contexto) + REGLAS_AGENTE + nota + vivo.nota_prompt()
    publico = cerebro._prompt_sistema(usuario, []) + REGLAS_AGENTE + nota
    mensajes = cerebro._mensajes(mensaje, usuario, contexto)
    if proveedor == "ollama":
        conv = _Ollama(sistema, mensajes)
        texto = _turno(conv, ejecutores, max_pasos)
    else:
        conv = _Gemini(sistema, mensajes, preferido, publico)
        # Fase 23: con una sesión en vivo abierta, el turno es personal desde
        # el principio: ni un paso va a Nemotron (como tras ver_camara).
        # Fase 25: igual si el turno trae recuerdos, skill o bóveda: lo usa,
        # así que va solo a Gemini (Nemotron nunca ve ese contenido).
        # Fase 28: la tarea de una regla disparada por correo, calendario, archivo o app, igual.
        conv.personal = (bool(vivo.activas()) or usa_memoria(contexto)
                         or getattr(juicio.origen, "personal", False))
        try:
            texto = _turno(conv, ejecutores, max_pasos)
        except Exception as e:
            # Sin red en modo automático: el cerebro local, si está.
            if os.environ.get("CASPER_LLM") or not _es_sin_red(e):
                raise
            _debug(f"sin red ({str(e)[:60]}); pruebo Ollama")
            try:
                conv = _Ollama(sistema, mensajes)
                texto = _turno(conv, ejecutores, max_pasos)
            except Exception:
                raise e
    ultimo_turno["modelos"] = list(conv.modelos)
    if texto and getattr(conv, "aviso", None):
        texto = conv.aviso + texto
    return aviso_terra + texto if texto else texto


def _turno_terra(mensaje, ejecutores):
    # Fase 24: David pidió Terra. La sesión ES el turno (sin pasar por Gemini)
    # y va por la puerta de juicio como cualquier herramienta.
    ultimo_turno["modelos"] = [control.MODELO_TERRA]
    _avisar([("control_pantalla", "", True)], ultimo_turno["modelos"])  # la cara: INDUSTRIAL
    sesion = ejecutores.get("control_pantalla")
    if sesion is None:
        return "ERROR: la sesión de Terra no está disponible."
    return sesion(objetivo=mensaje)


AVISO_NEMOTRON_CAIDO = "(Nemotron no respondió; esta vez contesté con Gemini.)\n"


# La cara (avatar.py) quiere saber qué hace el turno para elegir la forma
# de Casper. Se avisa tras cada paso; un fallo de la cara no toca el turno.
al_paso = None


def _avisar(hecho, modelos):
    if al_paso is not None:
        try:
            al_paso([n for n, _, _ in hecho], list(modelos))
        except Exception:
            pass


def _turno(conv, ejecutores, max_pasos):
    hecho, fallos, pasos = [], {}, 0
    while True:
        if juicio.parada.is_set():  # Fase 20: «detente» frena antes del siguiente paso
            return juicio.informe_parada()
        final = pasos >= max_pasos
        try:
            texto, llamadas = conv.preguntar(pasos, final)
        except Exception as e:
            _debug(f"paso {pasos}: el modelo falló ({str(e)[:160]})")
            if not hecho:
                raise  # nada hecho todavía: que responda el despachador
            # Ya se hicieron cosas (quizá se guardó una nota): se cuentan,
            # no se le pasa el mensaje al despachador para que las repita.
            return _lo_que_hice(hecho)
        _debug(f"paso {pasos}: {conv.modelos[-1]} -> "
               f"{[n for n, _ in llamadas] or 'respuesta final'}")
        _avisar(hecho, conv.modelos)
        if not llamadas or final:
            if texto:
                return sin_mirada_fingida(texto, hecho)
            return _lo_que_hice(hecho) if hecho else None
        resultados = []
        for nombre, argumentos in llamadas:
            if juicio.parada.is_set():
                return juicio.informe_parada()
            if pasos >= max_pasos:
                resultados.append((nombre, "ERROR: no se ejecutó, se agotó el presupuesto de pasos."))
                continue
            pasos += 1
            resultado, ok = _ejecutar(nombre, argumentos, ejecutores, fallos)
            hecho.append((nombre, resultado, ok))
            resultados.append((nombre, resultado))
        conv.agregar_resultados(resultados)
        _avisar(hecho, conv.modelos)
