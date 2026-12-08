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

import cerebro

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
    def __init__(self, sistema, mensajes, solo_nemotron=False):
        _, self.contents = cerebro.a_contents(mensajes)
        # Cerebro elegido = Nemotron (CASPER_LLM=nemotron): todos los pasos van
        # ahí. Si falla una vez, el resto del turno va en Gemini y se dice.
        self.solo_nemotron = solo_nemotron
        self.nemotron_caido = False
        self.sistema = {"parts": [{"text": sistema}]}
        self.modelos = []  # qué modelo respondió cada paso (para depurar y probar)
        self.pro_caido = False  # si la escalada (Pro o Nemotron) falla una vez, no se reintenta
        self.gemini_caido = False  # respaldo activo: el resto del turno va en Nemotron

    def preguntar(self, pasos, final):
        cuerpo = {"system_instruction": self.sistema, "contents": self.contents,
                  "tools": _HERRAMIENTAS_GEMINI}
        if final:
            # Sin quitar las herramientas (el historial ya tiene llamadas):
            # se le prohíbe llamar más y se le pide cerrar.
            cuerpo["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
            self.contents[-1]["parts"].append({"text": AVISO_PRESUPUESTO})
        base = modelo_para(0)
        modelo = base if self.pro_caido else modelo_para(pasos)
        if self.gemini_caido or (self.solo_nemotron and not self.nemotron_caido):
            modelo = cerebro.modelo_nemotron()
        if self.solo_nemotron and not self.nemotron_caido and not self.gemini_caido:
            try:
                datos = self._llamar(cuerpo, modelo, final)
            except cerebro.WebError as e:
                _debug(f"{modelo} falló ({str(e)[:60]}...); el turno sigue en {base}")
                self.nemotron_caido = True
                datos, modelo = self._base(cuerpo, base, final)
        elif modelo == base:
            datos, modelo = self._base(cuerpo, base, final)
        else:
            try:
                datos = self._llamar(cuerpo, modelo, final)
            except cerebro.WebError as e:
                if self.gemini_caido:
                    raise  # Gemini ya cayó y Nemotron también: no queda nada
                # La escalada falló (Pro sin cuota, Nemotron caído...): el turno sigue en el base.
                _debug(f"{modelo} falló ({str(e)[:60]}...); sigo con {base}")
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
        pedido = {"messages": _a_openai(self.sistema["parts"][0]["text"], self.contents),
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
        if not os.environ.get("NVIDIA_API_KEY") or not sirve or self.nemotron_caido:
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


def pensar(mensaje, ejecutores, usuario, contexto=None, max_pasos=MAX_PASOS):
    # mensaje: ya normalizado. ejecutores: nombre -> función (main.EJECUTORES_LLM).
    # contexto: {"historial": [(rol, texto)...], "hechos": [texto...]}.
    # Devuelve el texto de la respuesta, o None si el modelo no dijo nada.
    # Si el modelo no está disponible ANTES de hacer nada, la excepción sube:
    # main.process_message la atrapa y responde el despachador.
    contexto = contexto or {}
    # El prompt del sistema se arma una sola vez por turno.
    sistema = cerebro._prompt_sistema(usuario, contexto.get("hechos") or []) + REGLAS_AGENTE
    mensajes = cerebro._mensajes(mensaje, usuario, contexto)
    proveedor = os.environ.get("CASPER_LLM", "ollama").lower()
    if proveedor in ("gemini", "nemotron"):
        conv = _Gemini(sistema, mensajes, solo_nemotron=proveedor == "nemotron")
    else:
        conv = _Ollama(sistema, mensajes)
    texto = _turno(conv, ejecutores, max_pasos)
    if texto and getattr(conv, "nemotron_caido", False):
        texto = AVISO_NEMOTRON_CAIDO + texto
    return texto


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
            if pasos >= max_pasos:
                resultados.append((nombre, "ERROR: no se ejecutó, se agotó el presupuesto de pasos."))
                continue
            pasos += 1
            resultado, ok = _ejecutar(nombre, argumentos, ejecutores, fallos)
            hecho.append((nombre, resultado, ok))
            resultados.append((nombre, resultado))
        conv.agregar_resultados(resultados)
        _avisar(hecho, conv.modelos)
