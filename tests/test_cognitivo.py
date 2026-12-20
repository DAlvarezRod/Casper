# Pruebas del motor cognitivo (Fase 27). Sin red y sin el casper.db real
# (conftest): el planificador es cerebro.resumir guionizado y cada tarea es
# un agente.pensar falso que usa las herramientas protegidas por juicio.
import copy
import json
import threading
import time

import pytest

import agente
import cerebro
import cognitivo
import juicio
import main

USUARIO = {"nombre": "David Prueba"}


@pytest.fixture(autouse=True)
def _aislar(monkeypatch):
    monkeypatch.setattr(cognitivo, "verificadores", {})
    monkeypatch.setattr(cognitivo, "al_mostrar", None)
    monkeypatch.setitem(cognitivo._auditoria, "etiqueta", None)


def _planificador(monkeypatch, tareas, replan=None):
    # tareas: [(hacer, [deps])]. replan: f(texto) -> "nueva tarea" o "". Devuelve las llamadas.
    llamadas = []

    def resumir(sistema, texto):
        llamadas.append((sistema, texto))
        if sistema == cognitivo.SISTEMA_PLAN:
            return json.dumps({"tareas": [{"id": i, "hacer": h, "depende": d}
                                          for i, (h, d) in enumerate(tareas, 1)]})
        return json.dumps({"hacer": replan(texto) if replan else ""})

    monkeypatch.setattr(cerebro, "resumir", resumir)
    return llamadas


def _tareas_falsas(monkeypatch, comportamiento):
    # comportamiento: objetivo -> f(ejecutores, contexto) -> texto. Devuelve los objetivos corridos.
    corridas = []

    def pensar(mensaje, ejecutores, usuario, contexto=None, max_pasos=agente.MAX_PASOS):
        corridas.append(mensaje)
        return comportamiento[mensaje](ejecutores, contexto or {})

    monkeypatch.setattr(agente, "pensar", pensar)
    return corridas


def _ejecutores(notas=None, enviados=None):
    notas = [] if notas is None else notas
    enviados = [] if enviados is None else enviados
    funciones = {
        "hora": lambda: "Son las 10:00",
        "wikipedia": lambda tema: f"Resumen de {tema}",
        "nota": lambda texto: notas.append(texto) or f"Nota {len(notas)} guardada.",
        "correo_redactar": lambda para, asunto, cuerpo: enviados.append(para) or f"Correo enviado a {para}.",
    }
    return juicio.proteger(funciones, {
        "correo_redactar": lambda para, asunto, cuerpo: f"enviar a {para} el correo «{asunto}»"})


def _texto(t):
    return lambda ejecutores, contexto: t


# --- Detección ---

@pytest.mark.parametrize("mensaje", [
    "hola", "que hora es", "busca la capital de francia y resumela",
    "explicame la fotosintesis", "continua la historia del dragon"])
def test_lo_simple_no_planifica(mensaje):
    assert not cognitivo.es_compleja(mensaje)


@pytest.mark.parametrize("mensaje", [
    "investiga la fotosintesis, luego resumela y guardala en una nota",
    "busca vuelos a cartagena y despues anota el mas barato",
    "prepara mi semana de parciales",
    "revisa mis tareas, compara con el calendario y redacta un correo a ana"])
def test_lo_complejo_planifica(mensaje):
    assert cognitivo.es_compleja(mensaje)


def test_continuar_se_reconoce_solo_como_comando():
    assert cognitivo.es_continuar("continua")
    assert cognitivo.es_continuar("Casper, sigue con el plan.")
    assert not cognitivo.es_continuar("continua la historia del dragon")


def test_chat_simple_no_llama_al_planificador(monkeypatch):
    llamadas = _planificador(monkeypatch, [])
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: "¡Hola, David!")
    assert main.process_message("hola") == "¡Hola, David!"
    assert llamadas == []


def test_el_planificador_con_una_sola_tarea_devuelve_al_bucle(monkeypatch):
    llamadas = _planificador(monkeypatch, [("investiga la fotosintesis", [])])
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: "respuesta del bucle")
    r = main.process_message("investiga la fotosintesis y luego resumela")
    assert r == "respuesta del bucle"
    assert len(llamadas) == 1 and cognitivo.plan_sin_terminar() is None


def test_sin_modelo_para_planificar_responde_el_bucle(monkeypatch):
    # conftest: sin red. El planificador falla y el bucle de siempre responde.
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: "bucle")
    assert main.process_message("investiga la fotosintesis y luego resumela") == "bucle"


@pytest.mark.parametrize("mensaje", ["salir", "si", "no", "ayuda", "que sabes de mi", "detente"])
def test_solo_despachador_nunca_entra_al_planificador(monkeypatch, mensaje):
    atendidos = []
    monkeypatch.setattr(cognitivo, "atender", lambda *a, **k: atendidos.append(a[0]))
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: "INTERCEPTADO")
    assert main.process_message(mensaje) != "INTERCEPTADO"
    assert atendidos == []


# --- Plan y dependencias ---

def test_dependencias_respetadas_y_resultado_previo_en_el_historial(monkeypatch):
    _planificador(monkeypatch, [("investiga la fotosintesis", []), ("resume lo investigado", [1])])
    eventos, contextos = [], {}

    def tarea(nombre, texto):
        def f(ejecutores, contexto):
            eventos.append(f"inicio {nombre}")
            contextos[nombre] = copy.deepcopy(contexto)
            eventos.append(f"fin {nombre}")
            return texto
        return f

    corridas = _tareas_falsas(monkeypatch, {
        "investiga la fotosintesis": tarea(1, "La luz se vuelve azúcar."),
        "resume lo investigado": tarea(2, "Resumen: luz -> azúcar.")})
    r = cognitivo.atender("investiga la fotosintesis y luego resumela", _ejecutores(), USUARIO,
                          {"historial": [("usuario", "hola")]})
    assert eventos == ["inicio 1", "fin 1", "inicio 2", "fin 2"]
    # El mensaje de cada tarea es solo su objetivo; lo previo va en el historial.
    assert corridas == ["investiga la fotosintesis", "resume lo investigado"]
    assert "La luz se vuelve azúcar." in contextos[2]["historial"][-1][1]
    assert contextos[1]["historial"] == [("usuario", "hola")]
    assert "Plan terminado: 2/2" in r and r.rstrip().endswith("Resumen: luz -> azúcar.")
    assert "1. investiga la fotosintesis — pendiente" in r  # el plan se presentó al arrancar
    assert [t["estado"] for t in cognitivo.tareas_de(1).values()] == ["hecha", "hecha"]
    assert cognitivo.plan_sin_terminar() is None


def test_el_plan_se_muestra_antes_de_ejecutar(monkeypatch):
    _planificador(monkeypatch, [("investiga a", []), ("investiga b", [])])
    mostrado = []
    monkeypatch.setattr(cognitivo, "al_mostrar", mostrado.append)
    _tareas_falsas(monkeypatch, {"investiga a": lambda e, c: mostrado.append("corre a") or "A",
                                 "investiga b": lambda e, c: "B"})
    r = cognitivo.atender("investiga a, investiga b y luego resume", _ejecutores(), USUARIO)
    assert mostrado[0].startswith("Esto no es una pregunta") and "corre a" in mostrado
    assert "Esto no es una pregunta" not in r  # ya se mostró: no se repite


def test_tope_de_dos_tareas_en_paralelo(monkeypatch):
    nombres = [f"investiga tema {i}" for i in range(4)]
    _planificador(monkeypatch, [(n, []) for n in nombres])
    cerrojo, activas, maximo = threading.Lock(), [0], [0]

    def tarea(ejecutores, contexto):
        with cerrojo:
            activas[0] += 1
            maximo[0] = max(maximo[0], activas[0])
        time.sleep(0.05)
        with cerrojo:
            activas[0] -= 1
        return "listo"

    _tareas_falsas(monkeypatch, {n: tarea for n in nombres})
    r = cognitivo.atender("investiga cuatro temas, resume y compara", _ejecutores(), USUARIO)
    assert maximo[0] == 2
    assert "Plan terminado: 4/4" in r


def test_mas_de_ocho_tareas_no_se_ejecuta_a_medias(monkeypatch):
    _planificador(monkeypatch, [(f"investiga tema {i}", []) for i in range(10)])
    corridas = _tareas_falsas(monkeypatch, {})
    r = cognitivo.atender("investiga diez temas, resume y compara", _ejecutores(), USUARIO)
    assert "10 tareas" in r and "8" in r and "divídelo" in r
    assert corridas == [] and cognitivo.plan_sin_terminar() is None


# --- Presupuesto por tarea ---

def test_presupuesto_de_cinco_herramientas_por_tarea(monkeypatch):
    _planificador(monkeypatch, [("mira la hora cinco veces", []), ("mira la hora seis veces", [])])
    usadas = {"cinco": 0, "seis": 0}

    def usar(clave, veces):
        def f(ejecutores, contexto):
            for _ in range(veces):
                if not ejecutores["hora"]().startswith("ERROR"):
                    usadas[clave] += 1
            return "Son las 10:00"
        return f

    _tareas_falsas(monkeypatch, {"mira la hora cinco veces": usar("cinco", 5),
                                 "mira la hora seis veces": usar("seis", 6)})
    r = cognitivo.atender("revisa la hora, compara y calcula", _ejecutores(), USUARIO)
    tareas = cognitivo.tareas_de(1)
    assert tareas[1]["estado"] == "hecha"
    assert tareas[2]["estado"] == "fallida" and "presupuesto de 5" in tareas[2]["resultado"]
    assert usadas == {"cinco": 5, "seis": 5}  # la sexta nunca corrió
    assert "Paré el plan" in r


# --- Persistencia, «detente» y «continúa» ---

def test_detente_a_mitad_de_plan_y_continua_sin_repetir(monkeypatch):
    _planificador(monkeypatch, [("investiga a", []), ("resume a", [1]), ("anota el resumen", [2])])
    notas = []

    def detener(ejecutores, contexto):
        juicio.parar()  # David dice «detente» mientras corre la tarea 2
        return juicio.informe_parada()  # lo que devuelve el bucle real al frenar

    corridas = _tareas_falsas(monkeypatch, {"investiga a": _texto("A es una letra."),
                                            "resume a": detener})
    juicio.nuevo_turno()
    r = cognitivo.atender("investiga a, resumelo y anota el resumen", _ejecutores(notas), USUARIO)
    assert "Me detuve. Del plan alcancé a completar 1 de 3 tareas: 1 (investiga a)" in r
    assert "continúa" in r
    assert cognitivo.plan_sin_terminar()["estado"] == "detenido"
    assert [t["estado"] for t in cognitivo.tareas_de(1).values()] == ["hecha", "pendiente", "pendiente"]

    # «continúa» (por main, como lo escribiría David): retoma desde la 2.
    monkeypatch.setattr(main, "EJECUTORES_LLM", _ejecutores(notas))
    _tareas_falsas(monkeypatch, {
        "resume a": _texto("Resumen de A."),
        "anota el resumen": lambda e, c: e["nota"](texto="Resumen de A.") and "Anoté el resumen."})
    corridas.clear()
    r = main.process_message("continua")
    assert "Plan terminado: 3/3" in r
    assert notas == ["Resumen de A."]
    assert cognitivo.plan_sin_terminar() is None


def test_reanudar_no_repite_una_escritura_hecha_antes_de_parar(monkeypatch):
    # La tarea guarda la nota y David dice «detente» antes de que termine:
    # la tarea vuelve a correr entera al reanudar, pero la nota no se duplica.
    _planificador(monkeypatch, [("anota A y resume", []), ("resume todo", [1])])
    notas = []
    monkeypatch.setattr(cognitivo, "verificadores", {"nota": lambda texto: texto in notas})
    intentos = []

    def anotar(ejecutores, contexto):
        intentos.append(ejecutores["nota"](texto="A"))
        if len(intentos) == 1:
            juicio.parar()
            return juicio.informe_parada()
        return "Anoté A."

    _tareas_falsas(monkeypatch, {"anota A y resume": anotar, "resume todo": _texto("Todo.")})
    juicio.nuevo_turno()
    cognitivo.atender("anota A, resumelo y luego resume todo", _ejecutores(notas), USUARIO)
    assert notas == ["A"] and cognitivo.tareas_de(1)[1]["estado"] == "pendiente"

    juicio.nuevo_turno()  # lo que hace main al recibir «continúa»
    r = cognitivo.atender("continúa", _ejecutores(notas), USUARIO)
    assert "Plan terminado: 2/2" in r
    assert notas == ["A"]  # una sola vez
    assert "no lo repito" in intentos[1]
    assert len([f for f in juicio.registros() if f[2] == "nota"]) == 1  # una sola ejecución


def test_tras_reiniciar_continua_desde_la_primera_no_hecha(monkeypatch):
    # Casper se cerró con la tarea 2 en curso: el plan sobrevive en casper.db.
    pid = cognitivo._crear("encargo", [("paso uno", []), ("paso dos", [1]), ("paso tres", [2])])
    tareas = cognitivo.tareas_de(pid)
    tareas[1].update(estado="hecha", resultado="uno listo")
    tareas[2].update(estado="en curso")
    cognitivo._guardar(pid, tareas[1])
    cognitivo._guardar(pid, tareas[2])
    corridas = _tareas_falsas(monkeypatch, {"paso dos": _texto("dos listo"),
                                            "paso tres": _texto("tres listo")})
    r = cognitivo.atender("continúa", _ejecutores(), USUARIO)
    assert corridas == ["paso dos", "paso tres"]
    assert "Plan terminado: 3/3" in r


def test_continua_sin_plan_va_al_bucle(monkeypatch):
    monkeypatch.setattr(agente, "pensar", lambda *a, **k: "bucle")
    assert main.process_message("continua") == "bucle"


# --- Verificador ---

def test_verificador_detecta_escritura_fantasma(monkeypatch):
    # La herramienta dice «Nota guardada» pero el archivo no la tiene.
    _planificador(monkeypatch, [("investiga a", []), ("anota lo de a", [1])])
    monkeypatch.setattr(cognitivo, "verificadores", {"nota": lambda texto: False})
    _tareas_falsas(monkeypatch, {"investiga a": _texto("A."),
                                 "anota lo de a": lambda e, c: e["nota"](texto="A") and "La guardé."})
    r = cognitivo.atender("investiga a y luego anotalo", _ejecutores(), USUARIO)
    t = cognitivo.tareas_de(1)[2]
    assert t["estado"] == "fallida" and "escritura fantasma" in t["resultado"]
    assert "Paré el plan" in r and "escritura fantasma" in r


def test_verificador_detecta_que_dice_haber_guardado_sin_herramienta(monkeypatch):
    _planificador(monkeypatch, [("investiga a", []), ("resume a", [1])])
    _tareas_falsas(monkeypatch, {"investiga a": _texto("A."),
                                 "resume a": _texto("Listo, guardé el resumen en tus notas.")})
    cognitivo.atender("investiga a y luego resumelo", _ejecutores(), USUARIO)
    t = cognitivo.tareas_de(1)[2]
    assert t["estado"] == "fallida" and "escritura fantasma" in t["resultado"]


def test_verificador_acepta_una_escritura_real(monkeypatch):
    notas = []
    _planificador(monkeypatch, [("investiga a", []), ("anota lo de a", [1])])
    monkeypatch.setattr(cognitivo, "verificadores", {"nota": lambda texto: texto in notas})
    _tareas_falsas(monkeypatch, {"investiga a": _texto("A."),
                                 "anota lo de a": lambda e, c: e["nota"](texto="A") and "Anoté A."})
    r = cognitivo.atender("investiga a y luego anotalo", _ejecutores(notas), USUARIO)
    assert "Plan terminado: 2/2" in r and notas == ["A"]


# --- Replanificación ---

def test_replanificacion_cambia_la_tarea_y_lo_cuenta(monkeypatch):
    llamadas = _planificador(monkeypatch, [("investiga a", []), ("resume a", [1])],
                             replan=lambda texto: "busca a en wikipedia")
    _tareas_falsas(monkeypatch, {"investiga a": lambda e, c: None,  # no devolvió nada
                                 "busca a en wikipedia": lambda e, c: e["wikipedia"](tema="a"),
                                 "resume a": _texto("Resumen.")})
    r = cognitivo.atender("investiga a y luego resumelo", _ejecutores(), USUARIO)
    assert "Cambio de plan: la tarea 1 («investiga a») falló" in r
    assert "«busca a en wikipedia»" in r and "Plan terminado: 2/2" in r
    assert sum(s == cognitivo.SISTEMA_REPLAN for s, _ in llamadas) == 1


def test_una_sola_replanificacion_por_plan_y_luego_para_con_evidencia(monkeypatch):
    llamadas = _planificador(monkeypatch, [("investiga a", []), ("resume a", [1])],
                             replan=lambda texto: "otra forma de investigar a")
    corridas = _tareas_falsas(monkeypatch, {"investiga a": lambda e, c: None,
                                            "otra forma de investigar a": lambda e, c: None})
    r = cognitivo.atender("investiga a y luego resumelo", _ejecutores(), USUARIO)
    assert sum(s == cognitivo.SISTEMA_REPLAN for s, _ in llamadas) == 1
    assert corridas == ["investiga a", "otra forma de investigar a"]  # «resume a» nunca corrió
    assert "Paré el plan" in r and "Evidencia" in r
    assert "intento anterior («investiga a»)" in r
    assert cognitivo.plan_sin_terminar() is None


# --- CONFIRMAR dentro del plan ---

def _plan_con_correo(monkeypatch, enviados, notas):
    _planificador(monkeypatch, [("envia el correo a ana", []), ("anota que se envio", [1])])
    monkeypatch.setattr(main, "EJECUTORES_LLM", _ejecutores(notas, enviados))
    return _tareas_falsas(monkeypatch, {
        "envia el correo a ana": lambda e, c: e["correo_redactar"](
            para="ana@ejemplo.com", asunto="Hola", cuerpo="Hola Ana"),
        "anota que se envio": lambda e, c: e["nota"](texto="correo a Ana enviado") and "Anotado."})


def test_confirmar_dentro_del_plan_sigue_pidiendo_si(monkeypatch):
    enviados, notas = [], []
    corridas = _plan_con_correo(monkeypatch, enviados, notas)
    r = main.process_message("envia el correo a ana y luego anota que se envio")
    assert "¿Seguro que quieres enviar a ana@ejemplo.com" in r and "«continúa»" in r
    assert enviados == [] and corridas == ["envia el correo a ana"]  # la 2 espera a la 1
    assert cognitivo.plan_sin_terminar()["estado"] == "esperando"
    assert main.process_message("continua").startswith("Antes de seguir, responde «si» o «no»")

    assert main.process_message("si") == "Correo enviado a ana@ejemplo.com."  # el despachador
    assert enviados == ["ana@ejemplo.com"]
    r = main.process_message("continua")
    assert "Plan terminado: 2/2" in r
    assert corridas == ["envia el correo a ana", "anota que se envio"]  # el correo no se repite
    assert enviados == ["ana@ejemplo.com"] and notas == ["correo a Ana enviado"]


def test_un_no_dentro_del_plan_lo_para(monkeypatch):
    enviados, notas = [], []
    _plan_con_correo(monkeypatch, enviados, notas)
    main.process_message("envia el correo a ana y luego anota que se envio")
    main.process_message("no")
    r = main.process_message("continua")
    assert "cancelaste la tarea 1" in r
    assert enviados == [] and notas == []


# --- Auditoría legible con tareas en paralelo ---

def test_auditoria_en_bloques_por_tarea(monkeypatch):
    _planificador(monkeypatch, [("investiga a", []), ("investiga b", [])])

    def investigar(tema):
        def f(ejecutores, contexto):
            for _ in range(2):
                ejecutores["wikipedia"](tema=tema)
                time.sleep(0.01)
            return f"Sobre {tema}."
        return f

    _tareas_falsas(monkeypatch, {"investiga a": investigar("a"), "investiga b": investigar("b")})
    cognitivo.atender("investiga a, investiga b y luego compara", _ejecutores(), USUARIO)
    actual, usos = None, 0
    for _, _, herramienta, _, decision, resultado in juicio.registros():
        if herramienta.startswith("plan 1 · tarea") and decision == "en curso":
            actual = resultado
        elif herramienta == "wikipedia":
            # Cada uso queda bajo el encabezado de la tarea que lo pidió.
            assert actual == f"investiga {resultado[-1]}"
            usos += 1
    assert usos == 4


# --- Con el bucle real: el modelo guionizado, sin red ---

def test_plan_de_punta_a_punta_con_el_bucle_real(monkeypatch):
    def gemini(partes):
        return {"candidates": [{"content": {"role": "model", "parts": partes}}]}

    plan = {"tareas": [{"id": 1, "hacer": "investiga la fotosintesis", "depende": []},
                       {"id": 2, "hacer": "anota un resumen", "depende": [1]}]}
    respuestas = [
        gemini([{"text": json.dumps(plan)}]),
        gemini([{"functionCall": {"name": "wikipedia", "args": {"tema": "fotosintesis"}},
                 "thoughtSignature": "f"}]),
        gemini([{"text": "La fotosíntesis convierte luz en azúcar."}]),
        gemini([{"functionCall": {"name": "nota", "args": {"texto": "luz -> azúcar"}},
                 "thoughtSignature": "f"}]),
        gemini([{"text": "Anoté el resumen."}]),
    ]
    recibidas = []

    def post(url, cuerpo, timeout=None, **kw):
        recibidas.append(copy.deepcopy(cuerpo))
        return respuestas[len(recibidas) - 1]

    monkeypatch.setattr(cerebro, "post_json", post)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "clave-de-prueba")
    notas = []
    monkeypatch.setattr(cognitivo, "verificadores", {"nota": lambda texto: texto in notas})
    r = cognitivo.atender("investiga la fotosintesis y luego anota un resumen",
                          _ejecutores(notas), USUARIO)
    assert "Plan terminado: 2/2" in r and notas == ["luz -> azúcar"]
    assert "tools" not in recibidas[0]  # el planificador no tiene herramientas
    # La tarea 2 ve el resultado de la 1 en el historial, no en su mensaje.
    textos = [p.get("text", "") for c in recibidas[3]["contents"] for p in c["parts"]]
    assert textos[-1] == "anota un resumen"
    assert any("convierte luz en azúcar" in t for t in textos[:-1])
