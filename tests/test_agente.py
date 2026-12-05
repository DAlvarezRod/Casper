# Pruebas del bucle agente (Fase 12). El modelo real nunca se llama:
# cerebro.post_json se reemplaza por respuestas guionizadas, y el
# conftest ya bloquea la red por si alguna prueba se olvida de hacerlo.
import copy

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
    assert len(nombres) == 24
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
