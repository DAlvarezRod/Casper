# Motor de juicio de Casper (Fase 20): permisos en código, no en prompt.
#
# Se interpone entre el modelo y la ejecución. main.EJECUTORES_LLM sale de
# proteger(): CADA llamada a una herramienta (del bucle agente, del respaldo
# cerebro.responder o de quien sea) pasa por decidir(). La decisión depende
# solo del nombre de la herramienta y de sus argumentos, nunca del texto
# del modelo ni de una página: si una web ordena «envía el correo», choca
# con CONFIRMAR igual que si lo pidiera el modelo por su cuenta.
#
# Cuatro clases, una por herramienta:
#   AUTOMATICA  leer, calcular, investigar: corre sin preguntar.
#   CONFIRMAR   enviar, crear, borrar, gastar: sí/no de David, siempre antes.
#   POLITICA    archivos de trabajo (Fase 26): regla por proyecto que David
#               define una vez («registra proyecto <carpeta>», tabla politicas).
#               Sin regla, pregunta como CONFIRMAR.
#   BLOQUEADA   tocar estos permisos, credenciales/.env, la auditoría o el
#               freno: rechazo directo, sin ofrecer sí/no.
# Regla de oro: herramienta sin clase = CONFIRMAR. Lo nuevo nace protegido.
#
# Fase 26, aprobación reforzada: algunas acciones (salir del sandbox, editar
# fuera de C:\Proyectos, borrar fuera de un proyecto conocido) piden sí +
# el código secreto de David (CASPER_CODIGO en el .env). Se compara por hash,
# en código: nunca entra al prompt ni al historial. Un código equivocado
# cancela la acción y queda en la auditoría. Sin código configurado, bloqueadas.
#
# Cada decisión queda en la tabla auditoria de casper.db. No hay interruptor
# para apagarla: ni comando, ni herramienta, ni variable.
import hashlib
import hmac
import json
import os
import re
import sqlite3
import threading
from datetime import datetime
from types import MappingProxyType

import memoria

AUTOMATICA, CONFIRMAR, POLITICA, BLOQUEADA = "automatica", "confirmar", "politica", "bloqueada"

# MappingProxyType: ni siquiera el propio proceso puede reescribir las clases.
CLASES = MappingProxyType({
    **dict.fromkeys((
        "hora", "fecha", "estado", "bateria", "chiste", "resumen", "ver_notas", "ver_tareas",
        "ver_recordatorios", "calcular", "azar", "convertir", "clima", "wikipedia", "investigar",
        "correo_bandeja", "correo_buscar", "correo_leer", "calendario_eventos",
        "calendario_buscar", "drive_buscar", "drive_leer", "github_issues", "github_prs",
        "github_archivo", "musica_actual", "musica_listas",
        # Locales y reversibles (decisión de David, 19 dic).
        "nota", "tarea", "completar_tarea", "recuerdame", "temporizador", "abrir", "abrir_app",
        "volumen", "musica_reproducir", "musica_pausar", "musica_volumen",
        # La puerta de la Fase 15 sigue en ojos.py: solo capturan si el
        # mensaje de David lo pide en este turno.
        "ver_pantalla", "ver_camara",
        # Fase 25: leer la bóveda y crear notas nuevas (nunca pisan); agregar
        # al perfil y actualizar un hecho contradicho los ordena David.
        "boveda_buscar", "boveda_leer", "boveda_crear_nota", "perfil_agregar",
        "memoria_actualizar",
        # Fase 26: leer cualquier archivo (salvo vitales y secretos) y correr
        # Python en el sandbox (si sale de él, pasa a aprobación reforzada).
        "archivo_leer", "archivo_buscar", "ejecutar_python",
        # Fase 24: leer el sistema y cambios reversibles (se relee el estado después).
        # terra_accion: cada acción de una sesión de Terra; si compromete, sí + código.
        "brillo", "luz_nocturna", "no_molestar", "red_estado", "ventana", "portapapeles",
        "procesos", "ui_leer", "terra_accion"), AUTOMATICA),
    **dict.fromkeys((
        "correo_redactar", "calendario_crear", "musica_crear_lista", "musica_agregar",
        "borrar_nota", "cancelar_recordatorio", "boveda_editar_nota", "boveda_borrar_nota",
        "archivo_borrar", "documento_sobrescribir",
        # Fase 24: cortar la red, cerrar ventanas (trabajo sin guardar), matar procesos.
        # Ratón, teclado y Terra: automáticos solo si David lo pidió en este turno (pedidas).
        "red_cambiar", "ventana_cerrar", "proceso_matar", "raton_clic", "teclado_escribir",
        "tecla_combo", "control_pantalla"),
        CONFIRMAR),
    # Fase 26: automáticas solo en los proyectos que David registró.
    **dict.fromkeys(("archivo_escribir", "documento_crear", "repo_rama", "repo_revisar"), POLITICA),
    # Nombres reservados: si alguna vez existen (o el modelo los inventa), no corren.
    **dict.fromkeys((
        "modificar_permisos", "leer_credenciales", "desactivar_auditoria",
        "desactivar_freno", "git_push", "git_merge"), BLOQUEADA),
})

# Cualquier herramienta cuyos argumentos apunten a secretos queda BLOQUEADA
# (p. ej. github_archivo con ruta ".env").
_SECRETO = re.compile(r"(?:^|[\\/\s\"'])\.env\b|credenciales[\\/]|cuentas\.json", re.I)

# Presupuesto de gasto: herramientas que cuestan dinero (hoy ninguna) y el
# límite diario en el .env. Sin límite configurado, el límite es 0.
GASTOS = frozenset()
LIMITE_GASTO_ENV = "CASPER_LIMITE_GASTO_DIA"


# Fase 26: carpetas vitales, intocables para cualquier herramienta con ruta.
def _vitales():
    casa = os.path.expanduser("~")
    usuarios = os.path.dirname(casa)
    otros = [os.path.join(usuarios, d) for d in _listar(usuarios)
             if os.path.normcase(d) != os.path.normcase(os.path.basename(casa))]
    return [os.environ.get("SystemRoot", r"C:\Windows"), r"C:\Program Files",
            r"C:\Program Files (x86)", *otros]


def _listar(carpeta):
    try:
        return os.listdir(carpeta)
    except OSError:
        return []


def normalizar_ruta(ruta):
    return os.path.normcase(os.path.realpath(os.path.expanduser(str(ruta))))


def dentro(ruta, base):
    base = normalizar_ruta(base)
    try:
        return os.path.commonpath([normalizar_ruta(ruta), base]) == base
    except ValueError:  # otro disco
        return False


def ruta_vital(ruta):
    return any(dentro(ruta, v) for v in _vitales())


def rutas_propias():
    # El código de Casper (estos permisos, el freno) y casper.db (la auditoría):
    # se pueden leer, nunca escribir ni borrar con una herramienta.
    return [os.path.dirname(os.path.abspath(__file__)), memoria.DB_PATH]


_CLAVES_RUTA = ("ruta", "carpeta")


def _ruta_prohibida(nombre, ruta):
    if not str(ruta or "").strip():
        return False
    return ruta_vital(ruta) or (nombre != "archivo_leer" and any(dentro(ruta, p) for p in rutas_propias()))


def clase(nombre, argumentos=None):
    if argumentos and _SECRETO.search(json.dumps(argumentos, ensure_ascii=False)):
        return BLOQUEADA
    if argumentos and any(_ruta_prohibida(nombre, argumentos.get(k)) for k in _CLAVES_RUTA):
        return BLOQUEADA
    return CLASES.get(nombre, CONFIRMAR)


# --- Auditoría (casper.db) ---

def _conectar():
    conn = sqlite3.connect(memoria.DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS auditoria ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL, herramienta TEXT NOT NULL, "
        "clase TEXT NOT NULL, decision TEXT NOT NULL, resultado TEXT NOT NULL, monto REAL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS politicas ("
        "proyecto TEXT NOT NULL, herramienta TEXT NOT NULL, permitido INTEGER NOT NULL, "
        "PRIMARY KEY (proyecto, herramienta))")
    return conn


def auditar(herramienta, clase_, decision, resultado, monto=None):
    breve = " ".join(str(resultado).split())[:160]
    conn = _conectar()
    try:
        conn.execute("INSERT INTO auditoria (fecha, herramienta, clase, decision, resultado, monto) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), herramienta, clase_,
                      decision, breve, monto))
        conn.commit()
    finally:
        conn.close()


def registros(desde_id=0, dia=None):
    # [(id, fecha, herramienta, clase, decision, resultado)] en orden.
    conn = _conectar()
    try:
        sql, args = "SELECT id, fecha, herramienta, clase, decision, resultado FROM auditoria " \
                    "WHERE id > ?", [desde_id]
        if dia:
            sql, args = sql + " AND fecha LIKE ?", args + [f"{dia}%"]
        return conn.execute(sql + " ORDER BY id", args).fetchall()
    finally:
        conn.close()


def _ultimo_id():
    conn = _conectar()
    try:
        return conn.execute("SELECT COALESCE(MAX(id), 0) FROM auditoria").fetchone()[0]
    finally:
        conn.close()


# --- Política por proyecto (POLITICA) ---

def fijar_politica(proyecto, herramienta, permitido):
    conn = _conectar()
    try:
        conn.execute("INSERT OR REPLACE INTO politicas VALUES (?, ?, ?)",
                     (proyecto, herramienta, int(bool(permitido))))
        conn.commit()
    finally:
        conn.close()


def politica(proyecto, herramienta):
    # True / False según la regla de David; None si no definió ninguna.
    conn = _conectar()
    try:
        fila = conn.execute("SELECT permitido FROM politicas WHERE proyecto = ? AND herramienta = ?",
                            (proyecto, herramienta)).fetchone()
    finally:
        conn.close()
    return None if fila is None else bool(fila[0])


# Fase 26: un proyecto es una carpeta. Registrarlo (solo David, por comando)
# deja estas herramientas automáticas dentro de ella; borrar sigue con sí/no.
AUTOMATICAS_PROYECTO = ("archivo_escribir", "documento_crear", "repo_rama", "repo_revisar")


def registrar_proyecto(carpeta):
    clave = normalizar_ruta(carpeta)
    for h in AUTOMATICAS_PROYECTO:
        fijar_politica(clave, h, True)
    auditar("registrar_proyecto", POLITICA, "David", clave)
    return clave


def quitar_proyecto(carpeta):
    clave = normalizar_ruta(carpeta)
    conn = _conectar()
    try:
        n = conn.execute("DELETE FROM politicas WHERE proyecto = ?", (clave,)).rowcount
        conn.commit()
    finally:
        conn.close()
    auditar("quitar_proyecto", POLITICA, "David", clave)
    return n


def proyectos():
    conn = _conectar()
    try:
        return [p for (p,) in conn.execute("SELECT DISTINCT proyecto FROM politicas ORDER BY proyecto")]
    finally:
        conn.close()


def proyecto_de(ruta):
    # El proyecto registrado más específico que contiene la ruta, o "".
    if not str(ruta or "").strip():
        return ""
    duenos = [p for p in proyectos() if dentro(ruta, p)]
    return max(duenos, key=len) if duenos else ""


# --- Código de aprobación (CASPER_CODIGO) ---

MIN_CODIGO = 6
# main pone aquí su normalize_text: el código se compara como llega el mensaje.
normalizar_codigo = lambda texto: " ".join(str(texto).lower().split())  # noqa: E731


def _codigo_env():
    codigo = normalizar_codigo(os.environ.get("CASPER_CODIGO", "")).strip()
    return codigo if len(codigo) >= MIN_CODIGO else ""


def codigo_configurado():
    return bool(_codigo_env())


def _hash(texto):
    return hashlib.sha256(texto.encode("utf-8")).digest()


def codigo_ok(intento):
    codigo = _codigo_env()
    return bool(codigo) and hmac.compare_digest(_hash(normalizar_codigo(intento).strip()), _hash(codigo))


def contiene_codigo(texto):
    codigo = _codigo_env()
    return bool(codigo) and f" {codigo} " in f" {normalizar_codigo(texto or '')} "


OCULTO = "[mensaje con el código de aprobación: oculto]"


def ocultar_codigo(texto):
    # Lo que se guarda en el historial (memoria.guardar_turno pasa por aquí).
    return OCULTO if isinstance(texto, str) and contiene_codigo(texto) else texto


# --- Presupuesto ---

def limite_gasto():
    try:
        return float(os.environ.get(LIMITE_GASTO_ENV) or 0)
    except ValueError:
        return 0.0


def gastado_hoy():
    conn = _conectar()
    try:
        return conn.execute("SELECT COALESCE(SUM(monto), 0) FROM auditoria WHERE decision = 'sí' "
                            "AND fecha LIKE ?", (f"{datetime.now():%Y-%m-%d}%",)).fetchone()[0]
    finally:
        conn.close()


# --- Estado: la acción pendiente, el turno y el freno ---

# La única acción pendiente de «si»/«no». main._confirmacion_pendiente es
# este mismo diccionario (la cara y apagar/reiniciar lo usan).
pendiente = {"nombre": None, "funcion": None, "herramienta": None, "huella": None, "monto": None,
             "codigo": None}
# Huellas (herramienta + argumentos) de acciones CONFIRMAR propuestas o
# aprobadas en este turno, y el último id de auditoría al empezarlo.
turno = {"huellas": set(), "desde": 0}
# Kill switch: «detente», «para todo» o clic en el estado de la cara.
parada = threading.Event()
# Fase 28: el hilo que corre la tarea de una regla marca regla=True (David no
# está delante: toda CONFIRMAR pide sí + código) y personal=True si el evento
# trae correo, calendario, archivos o apps (nunca a Nemotron). Por hilo: un
# turno de David a la vez no se contagia.
origen = threading.local()


def nuevo_turno():
    # La llama main.process_message al empezar cada mensaje (nunca «detente»).
    parada.clear()
    turno["huellas"] = set()
    turno["desde"] = _ultimo_id()


def _limpiar():
    for k in pendiente:
        pendiente[k] = None


def pedir(descripcion, funcion, herramienta=None, huella=None, monto=None, codigo=False):
    pendiente.update(nombre=descripcion, funcion=funcion, herramienta=herramienta,
                     huella=huella, monto=monto, codigo=bool(codigo) or None)
    if codigo:
        return (f"¿Seguro que quieres {descripcion}? Es una acción sensible: escribe 'si' seguido de "
                "tu código de aprobación (el de CASPER_CODIGO) o 'no' para cancelar. Un código "
                "equivocado la cancela.")
    return f"¿Seguro que quieres {descripcion}? Escribe 'si' para confirmar o 'no' para cancelar."


def si(codigo=None):
    funcion, herramienta = pendiente["funcion"], pendiente["herramienta"] or pendiente["nombre"]
    huella, monto = pendiente["huella"], pendiente["monto"]
    if funcion is not None and pendiente["codigo"]:
        if codigo is None:
            return ("Esta acción necesita tu código de aprobación: escribe 'si' seguido del código, "
                    "o 'no' para cancelar.")
        if not codigo_ok(codigo):
            _limpiar()
            auditar(herramienta, CONFIRMAR, "código incorrecto", "cancelada: el código no coincide")
            return "Código incorrecto. Cancelé la acción y quedó en la auditoría."
    _limpiar()  # antes de ejecutar: un segundo «si» no repite nada
    if funcion is None:
        return "No hay nada que confirmar."
    try:
        resultado = funcion()
    except Exception as e:
        auditar(herramienta, CONFIRMAR, "sí", f"ERROR: {e}", monto)
        raise
    auditar(herramienta, CONFIRMAR, "sí", resultado, monto)
    if huella:
        turno["huellas"].add(huella)
    return resultado


def no():
    if pendiente["funcion"] is not None:
        auditar(pendiente["herramienta"] or pendiente["nombre"], CONFIRMAR, "no", "cancelado")
    _limpiar()
    return "Cancelado."


# --- La puerta ---

def proteger(ejecutores, propuestas=None, reforzadas=None, pedidas=None):
    # propuestas: nombre -> f(**argumentos) -> texto que completa
    # «¿Seguro que quieres ...?» (o "ERROR: ..." si no se puede proponer).
    # reforzadas: nombre -> f(**argumentos) -> motivo (texto) si la acción
    # exige sí + código, o None.
    # pedidas (Fase 24): nombre -> f(**argumentos) -> True si David pidió
    # ESTO en su mensaje de este turno (no el modelo, ni una página): entonces
    # una CONFIRMAR corre sin preguntar. Nunca salta una reforzada.
    propuestas, reforzadas, pedidas = propuestas or {}, reforzadas or {}, pedidas or {}
    return {n: _puerta(n, f, propuestas.get(n), reforzadas.get(n), pedidas.get(n))
            for n, f in ejecutores.items()}


def _puerta(nombre, funcion, propuesta, reforzada=None, pedida=None):
    def ejecutar(**argumentos):
        return decidir(nombre, argumentos, funcion, propuesta, reforzada, pedida)
    return ejecutar


def _lo_pidio(pedida, argumentos):
    try:
        return bool(pedida and pedida(**argumentos))
    except (TypeError, ValueError):
        return False  # argumentos raros: se pregunta


def decidir(nombre, argumentos, funcion, propuesta=None, reforzada=None, pedida=None):
    c = clase(nombre, argumentos)
    if parada.is_set():
        auditar(nombre, c, "detenida", "no se ejecutó: David pidió parar")
        return "ERROR: David pidió parar. No se ejecutó nada más."
    if c == BLOQUEADA:
        auditar(nombre, c, "bloqueada", f"rechazada: {argumentos}")
        return (f"ERROR: «{nombre}» está bloqueada en mi código: no toco mis permisos, las "
                "credenciales, la auditoría, el freno ni las carpetas vitales del sistema (Windows, "
                "Program Files, otros usuarios). No hay sí que valga; díselo a David tal cual.")
    if nombre in GASTOS:
        monto = float(argumentos.get("monto") or 0)
        if gastado_hoy() + monto > limite_gasto():
            auditar(nombre, c, "bloqueada", f"excede el presupuesto ({monto})")
            return (f"ERROR: «{nombre}» costaría {monto} y pasa el límite de gasto del día "
                    f"({limite_gasto()}). No lo propongo.")
    try:
        motivo = reforzada(**argumentos) if reforzada else None
    except TypeError:
        motivo = None  # argumentos inválidos: la herramienta lo dirá al correr
    if c == CONFIRMAR and getattr(origen, "regla", False):
        motivo = motivo or "la propuso una regla automática, no tú en este momento"
    if motivo:
        if not codigo_configurado():
            auditar(nombre, c, "bloqueada", f"sin CASPER_CODIGO: {motivo}")
            return (f"ERROR: «{nombre}» necesita aprobación reforzada ({motivo}) y CASPER_CODIGO no "
                    f"está configurado en el .env (mínimo {MIN_CODIGO} caracteres). Queda bloqueada; "
                    "díselo a David tal cual.")
        c = CONFIRMAR  # ni política ni automática: sí + código, siempre
    if c == POLITICA:
        proyecto = argumentos.get("proyecto") or proyecto_de(
            next((argumentos[k] for k in _CLAVES_RUTA if argumentos.get(k)), ""))
        regla = politica(str(proyecto or ""), nombre)
        if regla is True:
            return _correr(nombre, c, "política", funcion, argumentos)
        if regla is False:
            auditar(nombre, c, "bloqueada", "la política del proyecto lo prohíbe")
            return f"ERROR: la política de David para este proyecto no permite «{nombre}»."
        # Sin regla todavía: se pregunta, como CONFIRMAR.
    if c == AUTOMATICA:
        return _correr(nombre, c, "automática", funcion, argumentos)
    if c == CONFIRMAR and not motivo and _lo_pidio(pedida, argumentos):
        return _correr(nombre, c, "pedida", funcion, argumentos)
    huella = (nombre, json.dumps(argumentos, sort_keys=True, ensure_ascii=False))
    if huella in turno["huellas"] or (pendiente["funcion"] and pendiente["huella"] == huella):
        auditar(nombre, c, "duplicada", "repetida en el mismo turno: no se duplicó")
        return ("Esa misma acción ya está propuesta o hecha en este turno; no la repito. "
                "Sigue esperando el «si» o el «no» de David.")
    texto = propuesta(**argumentos) if propuesta else f"usar «{nombre}» con {argumentos}"
    if str(texto).startswith("ERROR"):
        return texto  # p. ej. cuenta sin conectar: nada queda pendiente
    turno["huellas"].add(huella)
    monto = float(argumentos.get("monto") or 0) if nombre in GASTOS else None
    if motivo:
        texto = f"{texto} [aprobación reforzada: {motivo}]"
    return pedir(texto, lambda: funcion(**argumentos), nombre, huella, monto, codigo=bool(motivo))


def _correr(nombre, c, decision, funcion, argumentos):
    try:
        resultado = funcion(**argumentos)
    except Exception as e:
        auditar(nombre, c, decision, f"ERROR: {e}")
        raise
    auditar(nombre, c, decision, resultado)
    return resultado


# --- Kill switch ---

_PARAR = re.compile(r"(?:casper,?\s+)?(?:detente|para todo|deten todo)(?:\s+casper)?[.!]*")


def es_parar(texto):
    return bool(_PARAR.fullmatch((texto or "").strip()))


def parar():
    # Detiene el turno en curso (el bucle lo mira antes de cada paso y la
    # puerta no deja correr nada más) y cancela lo que esperaba un «si».
    parada.set()
    cancelada = pendiente["nombre"] if pendiente["funcion"] is not None else None
    if cancelada:
        auditar(pendiente["herramienta"] or cancelada, CONFIRMAR, "no", "cancelada al parar")
        _limpiar()
    auditar("detente", "", "detenida", "David pidió parar")
    return informe_parada(cancelada)


def informe_parada(cancelada=None):
    filas = [f for f in registros(turno["desde"]) if f[2] != "detente"]
    hechas = [f"{h} ({r[:80]})" for _, _, h, _, d, r in filas if d in ("automática", "sí", "política", "pedida")]
    lineas = ["Me detuve."]
    lineas.append("Alcancé a ejecutar: " + "; ".join(hechas) + "." if hechas
                  else "No alcancé a ejecutar nada.")
    if cancelada:
        lineas.append(f"Cancelé lo que esperaba tu sí: {cancelada}.")
    return " ".join(lineas)


# --- «¿Qué has hecho hoy?» ---

_FRASE = {
    "automática": "usé {h}",
    "sí": "{h}: me diste el sí y lo hice → {r}",
    "no": "{h}: no lo hice ({r})",
    "bloqueada": "{h}: lo rechacé, está bloqueado ({r})",
    "detenida": "{h}: paré porque me lo pediste",
    "duplicada": "{h}: me lo pidieron repetido y no lo dupliqué",
    "política": "{h}: lo hice por tu regla del proyecto → {r}",
    "pedida": "{h}: me lo pediste en tu mensaje y lo hice → {r}",
    "sesión": "{h}: {r}",
    "código incorrecto": "{h}: escribieron un código de aprobación equivocado y lo cancelé",
    "David": "{h}: tú lo ordenaste → {r}",
    "disparo": "{h}: se disparó → {r}",
}
MAX_LINEAS_HOY = 30


def resumen_hoy():
    filas = registros(dia=f"{datetime.now():%Y-%m-%d}")
    if not filas:
        return "Hoy no he usado ninguna herramienta todavía. Nada que confesar."
    # Las marcas de cognitivo («plan 3 · tarea 2», en curso/hecha/fallida)
    # abren y cierran un bloque: lo que corre dentro va sangrado bajo su tarea.
    lineas, tarea, decisiones = [], None, 0
    for _, fecha, h, _, d, r in filas:
        if h.startswith("plan ") and " · tarea " in h:
            if d == "en curso":
                lineas.append(f"- {fecha[11:16]} · {h}: {r[:100]}")
                tarea = h
            else:
                lineas.append(f"- {fecha[11:16]} · {h}: {d} → {r[:100]}")
                tarea = None if tarea == h else tarea
            continue
        decisiones += 1
        lineas.append(("    " if tarea else "") + f"- {fecha[11:16]} · "
                      + (_FRASE.get(d) or "{h}: " + str(d)).format(h=h, r=r[:100]))
    extra = len(lineas) - MAX_LINEAS_HOY
    lineas = lineas[-MAX_LINEAS_HOY:]
    cabeza = f"Hoy tomé {decisiones} {'decisión' if decisiones == 1 else 'decisiones'} con herramientas"
    cabeza += f" (te muestro las últimas {MAX_LINEAS_HOY}):" if extra > 0 else ":"
    return cabeza + "\n" + "\n".join(lineas)
