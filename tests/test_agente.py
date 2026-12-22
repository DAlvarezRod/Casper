# Pruebas del bucle agente (Fase 12). El modelo real nunca se llama:
# cerebro.post_json se reemplaza por respuestas guionizadas, y el
# conftest ya bloquea la red por si alguna prueba se olvida de hacerlo.
import copy
import json

import pytest

import agente
import cerebro
import main
from web import WebError

EXCLUIDAS = {"apagar", "reiniciar", "bloquear", "decir", "voz", "escuchar", "salir"}
USUARIO = {"nombre": "David Prueba"}


# --- Ayudas: un Gemini y un Ollama de mentira ---

def _llamada(nombre, args=None, firma="firma"):
    return {"candidates": [{"content": {"role": "model", "parts": [
        {"functionCall": {"name": nombre, "args": args or {}}, "thoughtSignature": firma}]}}]}


def _texto(t):
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": t}]}}]}


def _guion(monkeypatch, respuestas, proveedor="gemini"):
    # Cada llamada al modelo consume la siguiente respuesta (la última se
    # repite). Devuelve la lista de (url, cuerpo) que recibió el "modelo".
    recibidas = []

    def _post(url, cuerpo, timeout=None):
        recibidas.append((url, copy.deepcopy(cuerpo)))
        r = respuestas[min(len(recibidas), len(respuestas)) - 1]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", proveedor)
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")
    return recibidas


def _ejecutores(registro, **extra):
    base = {
        "ver_notas": lambda: "1. Física: repasar cinemática",
        "ver_tareas": lambda: "1. [ ] taller de Física",
        "nota": lambda texto: f"Nota guardada: {texto}",
        "hora": lambda: "Son las 10:00",
        "wikipedia": lambda tema: f"Resumen de {tema}",
    }
    base.update(extra)
    # Cada ejecución queda registrada: así se ve qué corrió de verdad.
    return {n: (lambda f, n: lambda **kw: registro.append((n, kw)) or f(**kw))(f, n)
            for n, f in base.items()}


def _respuestas_funcionales(cuerpo):
    return [p["functionResponse"] for c in cuerpo["contents"] for p in c["parts"]
            if "functionResponse" in p]


# --- El bucle ---

def test_plan_de_dos_pasos_encadena_herramientas(monkeypatch):
    recibidas = _guion(monkeypatch, [
        _llamada("ver_notas", firma="A"),
        _llamada("nota", {"texto": "Drill de Física: 5 ejercicios"}, firma="B"),
        _texto("Revisé tus notas de Física y guardé un drill de 5 ejercicios."),
    ])
    registro = []
    r = agente.pensar("preparame para el examen de fisica", _ejecutores(registro), USUARIO)
    assert r == "Revisé tus notas de Física y guardé un drill de 5 ejercicios."
    assert registro == [("ver_notas", {}), ("nota", {"texto": "Drill de Física: 5 ejercicios"})]
    assert len(recibidas) == 3
    # El resultado REAL de cada herramienta vuelve al modelo...
    ultimo = recibidas[2][1]
    assert [f["response"]["resultado"] for f in _respuestas_funcionales(ultimo)] == [
        "1. Física: repasar cinemática", "Nota guardada: Drill de Física: 5 ejercicios"]
    # ...y las firmas de pensamiento de Gemini 3 vuelven tal cual, en orden.
    firmas = [p.get("thoughtSignature") for c in ultimo["contents"] if c["role"] == "model"
              for p in c["parts"]]
    assert firmas == ["A", "B"]


def test_presupuesto_corta_el_bucle_y_responde(monkeypatch):
    # Un modelo que nunca termina: pide herramientas sin parar.
    recibidas = _guion(monkeypatch, [_llamada("hora")] * 5 + [_texto("Llegué al límite; son las 10:00.")])
    registro = []
    r = agente.pensar("algo eterno", _ejecutores(registro), USUARIO)
    assert r == "Llegué al límite; son las 10:00."
    assert len(registro) == agente.MAX_PASOS == 5
    assert len(recibidas) == 6  # 5 pasos + la respuesta final forzada
    final = recibidas[-1][1]
    assert final["toolConfig"] == {"functionCallingConfig": {"mode": "NONE"}}
    assert agente.AVISO_PRESUPUESTO in str(final["contents"][-1])


def test_presupuesto_sin_texto_final_cuenta_lo_que_hizo(monkeypatch):
    # Aunque el modelo se quede mudo al final, Casper nunca se queda callado.
    _guion(monkeypatch, [_llamada("hora")] * 2 + [{"candidates": []}])
    r = agente.pensar("x", _ejecutores([]), USUARIO, max_pasos=2)
    assert r.startswith("No alcancé a terminar")
    assert r.count("hora: Son las 10:00") == 2


def test_prompt_y_herramientas_se_construyen_una_vez_por_turno(monkeypatch):
    recibidas = _guion(monkeypatch, [_llamada("hora"), _llamada("hora"), _texto("listo")])
    agente.pensar("x", _ejecutores([]), USUARIO)
    sistemas = {c["system_instruction"]["parts"][0]["text"] for _, c in recibidas}
    assert len(sistemas) == 1  # mismo prefijo en todos los pasos (listo para caché)
    assert all(c["tools"] == agente._HERRAMIENTAS_GEMINI for _, c in recibidas)


def test_fallo_a_mitad_de_plan_cuenta_lo_hecho_sin_repetir(monkeypatch):
    _guion(monkeypatch, [_llamada("nota", {"texto": "plan"}), WebError("sin conexión")])
    registro = []
    r = agente.pensar("x", _ejecutores(registro), USUARIO)
    assert registro == [("nota", {"texto": "plan"})]  # se guardó UNA vez
    assert "Nota guardada: plan" in r


# --- Escalada a Pro ---

def test_regla_de_escalada_pura():
    env = {"GEMINI_MODEL": "flash", "GEMINI_MODEL_PRO": "pro"}
    assert [agente.modelo_para(p, env) for p in range(5)] == ["flash", "flash", "pro", "pro", "pro"]
    sin_pro = {"GEMINI_MODEL": "flash"}
    assert {agente.modelo_para(p, sin_pro) for p in range(5)} == {"flash"}
    assert agente.modelo_para(4, {}) == "gemini-3.5-flash-lite"  # defecto de siempre


def _modelos_usados(recibidas):
    return [url.split("/models/")[1].split(":")[0] for url, _ in recibidas]


def test_escala_a_pro_desde_el_tercer_paso(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL_PRO", "gemini-3.1-pro-preview")
    recibidas = _guion(monkeypatch, [_llamada("ver_notas"), _llamada("ver_tareas"),
                                      _llamada("nota", {"texto": "plan"}), _texto("hecho")])
    agente.pensar("plan", _ejecutores([]), USUARIO)
    assert _modelos_usados(recibidas) == ["gemini-3.5-flash-lite", "gemini-3.5-flash-lite",
                                          "gemini-3.1-pro-preview", "gemini-3.1-pro-preview"]


def test_sin_pro_configurado_no_escala(monkeypatch):
    recibidas = _guion(monkeypatch, [_llamada("ver_notas"), _llamada("ver_tareas"),
                                      _llamada("nota", {"texto": "plan"}), _texto("hecho")])
    agente.pensar("plan", _ejecutores([]), USUARIO)
    assert set(_modelos_usados(recibidas)) == {"gemini-3.5-flash-lite"}


def test_pro_sin_cuota_sigue_en_el_modelo_base(monkeypatch):
    # gemini-3.1-pro-preview existe, pero en el plan gratis su cuota es 0 (429).
    monkeypatch.setenv("GEMINI_MODEL_PRO", "gemini-3.1-pro-preview")
    recibidas = []

    def _post(url, cuerpo, timeout=None):
        recibidas.append((url, cuerpo))
        if "pro" in url:
            raise WebError("HTTP 429 limit: 0")
        return [_llamada("ver_notas"), _llamada("ver_tareas"), _texto("listo")][
            min(sum("pro" not in u for u, _ in recibidas), 3) - 1]

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert agente.pensar("plan", _ejecutores([]), USUARIO) == "listo"
    assert _modelos_usados(recibidas)[-2:] == ["gemini-3.1-pro-preview", "gemini-3.5-flash-lite"]


def test_pro_caido_no_se_reintenta_en_cada_paso(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL_PRO", "gemini-3.1-pro-preview")
    guion = iter([_llamada("ver_notas"), _llamada("ver_tareas"), _llamada("hora"),
                  _llamada("hora"), _texto("listo")])
    urls = []

    def _post(url, cuerpo, timeout=None):
        urls.append(url)
        if "pro" in url:
            raise WebError("HTTP 429 limit: 0")
        return next(guion)

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert agente.pensar("plan largo", _ejecutores([]), USUARIO) == "listo"
    assert sum("pro" in u for u in urls) == 1  # se probó una vez, no en cada paso


# --- Herramientas que fallan ---

def test_herramienta_que_falla_una_vez_se_reintenta(monkeypatch):
    intentos = []

    def clima(ciudad):
        intentos.append(ciudad)
        if len(intentos) == 1:
            raise RuntimeError("servicio caído")
        return f"Clima en {ciudad}: 19°C"

    recibidas = _guion(monkeypatch, [_llamada("clima", {"ciudad": "Bogota"}),
                                      _llamada("clima", {"ciudad": "Bogotá"}),
                                      _texto("En Bogotá hay 19°C.")])
    r = agente.pensar("clima", _ejecutores([], clima=clima), USUARIO)
    assert r == "En Bogotá hay 19°C."
    resultados = [f["response"]["resultado"] for f in _respuestas_funcionales(recibidas[-1][1])]
    assert resultados[0].startswith("ERROR") and "servicio caído" in resultados[0]
    assert resultados[1] == "Clima en Bogotá: 19°C"


def test_herramienta_rota_no_se_reintenta_sin_fin_ni_se_inventa(monkeypatch):
    intentos = []

    def clima(ciudad):
        intentos.append(ciudad)
        raise RuntimeError("servicio caído")

    recibidas = _guion(monkeypatch, [_llamada("clima", {"ciudad": "Bogota"})] * 3
                       + [_texto("No pude consultar el clima: el servicio está caído.")])
    r = agente.pensar("clima", _ejecutores([], clima=clima), USUARIO)
    assert len(intentos) == 2  # el original + un reintento; el tercero no corre
    assert "No pude" in r
    resultados = [f["response"]["resultado"] for f in _respuestas_funcionales(recibidas[-1][1])]
    assert all(x.startswith("ERROR") for x in resultados)  # ningún resultado inventado


# --- Seguridad ---

def test_herramientas_excluidas_no_estan_en_el_bucle():
    nombres = {d["name"] for d in agente._HERRAMIENTAS_GEMINI[0]["functionDeclarations"]}
    assert nombres == agente.HERRAMIENTAS_PERMITIDAS
    # Fase 13: las 24 de siempre + exactamente las de los conectores, nada más.
    # Fase 14: + investigar (una sola herramienta nueva).
    # Fase 15: + ver_pantalla y ver_camara (dos nuevas, nada más).
    import conectores
    # + bóveda (Fase 25) + motor de ejecución (Fase 26: 8) + archivo_buscar
    # + control de la computadora (Fase 24: 15, abrir_app ya existía).
    assert len(nombres) == 24 + len(conectores.definiciones()) + 1 + 2 + 5 + 8 + 1 + 15
    assert {"investigar", "ver_pantalla", "ver_camara"} <= nombres
    assert not nombres & EXCLUIDAS
    assert not {t["function"]["name"] for t in agente._HERRAMIENTAS_OLLAMA} & EXCLUIDAS


def test_el_modelo_no_puede_ejecutar_una_excluida(monkeypatch):
    # Aunque el modelo la pida y alguien la pase en los ejecutores, no corre.
    apagados = []
    recibidas = _guion(monkeypatch, [_llamada("apagar"), _texto("No puedo apagar el equipo.")])
    agente.pensar("apaga todo", {"apagar": lambda: apagados.append(1)}, USUARIO)
    assert apagados == []
    assert _respuestas_funcionales(recibidas[-1][1])[0]["response"]["resultado"].startswith("ERROR")


# --- Ollama: el mismo bucle, offline ---

def test_bucle_con_ollama(monkeypatch):
    def _llamada_ollama(nombre, args):
        return {"message": {"role": "assistant", "content": "",
                            "tool_calls": [{"function": {"name": nombre, "arguments": args}}]}}

    recibidas = _guion(monkeypatch, [_llamada_ollama("ver_tareas", {}),
                                      _llamada_ollama("tarea", {"texto": "repasar Física"}),
                                      {"message": {"role": "assistant", "content": "Listo."}}],
                       proveedor="ollama")
    registro = []
    r = agente.pensar("organiza fisica", _ejecutores(registro, tarea=lambda texto: "ok"), USUARIO)
    assert r == "Listo."
    assert [n for n, _ in registro] == ["ver_tareas", "tarea"]
    herramientas = [m for m in recibidas[-1][1]["messages"] if m["role"] == "tool"]
    assert [m["tool_name"] for m in herramientas] == ["ver_tareas", "tarea"]
    assert all("localhost:11434" in url for url, _ in recibidas)


# --- El bucle primero, el despachador de respaldo (main.process_message) ---

def _sin_memoria(monkeypatch):
    monkeypatch.setattr(main.memoria, "obtener_historial", lambda n: [])
    monkeypatch.setattr(main.memoria, "listar_hechos", lambda: [])


def test_el_bucle_responde_primero(monkeypatch):
    _sin_memoria(monkeypatch)
    _guion(monkeypatch, [_llamada("hora"), _texto("Son las 10:00, David.")])
    assert main.process_message("que hora es") == "Son las 10:00, David."


def test_sin_red_responde_el_despachador(monkeypatch):
    # El conftest bloquea la red: el bucle falla y "qué hora es" sigue
    # respondiendo offline, igual que antes, sin mostrar ningún error.
    _sin_memoria(monkeypatch)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert main.process_message("que hora es").startswith("Son las")


def test_si_el_bucle_explota_responde_el_despachador(monkeypatch):
    _sin_memoria(monkeypatch)

    def _roto(*a, **k):
        raise RuntimeError("lo que sea")

    monkeypatch.setattr(agente, "pensar", _roto)
    assert main.process_message("que hora es").startswith("Son las")


def test_429_cae_al_despachador_en_silencio(monkeypatch):
    _sin_memoria(monkeypatch)
    _guion(monkeypatch, [WebError("HTTP 429 PerMinute")])
    assert main.process_message("fecha").startswith("Hoy es")


def test_regresion_te_estoy_mejorando_no_da_la_hora(monkeypatch):
    # Error real: el despachador leía "ahora" como "hora" y contestaba
    # "Son las 09:44". Con el modelo disponible, el modelo decide primero.
    _sin_memoria(monkeypatch)
    recibidas = _guion(monkeypatch, [_texto("¡Gracias! Me encanta que me mejores.")])
    for frase in ("te estoy mejorando", "te estoy mejorando ahora"):
        r = main.process_message(main.normalize_text(frase))
        assert "Son las" not in r
        assert r == "¡Gracias! Me encanta que me mejores."
    assert len(recibidas) == 2


def test_comandos_solo_humanos_no_pasan_por_el_bucle(monkeypatch):
    # salir, la confirmación de un apagado y la memoria van directo al
    # despachador: el modelo no debe poder interceptarlos.
    _sin_memoria(monkeypatch)
    pensados = []
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: pensados.append(a[0]) or "INTERCEPTADO")
    assert main.process_message("salir") == "salir"
    assert main.process_message("no") != "INTERCEPTADO"
    assert main.process_message("ayuda") != "INTERCEPTADO"
    assert pensados == []
    assert main.process_message("hola") == "INTERCEPTADO"  # lo demás sí razona


# --- Cortocircuito: tras un fallo de conexión, 60 s directo al despachador ---

def _reloj_falso(monkeypatch, inicio=1000.0):
    # Tiempo simulado: avanzar es sumar a ahora[0], sin esperas reales.
    ahora = [inicio]
    monkeypatch.setattr(main, "_reloj", lambda: ahora[0])
    return ahora


def _contar_intentos(monkeypatch):
    # Envuelve agente.pensar para contar cuántas veces se intentó el bucle.
    intentos = []
    original = agente.pensar
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: intentos.append(1) or original(*a, **k))
    return intentos


def test_clasificacion_de_fallos_de_conexion():
    assert main._es_fallo_de_conexion(WebError("No hay conexión a internet o el servicio no responde."))
    assert main._es_fallo_de_conexion(WebError("El servicio tardó demasiado en responder."))
    assert main._es_fallo_de_conexion(WebError("Falta GEMINI_API_KEY."))
    # La respuesta llegó: no es un problema de conexión.
    assert not main._es_fallo_de_conexion(WebError("El servicio devolvió un error (HTTP 429). Detalle: ..."))
    assert not main._es_fallo_de_conexion(WebError("El servicio respondió algo que no entiendo (no era JSON)."))
    assert not main._es_fallo_de_conexion(RuntimeError("un bug"))


def test_sin_red_salta_el_bucle_durante_60_segundos(monkeypatch):
    _sin_memoria(monkeypatch)
    ahora = _reloj_falso(monkeypatch)
    intentos = _contar_intentos(monkeypatch)
    _guion(monkeypatch, [WebError("No hay conexión a internet o el servicio no responde.")])
    assert main.process_message("que hora es").startswith("Son las")
    assert len(intentos) == 1
    ahora[0] += 30
    assert main.process_message("que hora es").startswith("Son las")  # igual responde...
    ahora[0] += 29.9
    main.process_message("fecha")
    assert len(intentos) == 1  # ...pero sin volver a intentar el bucle
    ahora[0] += 0.1  # ya pasaron 60 s
    main.process_message("fecha")
    assert len(intentos) == 2


def test_timeout_y_falta_de_clave_abren_el_cortocircuito(monkeypatch):
    _sin_memoria(monkeypatch)
    _reloj_falso(monkeypatch)
    intentos = _contar_intentos(monkeypatch)
    _guion(monkeypatch, [WebError("El servicio tardó demasiado en responder.")])
    main.process_message("fecha")
    main.process_message("fecha")
    assert len(intentos) == 1

    main._cortocircuito["desde"] = None
    monkeypatch.delenv("GEMINI_API_KEY")  # CASPER_LLM=gemini sin clave
    main.process_message("fecha")
    main.process_message("fecha")
    assert len(intentos) == 2


def test_un_intento_que_funciona_resetea_el_cortocircuito(monkeypatch):
    _sin_memoria(monkeypatch)
    ahora = _reloj_falso(monkeypatch)
    intentos = _contar_intentos(monkeypatch)
    _guion(monkeypatch, [WebError("No hay conexión a internet o el servicio no responde."),
                         _texto("Volví."), WebError("No hay conexión a internet o el servicio no responde.")])
    main.process_message("hola")
    assert main._cortocircuito["desde"] == 1000.0
    ahora[0] += 61
    assert main.process_message("hola") == "Volví."
    assert main._cortocircuito["desde"] is None  # cerrado de nuevo
    # Cerrado: el siguiente mensaje vuelve a intentar el bucle sin esperar.
    ahora[0] += 1
    main.process_message("fecha")
    assert len(intentos) == 3
    assert main._cortocircuito["desde"] == 1062.0  # el nuevo fallo lo reabre


def test_429_y_errores_que_no_son_de_red_no_abren_el_cortocircuito(monkeypatch):
    _sin_memoria(monkeypatch)
    _reloj_falso(monkeypatch)
    intentos = _contar_intentos(monkeypatch)
    _guion(monkeypatch, [WebError("El servicio devolvió un error (HTTP 429). Detalle: PerMinute")])
    main.process_message("fecha")
    main.process_message("fecha")
    assert len(intentos) == 2
    assert main._cortocircuito["desde"] is None

    def _roto(*a, **k):
        raise RuntimeError("un bug")

    monkeypatch.setattr(agente, "pensar", _roto)
    assert main.process_message("fecha").startswith("Hoy es")
    assert main._cortocircuito["desde"] is None


# --- Nemotron (NVIDIA): escalada y respaldo del cerebro por niveles ---

NEMO = "nvidia/nemotron-3-ultra-550b-a55b"


def _nemo_llamada(nombre, args):
    # Formato OpenAI: los argumentos llegan como texto JSON.
    return {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [
        {"id": "x1", "type": "function",
         "function": {"name": nombre, "arguments": json.dumps(args)}}]}}]}


def _nemo_texto(t):
    return {"choices": [{"message": {"role": "assistant", "content": t}}]}


def _red(monkeypatch, gemini, nemotron, clave=True, pro=None):
    # Gemini y Nemotron de mentira, cada uno con su guion. Devuelve la lista
    # de (quién, cuerpo, cabeceras) en el orden en que se llamaron.
    llamadas, guiones = [], {"gemini": list(gemini), "nemotron": list(nemotron)}

    def _post(url, cuerpo, headers=None, timeout=None):
        quien = "nemotron" if "nvidia.com" in url else "gemini"
        modelo = cuerpo.get("model") if quien == "nemotron" else url.split("/models/")[1].split(":")[0]
        llamadas.append((quien, modelo, copy.deepcopy(cuerpo), headers))
        guion = guiones[quien]
        r = guion.pop(0) if len(guion) > 1 else guion[0]
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    if clave:
        monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-prueba")
    if pro:
        monkeypatch.setenv("GEMINI_MODEL_PRO", pro)
    return llamadas


SIN_RED = WebError("No hay conexión a internet o el servicio no responde.")
CUOTA_DIA = WebError("El servicio devolvió un error (HTTP 429). Detalle: GenerateRequestsPerDayPerProject")


def test_regla_de_escalada_con_nemotron():
    assert agente.modelo_para(2, {"GEMINI_MODEL_PRO": "pro", "NVIDIA_API_KEY": "k"}) == "pro"
    assert agente.modelo_para(2, {"NVIDIA_API_KEY": "k"}) == NEMO
    assert agente.modelo_para(1, {"NVIDIA_API_KEY": "k"}) == "gemini-3.5-flash-lite"
    assert agente.modelo_para(2, {}) == "gemini-3.5-flash-lite"


def test_nemotron_interpreta_tool_calls_y_recibe_el_historial_en_formato_openai(monkeypatch):
    registro = []
    llamadas = _red(monkeypatch, [_llamada("ver_notas"), _llamada("ver_tareas")],
                    [_nemo_llamada("nota", {"texto": "plan de física"}), _nemo_texto("Listo, David.")])
    assert agente.pensar("plan", _ejecutores(registro), USUARIO) == "Listo, David."
    assert [(q, m) for q, m, _, _ in llamadas] == [
        ("gemini", "gemini-3.5-flash-lite"), ("gemini", "gemini-3.5-flash-lite"),
        ("nemotron", NEMO), ("nemotron", NEMO)]
    # El tool_call de Nemotron se ejecutó con sus argumentos ya convertidos.
    assert registro[-1] == ("nota", {"texto": "plan de física"})
    _, _, cuerpo, cabeceras = llamadas[2]
    assert cabeceras == {"Authorization": "Bearer nvapi-prueba"}
    assert cuerpo["chat_template_kwargs"] == {"enable_thinking": False}
    nombres = {t["function"]["name"] for t in cuerpo["tools"]}
    assert nombres == agente.HERRAMIENTAS_PERMITIDAS and not nombres & EXCLUIDAS
    roles = [m["role"] for m in cuerpo["messages"]]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "tool"]
    assert cuerpo["messages"][3]["content"] == "1. Física: repasar cinemática"
    ids = [m["tool_calls"][0]["id"] for m in cuerpo["messages"] if m.get("tool_calls")]
    assert ids == [m["tool_call_id"] for m in cuerpo["messages"] if m["role"] == "tool"]
    # El paso siguiente lleva la respuesta de la herramienta con su id.
    ultimo = llamadas[3][2]["messages"]
    assert ultimo[-2]["tool_calls"][0]["function"]["name"] == "nota"
    assert ultimo[-1] == {"role": "tool", "tool_call_id": ultimo[-2]["tool_calls"][0]["id"],
                          "content": "Nota guardada: plan de física"}


def test_nemotron_con_razonamiento_encendido(monkeypatch):
    monkeypatch.setenv("NEMOTRON_THINKING", "1")
    llamadas = _red(monkeypatch, [SIN_RED], [_nemo_texto("hola")])
    agente.pensar("hola", _ejecutores([]), USUARIO)
    assert llamadas[-1][2]["chat_template_kwargs"] == {"enable_thinking": True}


def test_con_pro_puesto_escala_a_pro_y_no_a_nemotron(monkeypatch):
    llamadas = _red(monkeypatch, [_llamada("ver_notas"), _llamada("ver_tareas"), _texto("ok")],
                    [_nemo_texto("no debería")], pro="gemini-3.1-pro-preview")
    assert agente.pensar("plan", _ejecutores([]), USUARIO) == "ok"
    assert [m for _, m, _, _ in llamadas][-1] == "gemini-3.1-pro-preview"
    assert all(q == "gemini" for q, *_ in llamadas)


def test_sin_clave_no_escala_y_todo_va_en_flash_lite(monkeypatch):
    llamadas = _red(monkeypatch, [_llamada("ver_notas"), _llamada("ver_tareas"), _texto("ok")],
                    [_nemo_texto("no debería")], clave=False)
    assert agente.pensar("plan", _ejecutores([]), USUARIO) == "ok"
    assert {m for _, m, _, _ in llamadas} == {"gemini-3.5-flash-lite"}


def test_nemotron_falla_al_escalar_y_el_turno_sigue_en_flash_lite(monkeypatch):
    llamadas = _red(monkeypatch, [_llamada("ver_notas"), _llamada("ver_tareas"),
                                  _llamada("hora"), _texto("listo")], [SIN_RED])
    assert agente.pensar("plan", _ejecutores([]), USUARIO) == "listo"
    quienes = [q for q, *_ in llamadas]
    assert quienes == ["gemini", "gemini", "nemotron", "gemini", "gemini"]  # una sola vez


def test_gemini_sin_red_responde_nemotron_y_no_el_despachador(monkeypatch):
    _sin_memoria(monkeypatch)
    _red(monkeypatch, [SIN_RED], [_nemo_texto("Hoy es lunes, David (desde Nemotron).")])
    assert main.process_message("fecha") == "Hoy es lunes, David (desde Nemotron)."
    assert main._cortocircuito["desde"] is None  # Nemotron respondió: no se abre


def test_cuota_diaria_agotada_responde_nemotron(monkeypatch):
    _sin_memoria(monkeypatch)
    llamadas = _red(monkeypatch, [CUOTA_DIA], [_nemo_llamada("hora", {}), _nemo_texto("Son las 10:00.")])
    assert main.process_message("que hora es") == "Son las 10:00."
    assert [q for q, *_ in llamadas] == ["gemini", "nemotron", "nemotron"]  # no vuelve a Gemini


def test_429_por_minuto_no_usa_nemotron(monkeypatch):
    _sin_memoria(monkeypatch)
    llamadas = _red(monkeypatch, [WebError("HTTP 429 PerMinute")], [_nemo_texto("no debería")])
    assert main.process_message("fecha").startswith("Hoy es")
    assert all(q == "gemini" for q, *_ in llamadas)


def test_ambos_caen_responde_el_despachador_y_se_abre_el_cortocircuito(monkeypatch):
    _sin_memoria(monkeypatch)
    _reloj_falso(monkeypatch)
    _red(monkeypatch, [SIN_RED], [WebError("El servicio devolvió un error (HTTP 503).")])
    assert main.process_message("fecha").startswith("Hoy es")
    # El error que decide es el de Gemini (sin red): el cortocircuito se abre igual que hoy.
    assert main._cortocircuito["desde"] == 1000.0


def test_cuota_diaria_y_nemotron_caido_cae_como_hoy(monkeypatch):
    _sin_memoria(monkeypatch)
    _red(monkeypatch, [CUOTA_DIA], [SIN_RED])
    with pytest.raises(WebError, match="PerDay"):
        agente.pensar("hola", _ejecutores([]), USUARIO)  # sube el 429 original de Gemini


def test_sin_clave_gemini_caido_no_toca_nemotron(monkeypatch):
    _sin_memoria(monkeypatch)
    _reloj_falso(monkeypatch)
    llamadas = _red(monkeypatch, [SIN_RED], [_nemo_texto("no debería")], clave=False)
    assert main.process_message("fecha").startswith("Hoy es")
    assert all(q == "gemini" for q, *_ in llamadas)
    assert main._cortocircuito["desde"] == 1000.0


def test_nemotron_recibe_todas_las_herramientas_del_bucle(monkeypatch):
    # Las base, las de los conectores (Fase 13) e investigar (Fase 14): las
    # mismas que Gemini, nada menos.
    import conectores
    llamadas = _red(monkeypatch, [SIN_RED], [_nemo_texto("hola")])
    agente.pensar("hola", _ejecutores([]), USUARIO)
    nemotron = {t["function"]["name"] for t in llamadas[-1][2]["tools"]}
    gemini = {f["name"] for f in agente._HERRAMIENTAS_GEMINI[0]["functionDeclarations"]}
    assert nemotron == gemini == agente.HERRAMIENTAS_PERMITIDAS
    assert {d["nombre"] for d in conectores.definiciones()} <= nemotron
    assert {"investigar", "wikipedia", "correo_leer", "calendario_eventos",
            "musica_reproducir", "github_issues", "drive_leer",
            "ver_pantalla", "ver_camara"} <= nemotron  # Fase 15
    # + 5 de la bóveda (Fase 25) + 8 del motor de ejecución (Fase 26) + archivo_buscar
    # + 15 de control (Fase 24). Nemotron ve sus NOMBRES; sus resultados son PERSONALES.
    assert len(nemotron) == len(cerebro.DEFINICIONES_HERRAMIENTAS) == 75


# --- Gemini saturado (HTTP 503): un reintento y, si persiste, Nemotron ---

SATURADO = WebError('El servicio devolvió un error (HTTP 503). Detalle: "status": "UNAVAILABLE"')


def _pausas(monkeypatch):
    # Sin esperas reales: se anota cuánto habría dormido.
    dormido = []
    monkeypatch.setattr(agente.time, "sleep", dormido.append)
    return dormido


def test_503_una_vez_se_reintenta_y_responde_gemini(monkeypatch):
    _sin_memoria(monkeypatch)
    dormido = _pausas(monkeypatch)
    llamadas = _red(monkeypatch, [SATURADO, _texto("Hola, David.")], [_nemo_texto("no debería")])
    assert main.process_message("hola") == "Hola, David."
    assert [q for q, *_ in llamadas] == ["gemini", "gemini"]
    assert dormido == [agente.PAUSA_503]  # una pausa corta, una sola vez


def test_503_persistente_con_clave_responde_nemotron(monkeypatch):
    _sin_memoria(monkeypatch)
    _reloj_falso(monkeypatch)
    dormido = _pausas(monkeypatch)
    llamadas = _red(monkeypatch, [SATURADO], [_nemo_texto("Hola, David (Nemotron).")])
    assert main.process_message("hola") == "Hola, David (Nemotron)."
    assert [q for q, *_ in llamadas] == ["gemini", "gemini", "nemotron"]
    assert len(dormido) == 1 and main._cortocircuito["desde"] is None


def test_503_persistente_sin_clave_cae_al_despachador_como_hoy(monkeypatch):
    _sin_memoria(monkeypatch)
    _reloj_falso(monkeypatch)
    _pausas(monkeypatch)
    llamadas = _red(monkeypatch, [SATURADO], [_nemo_texto("no debería")], clave=False)
    assert main.process_message("fecha").startswith("Hoy es")
    assert [q for q, *_ in llamadas] == ["gemini", "gemini"]  # un reintento, no más
    assert main._cortocircuito["desde"] is None  # un 503 es HTTP: no abre el cortocircuito


def test_503_persistente_y_nemotron_caido_sube_el_503_original(monkeypatch):
    _pausas(monkeypatch)
    _red(monkeypatch, [SATURADO], [WebError("El servicio devolvió un error (HTTP 500).")])
    with pytest.raises(WebError, match="HTTP 503"):
        agente.pensar("hola", _ejecutores([]), USUARIO)


# --- Nemotron como cerebro elegido (CASPER_LLM=nemotron, «Cambiar cerebro») ---

def test_con_nemotron_elegido_todos_los_pasos_van_a_nemotron(monkeypatch, tmp_path):
    llamadas = _red(monkeypatch, [_texto("no debería llamarse")],
                    [_nemo_llamada("hora", {}), _nemo_texto("Son las 10:00, David.")])
    monkeypatch.setenv("CASPER_LLM", "nemotron")
    registro = []
    r = agente.pensar("que hora es", _ejecutores(registro), USUARIO)
    assert r == "Son las 10:00, David."
    assert registro == [("hora", {})]
    assert [(q, m) for q, m, *_ in llamadas] == [("nemotron", NEMO), ("nemotron", NEMO)]


def test_nemotron_elegido_que_falla_cae_a_gemini_y_lo_dice(monkeypatch):
    llamadas = _red(monkeypatch, [_texto("Son las 10:00.")],
                    [WebError("El servicio devolvió un error (HTTP 500).")])
    monkeypatch.setenv("CASPER_LLM", "nemotron")
    r = agente.pensar("que hora es", _ejecutores([]), USUARIO)
    assert r == agente.AVISO_NEMOTRON_CAIDO + "Son las 10:00."
    assert r.startswith("(Nemotron no respondió; esta vez contesté con Gemini.)")
    assert [q for q, *_ in llamadas] == ["nemotron", "gemini"]  # una vez y no se reintenta


def test_nemotron_elegido_sin_clave_cae_a_gemini(monkeypatch):
    llamadas = _red(monkeypatch, [_texto("Hola, David.")], [_nemo_texto("no")], clave=False)
    monkeypatch.setenv("CASPER_LLM", "nemotron")
    assert agente.pensar("hola", _ejecutores([]), USUARIO).endswith("Hola, David.")
    assert [q for q, *_ in llamadas] == ["gemini"]


def test_nemotron_elegido_y_gemini_caidos_no_reintenta_nemotron(monkeypatch):
    llamadas = _red(monkeypatch, [SIN_RED], [WebError("El servicio devolvió un error (HTTP 500).")])
    monkeypatch.setenv("CASPER_LLM", "nemotron")
    with pytest.raises(WebError):
        agente.pensar("hola", _ejecutores([]), USUARIO)  # main responde con el despachador
    assert [q for q, *_ in llamadas] == ["nemotron", "gemini"]


# --- Cerebro autónomo (OBSIDIAN): Casper elige el modelo, sin botón ---

AUTO = {"GEMINI_API_KEY": "g", "NVIDIA_API_KEY": "n"}


@pytest.mark.parametrize("mensaje", [
    "revisa mi correo", "que tengo en el calendario manana", "lee mi documento de drive",
    "que ves en la camara", "lee este error de la pantalla", "que sabes de mi",
    # Aunque además sea "duro": lo personal gana y se queda en Gemini.
    "analiza a fondo mis correos de esta semana y compara los temas"])
def test_vision_y_datos_personales_nunca_van_a_nemotron(mensaje):
    assert agente.elegir_cerebro(mensaje, AUTO) == ("gemini", None)


@pytest.mark.parametrize("mensaje", [
    "explicame por que el cielo es azul en detalle", "analiza este algoritmo de ordenamiento",
    "ayudame a depurar este codigo de python", "demuestra que raiz de 2 es irracional",
    "x" * 400])
def test_razonamiento_duro_empieza_en_nemotron(mensaje):
    assert agente.elegir_cerebro(mensaje, AUTO) == ("gemini", NEMO)


def test_razonamiento_duro_prefiere_pro_si_esta():
    env = {**AUTO, "GEMINI_MODEL_PRO": "gemini-pro-x"}
    assert agente.elegir_cerebro("analiza este algoritmo", env) == ("gemini", "gemini-pro-x")


def test_conversacion_diaria_en_flash_lite_y_sin_clave_nvidia_tampoco_escala():
    assert agente.elegir_cerebro("hola, que hora es", AUTO) == ("gemini", None)
    assert agente.elegir_cerebro("analiza este algoritmo", {"GEMINI_API_KEY": "g"}) == ("gemini", None)


def test_sin_clave_de_gemini_va_a_ollama_y_el_env_fuerza():
    assert agente.elegir_cerebro("analiza esto", {"NVIDIA_API_KEY": "n"}) == ("ollama", None)
    assert agente.elegir_cerebro("hola", {**AUTO, "CASPER_LLM": "ollama"}) == ("ollama", None)
    assert agente.elegir_cerebro("hola", {**AUTO, "CASPER_LLM": "nemotron"}) == ("gemini", NEMO)
    assert agente.elegir_cerebro("analiza", {**AUTO, "CASPER_LLM": "gemini"}) == ("gemini", None)


def _auto(monkeypatch, gemini, nemotron):
    llamadas = _red(monkeypatch, gemini, nemotron)
    monkeypatch.delenv("CASPER_LLM")  # modo automático: nada forzado
    return llamadas


def test_pregunta_dura_usa_nemotron_y_lo_recuerda(monkeypatch):
    llamadas = _auto(monkeypatch, [_texto("no")], [_nemo_texto("Porque la dispersión de Rayleigh...")])
    r = agente.pensar("explicame por que el cielo es azul en detalle", _ejecutores([]), USUARIO)
    assert r.startswith("Porque") and [q for q, *_ in llamadas] == ["nemotron"]
    assert agente.ultimo_turno["modelos"] == [NEMO]
    # El turno siguiente sabe qué modelo usó el anterior.
    _auto(monkeypatch, [_texto("Usé Nemotron.")], [])
    llamadas = _auto(monkeypatch, [_texto("Usé Nemotron.")], [])
    agente.pensar("que modelo usaste", _ejecutores([]), USUARIO)
    sistema = llamadas[0][2]["system_instruction"]["parts"][0]["text"]
    assert "el anterior usó Nemotron (NVIDIA)" in sistema


def test_nemotron_no_recibe_memoria_ni_historial(monkeypatch):
    llamadas = _auto(monkeypatch, [_texto("no")], [_nemo_texto("ok")])
    contexto = {"historial": [("usuario", "mi clave del banco es 1234"), ("casper", "anotado")],
                "hechos": ["David vive en la calle 45"]}
    agente.pensar("analiza este algoritmo", _ejecutores([]), USUARIO, contexto)
    enviado = json.dumps(llamadas[0][2], ensure_ascii=False)
    assert "1234" not in enviado and "calle 45" not in enviado
    assert [m["role"] for m in llamadas[0][2]["messages"]] == ["system", "user"]


def test_tras_leer_el_correo_el_turno_no_vuelve_a_nemotron(monkeypatch):
    # Turno duro (arranca en Nemotron) que acaba leyendo el correo: lo que
    # sigue va a Gemini, porque el resultado del correo no sale hacia NVIDIA.
    llamadas = _auto(monkeypatch, [_texto("Resumen de tu correo.")],
                     [_nemo_llamada("correo_leer", {})])
    registro = []
    ejecutores = _ejecutores(registro, correo_leer=lambda: "De: Banco. Tu saldo es 99")
    r = agente.pensar("analiza a fondo el ultimo mensaje", ejecutores, USUARIO)
    assert r == "Resumen de tu correo." and registro == [("correo_leer", {})]
    assert [q for q, *_ in llamadas] == ["nemotron", "gemini"]
    assert not any("saldo" in json.dumps(c) for q, _, c, _ in llamadas if q == "nemotron")


def test_tras_ver_la_pantalla_el_turno_no_vuelve_a_nemotron(monkeypatch):
    # La pantalla puede mostrar cualquier cosa de David: tras capturarla,
    # el resto del turno va a Gemini y la descripción no sale hacia NVIDIA.
    llamadas = _auto(monkeypatch, [_texto("Veo tu editor.")],
                     [_nemo_llamada("ver_pantalla", {})])
    registro = []
    ejecutores = _ejecutores(registro, ver_pantalla=lambda: "Ventana: banco, saldo 99")
    r = agente.pensar("analiza a fondo lo que estoy haciendo", ejecutores, USUARIO)
    assert r == "Veo tu editor." and registro == [("ver_pantalla", {})]
    assert [q for q, *_ in llamadas] == ["nemotron", "gemini"]
    assert not any("saldo" in json.dumps(c) for q, _, c, _ in llamadas if q == "nemotron")


def test_gemini_caido_con_datos_personales_no_se_manda_a_nvidia(monkeypatch):
    llamadas = _red(monkeypatch, [_llamada("correo_leer"), SIN_RED], [_nemo_texto("no debería")])
    registro = []
    r = agente.pensar("lee mi correo", _ejecutores(registro, correo_leer=lambda: "saldo 99"), USUARIO)
    assert r.startswith("No alcancé a terminar") and "saldo 99" in r  # se dice lo hecho, en local
    assert not any(q == "nemotron" for q, *_ in llamadas)


def test_sin_red_en_automatico_responde_ollama(monkeypatch):
    def _post(url, cuerpo, headers=None, timeout=None):
        if "11434" in url:
            return {"message": {"content": "Hola desde Ollama."}}
        raise WebError("No hay conexión a internet o el servicio no responde.")
    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert agente.pensar("hola", _ejecutores([]), USUARIO) == "Hola desde Ollama."
