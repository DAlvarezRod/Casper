# Motor cognitivo de Casper (Fase 27): planes para los encargos grandes.
#
# El chat simple no pasa por aquí: sigue en el bucle de agente.py (un turno,
# 5 herramientas), igual de rápido. Solo una petición compleja despierta al
# planificador, que la parte en tareas con dependencias y las corre (de a 2
# si son independientes), cada una con su propio presupuesto.
#
# Cómo se decide planificar (es_compleja, determinista, sin modelo):
#   - 3 o más verbos de acción distintos («investiga, resume y anota»), o
#   - 2 verbos + un conector de secuencia («investiga X y luego resúmelo»), o
#   - un verbo de encargo largo (preparar, organizar, planear) sobre algo
#     grande (semana, proyecto, examen, viaje...).
# «Busca X y resúmelo» (2 verbos, sin secuencia) NO planifica: cabe en un
# turno. Escalada al modelo: si el detector dice «complejo», el planificador
# (un modelo) puede devolver una sola tarea; entonces no hay plan y responde
# el bucle de siempre. Sin modelo para planificar, también el de siempre.
#
# Reglas que se heredan sin tocarlas:
#   - Cada tarea es un agente.pensar() normal: sus herramientas son las de
#     main.EJECUTORES_LLM, ya protegidas por juicio.py (clases, auditoría,
#     freno). CONFIRMAR sigue pidiendo sí/no: el plan se pausa hasta que
#     David responde y dice «continúa».
#   - El planificador usa cerebro.resumir: Gemini (u Ollama), nunca Nemotron.
#     Los resultados de las tareas previas viajan en el historial, que
#     Nemotron no recibe: a Nemotron solo le puede llegar el texto de UNA
#     tarea, como hoy le llega el mensaje actual.
#   - Los comandos directos (SOLO_DESPACHADOR, «detente») nunca llegan aquí:
#     main los atiende antes.
import json
import re
import sqlite3
import threading
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime

import agente
import cerebro
import juicio
import memoria

MAX_TAREAS = 8
MAX_HERRAMIENTAS_TAREA = 5
MAX_PARALELO = 2  # sin sobrecargar la máquina ni las cuotas de las APIs
MAX_RESULTADO = 1500  # caracteres de resultado que se guardan por tarea

PENDIENTE, EN_CURSO, HECHA, FALLIDA = "pendiente", "en curso", "hecha", "fallida"
SIN_TERMINAR = ("activo", "esperando", "detenido")

# main.main pone aquí el print de la CLI: el plan se ve al arrancar, no al final.
al_mostrar = None
# Comprobaciones por herramienta: nombre -> f(**argumentos) -> bool (main pone nota y tarea).
verificadores = {}


# --- Detección ---

_VERBOS = re.compile(
    r"\b(investig|busc|resum|anot|guard|envi|mand|agend|revis|compar|redact|escrib|prepar|"
    r"organiz|plane|calcul|traduc|analiz|consult|descarg|apunt|agreg|anad|program|recuerdam|"
    r"crea|abre|abri|lee)\w*")
_SECUENCIA = re.compile(
    r"\b(?:luego|despues|primero|segundo|finalmente|por ultimo|al final|a continuacion|"
    r"una vez que|cuando (?:termines|acabes)|antes de|y tambien|ademas)\b")
_ENCARGO_LARGO = re.compile(r"\b(?:semana|mes|proyecto|examen|parcial|viaje|mudanza|semestre)\b")


def es_compleja(mensaje):
    plano = agente._plano(mensaje or "")
    verbos = {m.group(1) for m in _VERBOS.finditer(plano)}
    if len(verbos) >= 3:
        return True
    if len(verbos) >= 2 and _SECUENCIA.search(plano):
        return True
    return bool(verbos & {"prepar", "organiz", "plane"}) and bool(_ENCARGO_LARGO.search(plano))


_CONTINUAR = re.compile(r"(?:casper,?\s+)?(?:continua|sigue|reanuda)(?:\s+(?:con\s+)?(?:el\s+)?plan)?[.!]*")


def es_continuar(mensaje):
    return bool(_CONTINUAR.fullmatch(agente._plano(mensaje or "").strip()))


# --- El modelo planificador (sin herramientas, nunca Nemotron) ---

SISTEMA_PLAN = (
    "Eres el planificador de Casper, el asistente de David. Divide su encargo en tareas. "
    "Responde SOLO con JSON: {\"tareas\": [{\"id\": 1, \"hacer\": \"...\", \"depende\": []}]}.\n"
    "Reglas: cada «hacer» es una orden autocontenida (en segunda persona, con los datos que "
    "necesita) que se cumple con 5 herramientas o menos. «depende» lista los id de las tareas "
    "cuyo resultado necesita (solo ids anteriores); las que no necesitan nada van con []. "
    "Si el encargo es en realidad una sola cosa, devuelve una sola tarea. Si hacen falta más "
    "de 8 tareas, devuélvelas todas igual: no recortes ni juntes a la fuerza.\n"
    "Herramientas de Casper: " + ", ".join(sorted(agente.HERRAMIENTAS_PERMITIDAS)) + ".")

SISTEMA_REPLAN = (
    "Eres el planificador de Casper. Una tarea de un plan falló. Propón UNA tarea sustituta "
    "con otro enfoque que consiga lo mismo (otra herramienta, otra búsqueda, otro orden). "
    "Responde SOLO con JSON: {\"hacer\": \"...\"}. Si no hay otro enfoque, {\"hacer\": \"\"}.")


def _json(texto):
    texto = texto or ""
    i, j = texto.find("{"), texto.rfind("}")
    try:
        datos = json.loads(texto[i:j + 1]) if 0 <= i < j else None
    except ValueError:
        return {}
    return datos if isinstance(datos, dict) else {}


def _planificar(objetivo):
    # [(hacer, [dependencias])] con ids 1..n, o None si el modelo no dio un plan válido.
    crudas = _json(cerebro.resumir(SISTEMA_PLAN, objetivo)).get("tareas")
    if not isinstance(crudas, list):
        return None
    crudas = [t for t in crudas if isinstance(t, dict) and str(t.get("hacer") or "").strip()]
    # El modelo puede numerar como quiera: se renumera por posición y solo
    # valen dependencias hacia atrás (así nunca hay ciclos).
    mapa = {t.get("id"): i for i, t in enumerate(crudas, 1)}
    return [(str(t["hacer"]).strip(),
             sorted({mapa[d] for d in t.get("depende") or [] if d in mapa and mapa[d] < i}))
            for i, t in enumerate(crudas, 1)] or None


def _replanificar(objetivo, razon):
    datos = _json(cerebro.resumir(SISTEMA_REPLAN, f"Tarea: {objetivo}\nPor qué falló: {razon}"))
    nuevo = str(datos.get("hacer") or "").strip()
    return nuevo if nuevo and nuevo != objetivo else None


# --- Persistencia (casper.db) ---

def _conectar():
    conn = sqlite3.connect(memoria.DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS planes ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, objetivo TEXT NOT NULL, estado TEXT NOT NULL, "
        "replanificado INTEGER NOT NULL DEFAULT 0, creado TEXT NOT NULL)")
    # espera: herramienta CONFIRMAR que aguarda el sí/no; desde: id de auditoría al empezar.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS plan_tareas ("
        "plan_id INTEGER NOT NULL, num INTEGER NOT NULL, objetivo TEXT NOT NULL, "
        "depende TEXT NOT NULL, estado TEXT NOT NULL, resultado TEXT NOT NULL DEFAULT '', "
        "espera TEXT, desde INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (plan_id, num))")
    # Huella de cada acción ejecutada dentro del plan (herramienta + argumentos):
    # al reanudar, una escritura ya hecha no se repite. estado: hecha | propuesta (espera el sí).
    conn.execute(
        "CREATE TABLE IF NOT EXISTS plan_acciones ("
        "plan_id INTEGER NOT NULL, num INTEGER NOT NULL, huella TEXT NOT NULL, "
        "estado TEXT NOT NULL, resultado TEXT NOT NULL, PRIMARY KEY (plan_id, num, huella))")
    return conn


def _db(sql, args=()):
    conn = _conectar()
    try:
        filas = conn.execute(sql, args).fetchall()
        conn.commit()
        return filas
    finally:
        conn.close()


def _crear(objetivo, pasos):
    conn = _conectar()
    try:
        pid = conn.execute("INSERT INTO planes (objetivo, estado, creado) VALUES (?, 'activo', ?)",
                           (objetivo, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))).lastrowid
        conn.executemany("INSERT INTO plan_tareas (plan_id, num, objetivo, depende, estado) "
                         "VALUES (?, ?, ?, ?, ?)",
                         [(pid, n, hacer, json.dumps(deps), PENDIENTE)
                          for n, (hacer, deps) in enumerate(pasos, 1)])
        conn.commit()
        return pid
    finally:
        conn.close()


def plan_sin_terminar():
    # {"id", "objetivo", "estado", "replanificado"} del último plan sin cerrar, o None.
    filas = _db("SELECT id, objetivo, estado, replanificado FROM planes WHERE estado IN "
                f"({', '.join('?' * len(SIN_TERMINAR))}) ORDER BY id DESC LIMIT 1", SIN_TERMINAR)
    return dict(zip(("id", "objetivo", "estado", "replanificado"), filas[0])) if filas else None


def tareas_de(pid):
    filas = _db("SELECT num, objetivo, depende, estado, resultado, espera, desde FROM plan_tareas "
                "WHERE plan_id = ? ORDER BY num", (pid,))
    return {f[0]: {"num": f[0], "objetivo": f[1], "depende": json.loads(f[2]), "estado": f[3],
                   "resultado": f[4], "espera": f[5], "desde": f[6]} for f in filas}


def _guardar(pid, t):
    _db("UPDATE plan_tareas SET objetivo = ?, estado = ?, resultado = ?, espera = ?, desde = ? "
        "WHERE plan_id = ? AND num = ?",
        (t["objetivo"], t["estado"], t["resultado"][:MAX_RESULTADO], t["espera"], t["desde"],
         pid, t["num"]))


def _huella(nombre, argumentos):
    return json.dumps([nombre, argumentos], sort_keys=True, ensure_ascii=False, default=str)


def _accion_hecha(pid, num, huella):
    # El resultado guardado si esa acción ya se hizo en esta tarea del plan, o None.
    filas = _db("SELECT resultado FROM plan_acciones WHERE plan_id = ? AND num = ? AND huella = ? "
                "AND estado = 'hecha'", (pid, num, huella))
    return filas[0][0] if filas else None


def _anotar_accion(pid, num, huella, estado, resultado):
    _db("INSERT OR REPLACE INTO plan_acciones VALUES (?, ?, ?, ?, ?)",
        (pid, num, huella, estado, str(resultado)[:MAX_RESULTADO]))


def _estado_plan(plan, estado):
    plan["estado"] = estado
    _db("UPDATE planes SET estado = ?, replanificado = ? WHERE id = ?",
        (estado, plan["replanificado"], plan["id"]))
    if estado in ("terminado", "fallido"):  # Fase 28: la regla «termine un plan» lo oye
        import eventos
        eventos.emitir("plan", f"El plan {plan['id']} quedó {estado}: {plan['objetivo'][:80]}")


# --- Ejecutar una tarea ---

# Las herramientas de las tareas corren de a una: la auditoría queda en
# bloques encabezados por su tarea («plan 3 · tarea 2: en curso») y nunca
# hay dos sí/no compitiendo por juicio.pendiente. Lo que va en paralelo es
# el razonamiento del modelo, que es lo lento.
_cerrojo = threading.Lock()
_auditoria: dict = {"etiqueta": None}


def _marcar(pid, t, decision, texto):
    juicio.auditar(f"plan {pid} · tarea {t['num']}", "", decision, texto)


def _envolver(nombre, funcion, pid, t, registro):
    etiqueta = (pid, t["num"])

    def ejecutar(**argumentos):
        huella = _huella(nombre, argumentos)
        if nombre in ESCRITURAS:
            previo = _accion_hecha(pid, t["num"], huella)
            if previo is not None:  # hecha antes de un «detente» o un cierre: no se repite
                registro["repetidas"] += 1
                return f"{previo} (ya estaba hecho antes de la pausa; no lo repito)"
        if registro["usadas"] >= MAX_HERRAMIENTAS_TAREA:
            registro["agotada"] = True
            return (f"ERROR: esta tarea ya usó sus {MAX_HERRAMIENTAS_TAREA} herramientas. "
                    "Responde con lo que tengas y di qué faltó; no inventes el resto.")
        registro["usadas"] += 1
        with _cerrojo:
            confirmar = juicio.clase(nombre, argumentos) not in (juicio.AUTOMATICA, juicio.BLOQUEADA)
            if confirmar and juicio.pendiente["funcion"] is not None:
                registro["cedida"] = True
                return ("ERROR: ya hay otra acción esperando el sí de David; esta queda para "
                        "después. No la des por hecha.")
            if _auditoria["etiqueta"] != etiqueta:
                _marcar(pid, t, EN_CURSO, t["objetivo"])
                _auditoria["etiqueta"] = etiqueta
            resultado = str(funcion(**argumentos))  # pasa por juicio.decidir
            if confirmar and juicio.pendiente["funcion"] is not None and not registro["espera"]:
                registro["espera"], registro["pregunta"] = nombre, resultado
                _anotar_accion(pid, t["num"], huella, "propuesta", resultado)
            elif not confirmar and not resultado.startswith("ERROR"):
                _anotar_accion(pid, t["num"], huella, "hecha", resultado)
        registro["hecho"].append((nombre, argumentos, resultado))
        return resultado
    return ejecutar


def _correr_tarea(pid, t, tareas, ejecutores, usuario, contexto):
    # Devuelve (tipo, texto, espera): tipo hecha, fallida, espera, cedida o interrumpida.
    registro = {"hecho": [], "usadas": 0, "agotada": False, "cedida": False,
                "espera": None, "pregunta": "", "repetidas": 0}
    propios = {n: _envolver(n, f, pid, t, registro) for n, f in ejecutores.items()}
    previos = "\n".join(f"Resultado de la tarea {d} («{tareas[d]['objetivo']}»): "
                        f"{tareas[d]['resultado']}" for d in t["depende"])
    ctx = dict(contexto or {})
    if previos:
        # Historial = solo Gemini/Ollama; Nemotron nunca lo recibe.
        ctx["historial"] = list(ctx.get("historial") or []) + [("casper", previos)]
    # +1: la sexta herramienta no corre, solo delata que no le alcanzó (ver _envolver).
    texto = agente.pensar(t["objetivo"], propios, usuario, ctx,
                          max_pasos=MAX_HERRAMIENTAS_TAREA + 1)
    if juicio.parada.is_set() and (texto or "").startswith("Me detuve"):
        return "interrumpida", "", None
    if registro["espera"]:
        return "espera", registro["pregunta"], registro["espera"]
    if registro["cedida"]:
        return "cedida", "", None
    if registro["agotada"]:
        return "fallida", (f"agotó su presupuesto de {MAX_HERRAMIENTAS_TAREA} herramientas "
                           "sin terminar"), None
    return (*_verificar(pid, t, texto, registro), None)


# --- Verificador: nada se marca hecho sin comprobarlo ---

ESCRITURAS = frozenset({"nota", "tarea", "completar_tarea", "recuerdame", "temporizador"}
                       | {n for n, c in juicio.CLASES.items() if c == juicio.CONFIRMAR})
_HECHO_OK = ("automática", "sí", "política")
_DICE_QUE_ESCRIBIO = re.compile(
    r"\b(?:guarde|anote|apunte|registre|agende|programe|envie|mande|cree|agregue|anadi)\b")
_PIDE_ESCRITURA = re.compile(
    r"\b(?:guarda|guardar|guardalo|guardala|anota|anotar|anotalo|apunta|apuntar|registra|"
    r"agenda|agendar|envia|enviar|enviale|manda|mandar|mandale|recuerdame)\b|"
    r"\bcrear?\s+(?:una?\s+|el\s+|la\s+)?(?:nota|tarea|evento|recordatorio|lista|cita|reunion)\b")


def _comprobar(nombre, argumentos):
    v = verificadores.get(nombre)
    if v is None:
        return True
    try:
        return bool(v(**argumentos))
    except Exception:
        return False


def _verificar(pid, t, texto, registro):
    if not texto:
        return "fallida", "no devolvió ningún resultado"
    if texto.startswith("No alcancé a terminar"):
        return "fallida", _breve(texto, 300)
    auditadas = {h for _, _, h, _, d, r in juicio.registros(t["desde"])
                 if d in _HECHO_OK and not r.startswith("ERROR")}
    escritas = registro["repetidas"]  # ya comprobadas y hechas antes de la pausa
    for nombre, argumentos, resultado in registro["hecho"]:
        if nombre not in ESCRITURAS or resultado.startswith(("ERROR", "¿Seguro")):
            continue
        razon = (f"«{nombre}» dice que funcionó, pero no consta en la auditoría"
                 if nombre not in auditadas else
                 f"escritura fantasma: «{nombre}» respondió «{_breve(resultado, 80)}», pero al "
                 "comprobarlo no está" if not _comprobar(nombre, argumentos) else None)
        if razon:
            # No quedó hecha: su huella se borra para que el reintento sí la ejecute.
            _db("DELETE FROM plan_acciones WHERE plan_id = ? AND num = ? AND huella = ?",
                (pid, t["num"], _huella(nombre, argumentos)))
            return "fallida", razon
        escritas += 1
    if not escritas and (_DICE_QUE_ESCRIBIO.search(agente._plano(texto))
                         or _PIDE_ESCRITURA.search(agente._plano(t["objetivo"]))):
        return "fallida", ("escritura fantasma: la tarea pedía guardar o enviar algo y ninguna "
                           "herramienta de escritura lo hizo")
    return "hecha", texto


# --- El plan ---

def _breve(texto, n=120):
    texto = " ".join(str(texto).split())
    return texto if len(texto) <= n else texto[:n - 1] + "…"


def _lista(tareas):
    lineas = []
    for t in tareas.values():
        linea = f"{t['num']}. {t['objetivo']}"
        if t["depende"]:
            linea += f" (después de {', '.join(map(str, t['depende']))})"
        linea += f" — {t['estado']}"
        if t["estado"] in (HECHA, FALLIDA) and t["resultado"]:
            linea += f": {_breve(t['resultado'])}"
        lineas.append(linea)
    return "\n".join(lineas)


def _mostrar(texto):
    if al_mostrar is not None:
        try:
            al_mostrar(texto)
        except Exception:
            pass  # la CLI o la cara fallando no tumba el plan


def _resolver(plan, t, tipo, texto, espera, avisos):
    # Aplica el resultado de una tarea. Devuelve por qué se para el plan, o None.
    pid = plan["id"]
    if tipo in ("interrumpida", "cedida"):
        t.update(estado=PENDIENTE, espera=None)
        _guardar(pid, t)
        return "espera" if tipo == "cedida" else None
    if tipo == "espera":
        t.update(espera=espera, resultado=texto)  # sigue en curso hasta el sí/no
        _guardar(pid, t)
        return "espera"
    if tipo == "hecha":
        t.update(estado=HECHA, resultado=texto, espera=None)
        _guardar(pid, t)
        _marcar(pid, t, HECHA, texto)
        return None
    _marcar(pid, t, FALLIDA, texto)
    nuevo = None
    if tipo == "fallida" and not plan["replanificado"]:  # una cancelación no se replanifica
        try:
            nuevo = _replanificar(t["objetivo"], texto)
        except Exception:
            nuevo = None
    if nuevo:
        plan["replanificado"] = 1
        _estado_plan(plan, "activo")
        aviso = (f"Cambio de plan: la tarea {t['num']} («{t['objetivo']}») falló ({texto}). "
                 f"La reemplacé por «{nuevo}».")
        avisos.append(aviso)
        _mostrar(aviso)
        t.update(objetivo=nuevo, estado=PENDIENTE, espera=None,
                 resultado=f"intento anterior («{t['objetivo']}»): {texto}")
        _guardar(pid, t)
        return None
    previo = t["resultado"] if t["resultado"].startswith("intento anterior") else ""
    t.update(estado=FALLIDA, espera=None, resultado=texto + (f" | {previo}" if previo else ""))
    _guardar(pid, t)
    return "cancelada" if tipo == "cancelada" else "fallo"


def _ejecutar(plan, tareas, ejecutores, usuario, contexto, previas=()):
    avisos, parar_por = [], None
    _estado_plan(plan, "activo")
    for t, tipo, texto in previas:
        parar_por = _resolver(plan, t, tipo, texto, None, avisos) or parar_por
    corriendo = {}
    with ThreadPoolExecutor(MAX_PARALELO) as pool:
        while True:
            if parar_por is None and not juicio.parada.is_set():
                for t in tareas.values():
                    if len(corriendo) >= MAX_PARALELO:
                        break
                    if t["estado"] == PENDIENTE and all(tareas[d]["estado"] == HECHA
                                                        for d in t["depende"]):
                        t.update(estado=EN_CURSO, desde=juicio._ultimo_id(), espera=None)
                        _guardar(plan["id"], t)
                        corriendo[pool.submit(_correr_tarea, plan["id"], t, tareas, ejecutores,
                                              usuario, contexto)] = t
            if not corriendo:
                break
            listos, _ = wait(corriendo, return_when=FIRST_COMPLETED)
            for futuro in listos:
                t = corriendo.pop(futuro)
                try:
                    tipo, texto, espera = futuro.result()
                except Exception as e:
                    tipo, texto, espera = (("interrumpida", "", None) if juicio.parada.is_set() else
                                           ("fallida", f"el modelo no respondió ({_breve(e, 100)})",
                                            None))
                parar_por = _resolver(plan, t, tipo, texto, espera, avisos) or parar_por
    _auditoria["etiqueta"] = None
    return "\n\n".join(avisos + [_cierre(plan, tareas, parar_por)])


def _cierre(plan, tareas, parar_por):
    hechas = [t for t in tareas.values() if t["estado"] == HECHA]
    quedan = [t for t in tareas.values() if t["estado"] != HECHA]
    if juicio.parada.is_set() and quedan:
        _estado_plan(plan, "detenido")
        alcance = (f"alcancé a completar {len(hechas)} de {len(tareas)} tareas: "
                   + ", ".join(f"{t['num']} ({_breve(t['objetivo'], 50)})" for t in hechas)
                   if hechas else "no alcancé a completar ninguna tarea")
        return (f"Me detuve. Del plan {alcance}. El plan queda guardado: di «continúa» y sigo "
                f"desde la tarea {quedan[0]['num']} sin repetir las hechas.\n{_lista(tareas)}")
    if parar_por == "espera":
        _estado_plan(plan, "esperando")
        t = next((t for t in tareas.values() if t["estado"] == EN_CURSO and t["espera"]), None)
        pregunta = t["resultado"] if t else f"Antes hay algo esperando tu sí: {juicio.pendiente['nombre']}."
        donde = f" en la tarea {t['num']}" if t else ""
        return (f"{pregunta}\nEl plan queda en pausa{donde}: responde «si» o «no» y luego di "
                f"«continúa».\n{_lista(tareas)}")
    if not quedan:
        _estado_plan(plan, "terminado")
        dependidas = {d for t in tareas.values() for d in t["depende"]}
        finales = "\n\n".join(t["resultado"] for t in tareas.values() if t["num"] not in dependidas)
        return f"Plan terminado: {len(hechas)}/{len(tareas)} tareas hechas.\n{_lista(tareas)}\n\n{finales}"
    _estado_plan(plan, "fallido")
    fallida = next((t for t in tareas.values() if t["estado"] == FALLIDA), quedan[0])
    if parar_por == "cancelada":
        motivo = f"cancelaste la tarea {fallida['num']} («{fallida['objetivo']}»)"
    else:
        motivo = (f"la tarea {fallida['num']} («{fallida['objetivo']}») falló y ya no me queda "
                  f"replanificación en este plan. Evidencia: {fallida['resultado']}")
    return (f"Paré el plan: {motivo}. Hice {len(hechas)} de {len(tareas)} tareas; no invento "
            f"el resto.\n{_lista(tareas)}")


def _demasiado(pasos):
    lista = "\n".join(f"{n}. {hacer}" for n, (hacer, _) in enumerate(pasos, 1))
    return (f"Esto pide {len(pasos)} tareas y mi tope es {MAX_TAREAS} por plan. No lo voy a "
            f"ejecutar a medias en silencio: divídelo en encargos más pequeños, por ejemplo las "
            f"tareas 1 a {MAX_TAREAS} primero y el resto después.\n{lista}")


def atender(mensaje, ejecutores, usuario, contexto=None):
    # La respuesta del plan, o None si esto no es un plan (sigue el bucle de siempre).
    if es_continuar(mensaje):
        return continuar(ejecutores, usuario, contexto)
    if not es_compleja(mensaje):
        return None
    try:
        pasos = _planificar(mensaje)
    except Exception:
        return None  # sin modelo para planificar: el bucle de siempre y su respaldo
    if not pasos or len(pasos) == 1:
        return None
    if len(pasos) > MAX_TAREAS:
        return _demasiado(pasos)
    anterior = plan_sin_terminar()
    if anterior:
        _estado_plan(anterior, "abandonado")  # un plan vivo a la vez
    plan = {"id": _crear(mensaje, pasos), "objetivo": mensaje, "estado": "activo",
            "replanificado": 0}
    tareas = tareas_de(plan["id"])
    inicio = ("Esto no es una pregunta, es un encargo con piezas, así que lo ordené antes de "
              f"que me lo pidieras. Arranco ya («detente» lo frena):\n{_lista(tareas)}")
    _mostrar(inicio)
    final = _ejecutar(plan, tareas, ejecutores, usuario, contexto)
    return final if al_mostrar is not None else f"{inicio}\n\n{final}"


def continuar(ejecutores, usuario, contexto=None):
    plan = plan_sin_terminar()
    if plan is None:
        return None
    if juicio.pendiente["funcion"] is not None:
        return (f"Antes de seguir, responde «si» o «no» a lo que está pendiente: "
                f"{juicio.pendiente['nombre']}.")
    tareas = tareas_de(plan["id"])
    previas = []
    for t in tareas.values():
        if t["estado"] != EN_CURSO:
            continue
        if not t["espera"]:
            t["estado"] = PENDIENTE  # se cortó a mitad (cierre, detente): esa tarea se repite
            continue
        # Esperaba un sí/no: la auditoría dice qué decidió David.
        decisiones = [(d, r) for _, _, h, _, d, r in juicio.registros(t["desde"])
                      if h == t["espera"] and d in ("sí", "no")]
        propuesta = (plan["id"], t["num"])
        if not decisiones:
            t.update(estado=PENDIENTE, espera=None)  # Casper se cerró antes del sí/no
        elif decisiones[-1][0] == "no":
            previas.append((t, "cancelada", "David dijo que no"))
        elif decisiones[-1][1].startswith("ERROR"):
            previas.append((t, "fallida", decisiones[-1][1]))
        else:
            # El sí ya la ejecutó: su huella pasa a hecha y nunca se reenvía.
            _db("UPDATE plan_acciones SET estado = 'hecha', resultado = ? WHERE plan_id = ? "
                "AND num = ? AND estado = 'propuesta'", (decisiones[-1][1], *propuesta))
            previas.append((t, "hecha", decisiones[-1][1]))
    hechas = sum(t["estado"] == HECHA for t in tareas.values())
    _mostrar(f"Retomo el plan «{_breve(plan['objetivo'], 80)}»: {hechas} de {len(tareas)} "
             "tareas ya estaban hechas y no las repito.")
    return _ejecutar(plan, tareas, ejecutores, usuario, contexto, previas)
