# Memoria de Casper (Fase 7): lo que sabe de ti, guardado en SQLite.
# Dos tablas, dos clases de memoria:
# - hechos: datos duraderos ("nací en 2007", "prefiero respuestas cortas").
#   Sobreviven a reinicios. Solo se guardan cuando TÚ dices "recuerda que...".
# - historial: los últimos turnos de la conversación. Es memoria de corto
#   plazo: el cerebro la ve para entender "cuantos años tengo" después de
#   "nací en 2007", pero no pretende ser un diario permanente.
# Fase 16, memoria que aprende (dos tablas más):
# - episodios: un resumen por día de lo que hablamos, hecho por el cerebro
#   al primer arranque del día siguiente. Es lo que Casper recuerda de los
#   días pasados: un resumen, no la transcripción.
# - preferencias: lo que aprendió de David (tono, rutinas, gustos). Lista
#   explícita: David la ve con «qué has aprendido de mí» y la borra con
#   «olvida <n>». Los hechos que David guardó a mano mandan sobre ellas.
# SQLite es de la librería estándar: un archivo, sin servidor, sin claves.
import os
import re
import sqlite3
import unicodedata
from datetime import date, datetime, timedelta

DB_PATH = "casper.db"
# El historial se poda: recordar todo, siempre, no escala. 400 filas (200
# intercambios) para que un día largo llegue entero al resumen del día
# siguiente; con 100, una tarde de conversación perdía su principio.
MAX_TURNOS = 400


def _conectar():
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS hechos ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT NOT NULL, creado TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS historial ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, rol TEXT NOT NULL, "
        "texto TEXT NOT NULL, creado TEXT NOT NULL)")
    # hasta_id: el último turno del historial que cubre el resumen. Si ese
    # día hubo turnos después (resumen forzado a mitad de día), está pendiente.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS episodios ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, fecha TEXT NOT NULL UNIQUE, "
        "resumen TEXT NOT NULL, temas TEXT NOT NULL, cierre TEXT NOT NULL, "
        "hasta_id INTEGER NOT NULL, creado TEXT NOT NULL)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS preferencias ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT NOT NULL, "
        "origen TEXT NOT NULL, creado TEXT NOT NULL)")
    # Fase 23: cuándo miró Casper en vivo. Solo tiempos, nunca contenido.
    conn.execute(
        "CREATE TABLE IF NOT EXISTS sesiones_vivo ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, fuente TEXT NOT NULL, "
        "inicio TEXT NOT NULL, fin TEXT)")
    _migrar(conn)
    return conn


# Fase 25: metadatos (origen, fecha, confianza) añadidos con ALTER TABLE: las
# filas que ya había se quedan y toman los valores por defecto.
# reemplazado_por: un hecho contradicho no se borra, queda apuntando al nuevo.
_COLUMNAS = {
    "hechos": (("origen", "TEXT NOT NULL DEFAULT 'David'"), ("confianza", "REAL NOT NULL DEFAULT 1.0"),
               ("actualizado", "TEXT"), ("reemplazado_por", "INTEGER")),
    "preferencias": (("confianza", "REAL NOT NULL DEFAULT 0.6"), ("actualizado", "TEXT")),
    "episodios": (("origen", "TEXT NOT NULL DEFAULT 'resumen del día'"),
                  ("confianza", "REAL NOT NULL DEFAULT 0.8")),
}
# Índice FTS5 de turnos, episodios y hechos, mantenido por triggers.
_TRIGGERS = (
    "fts_turno_ins AFTER INSERT ON historial BEGIN INSERT INTO memoria_fts (texto, tipo, ref, fecha) "
    "VALUES (new.texto, CASE new.rol WHEN 'usuario' THEN 'david' ELSE 'casper' END, new.id, new.creado); END",
    "fts_turno_del AFTER DELETE ON historial BEGIN DELETE FROM memoria_fts "
    "WHERE tipo IN ('david', 'casper') AND ref = old.id; END",
    "fts_episodio_ins AFTER INSERT ON episodios BEGIN INSERT INTO memoria_fts (texto, tipo, ref, fecha) "
    "VALUES (new.resumen || ' ' || new.temas || ' ' || new.cierre, 'episodio', new.id, new.fecha); END",
    "fts_episodio_del AFTER DELETE ON episodios BEGIN DELETE FROM memoria_fts "
    "WHERE tipo = 'episodio' AND ref = old.id; END",
    "fts_hecho_ins AFTER INSERT ON hechos BEGIN INSERT INTO memoria_fts (texto, tipo, ref, fecha) "
    "VALUES (new.texto, 'hecho', new.id, new.creado); END",
    "fts_hecho_del AFTER DELETE ON hechos BEGIN DELETE FROM memoria_fts "
    "WHERE tipo = 'hecho' AND ref = old.id; END",
)


def _migrar(conn):
    for tabla, columnas in _COLUMNAS.items():
        tiene = {f[1] for f in conn.execute(f"PRAGMA table_info({tabla})")}
        for nombre, tipo in columnas:
            if nombre not in tiene:
                conn.execute(f"ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}")
    nueva = not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'memoria_fts'").fetchone()
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS memoria_fts USING fts5("
                 "texto, tipo UNINDEXED, ref UNINDEXED, fecha UNINDEXED)")
    for trigger in _TRIGGERS:
        conn.execute("CREATE TRIGGER IF NOT EXISTS " + trigger)
    if nueva:  # la base ya tenía memoria: se indexa lo existente una sola vez
        conn.execute("INSERT INTO memoria_fts (texto, tipo, ref, fecha) SELECT texto, CASE rol "
                     "WHEN 'usuario' THEN 'david' ELSE 'casper' END, id, creado FROM historial")
        conn.execute("INSERT INTO memoria_fts (texto, tipo, ref, fecha) SELECT resumen || ' ' || "
                     "temas || ' ' || cierre, 'episodio', id, fecha FROM episodios")
        conn.execute("INSERT INTO memoria_fts (texto, tipo, ref, fecha) "
                     "SELECT texto, 'hecho', id, creado FROM hechos")
    conn.commit()


def _ahora():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# --- Fase 25: hechos con clave, para detectar contradicciones ---

_DICHO = re.compile(r"\bmis? ((?:[a-z0-9]+ ){0,3}?[a-z0-9]+) (?:ahora )?(?:es|son) (?:ahora )?"
                    r"(?:el |la |los |las |un |una )?([^,.;!?]+)")
_DICHO_VERBO = re.compile(r"\b(me llamo|vivo en|trabajo en|estudio en) ([^,.;!?]+)")
_PREGUNTA = re.compile(r"^(?:casper,? )?(?:que|cual|como|cuando|donde|sabes|recuerdas|te acuerdas|"
                       r"es cierto|acaso|verdad)\b")


def clave_de(texto):
    # («color favorito», «rojo», «mi color favorito es el rojo») o None.
    # Sirve para comparar dos hechos sobre lo mismo; nunca para mostrar.
    p = _plano(texto)
    m = _DICHO.search(p) or _DICHO_VERBO.search(p)
    if not m:
        return None
    return m.group(1), m.group(2).strip(), m.group(0).strip()


def guardar_hecho(texto, origen="David"):
    # Devuelve el id del hecho (el nuevo, o el que ya decía lo mismo).
    return registrar_hecho(texto, origen)["id"]


def registrar_hecho(texto, origen="David"):
    # {"id", "antes", "ahora", "repetido"}. Mismo hecho: sube confianza y fecha.
    # Misma clave con otro valor: el viejo queda reemplazado (no borrado).
    nuevo = clave_de(texto)
    conn = _conectar()
    try:
        for hid, viejo in conn.execute("SELECT id, texto FROM hechos WHERE reemplazado_por IS NULL "
                                       "ORDER BY id").fetchall():
            antes = clave_de(viejo)
            igual = _plano(viejo).strip(" .") == _plano(texto).strip(" .")
            if igual or (nuevo and antes and antes[:2] == nuevo[:2]):
                conn.execute("UPDATE hechos SET confianza = MIN(1.0, confianza + 0.1), actualizado = ? "
                             "WHERE id = ?", (_ahora(), hid))
                conn.commit()
                return {"id": hid, "antes": None, "ahora": None, "repetido": True}
            if nuevo and antes and antes[0] == nuevo[0]:
                cur = conn.execute("INSERT INTO hechos (texto, creado, origen) VALUES (?, ?, ?)",
                                   (texto, _ahora(), origen))
                conn.execute("UPDATE hechos SET reemplazado_por = ?, actualizado = ? WHERE id = ?",
                             (cur.lastrowid, _ahora(), hid))
                conn.commit()
                return {"id": cur.lastrowid, "antes": antes[1], "ahora": nuevo[1], "repetido": False}
        cur = conn.execute("INSERT INTO hechos (texto, creado, origen) VALUES (?, ?, ?)",
                           (texto, _ahora(), origen))
        conn.commit()
        return {"id": cur.lastrowid, "antes": None, "ahora": None, "repetido": False}
    finally:
        conn.close()


def contradice(mensaje):
    # La frase del mensaje que cambia un hecho guardado («mi color favorito es
    # el rojo» con «...azul» guardado), o None. Las preguntas no cuentan.
    dicho = clave_de(mensaje)
    if not dicho or _PREGUNTA.match(_plano(mensaje)):
        return None
    for _, viejo in listar_hechos():
        antes = clave_de(viejo)
        if antes and antes[0] == dicho[0] and antes[1] != dicho[1]:
            return dicho[2]
    return None


def listar_hechos():
    # [(id, texto)] vigentes (los reemplazados no), en orden de creación.
    conn = _conectar()
    try:
        return conn.execute("SELECT id, texto FROM hechos WHERE reemplazado_por IS NULL "
                            "ORDER BY id").fetchall()
    finally:
        conn.close()


def metadatos(tabla, fila_id):
    # {columna: valor} de una fila: origen, fecha y confianza, para depurar y probar.
    conn = _conectar()
    conn.row_factory = sqlite3.Row
    try:
        fila = conn.execute(f"SELECT * FROM {tabla} WHERE id = ?", (fila_id,)).fetchone()
        return dict(fila) if fila else None
    finally:
        conn.close()


def borrar_hecho(numero):
    # Borra por posición (1 = el primer hecho) y devuelve su texto, o None.
    hechos = listar_hechos()
    try:
        hid, texto = hechos[int(numero) - 1]
    except (ValueError, IndexError):
        return None
    conn = _conectar()
    try:
        conn.execute("DELETE FROM hechos WHERE id = ?", (hid,))
        conn.commit()
    finally:
        conn.close()
    return texto


def guardar_turno(rol, texto):
    # rol: "usuario" o "casper". Después de guardar, poda lo viejo.
    import juicio  # aquí y no arriba: juicio importa memoria
    texto = juicio.ocultar_codigo(texto)  # Fase 26: el código de aprobación nunca al historial
    conn = _conectar()
    try:
        conn.execute("INSERT INTO historial (rol, texto, creado) VALUES (?, ?, ?)",
                     (rol, texto, _ahora()))
        conn.execute(
            "DELETE FROM historial WHERE id NOT IN "
            "(SELECT id FROM historial ORDER BY id DESC LIMIT ?)", (MAX_TURNOS,))
        conn.commit()
    finally:
        conn.close()


def obtener_historial(n=10):
    # Los últimos n turnos, en orden cronológico (el más viejo primero).
    conn = _conectar()
    try:
        filas = conn.execute(
            "SELECT rol, texto FROM historial ORDER BY id DESC LIMIT ?",
            (n,)).fetchall()
        return list(reversed(filas))
    finally:
        conn.close()


def limpiar_memoria():
    # Borra toda la memoria. No hay papelera: pregúntale al usuario antes.
    conn = _conectar()
    try:
        for tabla in ("hechos", "historial", "episodios", "preferencias", "sesiones_vivo",
                      "memoria_fts"):
            conn.execute(f"DELETE FROM {tabla}")
        conn.commit()
    finally:
        conn.close()


# --- Fase 16: episodios (qué pasó cada día) ---

MAX_EPISODIOS_CONTEXTO = 5      # episodios que entran al prompt, como mucho
MAX_CARACTERES_EPISODIOS = 1800  # y su tope de texto, sumados
MAX_RESUMEN = 350               # un resumen largo se corta en el prompt
EPISODIOS_RECIENTES = 3          # los más nuevos entran siempre (si caben)
EPISODIOS_EN_LISTA = 7          # los que muestra «qué has aprendido de mí»
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
MESES = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre")


def _plano(texto):
    # Minúsculas y sin tildes: para comparar, nunca para mostrar.
    texto = unicodedata.normalize("NFD", (texto or "").lower())
    return "".join(c for c in texto if not unicodedata.combining(c))


def dias_pendientes(hoy, incluir_hoy=False):
    # {fecha: [(id, rol, texto)]} de los días con turnos que ningún episodio
    # cubre todavía. Hoy solo si se fuerza: el día aún no ha terminado.
    conn = _conectar()
    try:
        dias = conn.execute("SELECT substr(creado, 1, 10) AS d, MAX(id) FROM historial "
                            "GROUP BY d ORDER BY d").fetchall()
        cubiertos = dict(conn.execute("SELECT fecha, hasta_id FROM episodios").fetchall())
        limite = hoy.isoformat()
        pendientes = {}
        for d, ultimo in dias:
            if (d < limite or (incluir_hoy and d == limite)) and ultimo > cubiertos.get(d, 0):
                pendientes[d] = conn.execute(
                    "SELECT id, rol, texto FROM historial WHERE substr(creado, 1, 10) = ? "
                    "ORDER BY id", (d,)).fetchall()
        return pendientes
    finally:
        conn.close()


def guardar_episodio(fecha, resumen, temas, cierre, hasta_id):
    # Un episodio por día: resumir otra vez el mismo día lo reemplaza. DELETE
    # explícito (no OR REPLACE): así el trigger saca el viejo del índice.
    conn = _conectar()
    try:
        conn.execute("DELETE FROM episodios WHERE fecha = ?", (fecha,))
        conn.execute("INSERT INTO episodios (fecha, resumen, temas, cierre, hasta_id, "
                     "creado) VALUES (?, ?, ?, ?, ?, ?)",
                     (fecha, resumen, ", ".join(temas), cierre, hasta_id, _ahora()))
        conn.commit()
    finally:
        conn.close()


def listar_episodios():
    # [(id, fecha, resumen, temas, cierre)], del más viejo al más nuevo.
    conn = _conectar()
    try:
        return conn.execute("SELECT id, fecha, resumen, temas, cierre FROM episodios "
                            "ORDER BY fecha").fetchall()
    finally:
        conn.close()


def borrar_episodio(eid):
    # Olvidar un día es olvidarlo entero: también sus turnos, o el próximo
    # arranque lo volvería a resumir.
    conn = _conectar()
    try:
        fila = conn.execute("SELECT fecha FROM episodios WHERE id = ?", (eid,)).fetchone()
        if fila:
            conn.execute("DELETE FROM episodios WHERE id = ?", (eid,))
            conn.execute("DELETE FROM historial WHERE substr(creado, 1, 10) = ?", fila)
            conn.commit()
    finally:
        conn.close()


def ultimo_episodio(hoy):
    # El episodio más reciente ANTERIOR a hoy (fecha, resumen, temas, cierre), o None.
    conn = _conectar()
    try:
        return conn.execute("SELECT fecha, resumen, temas, cierre FROM episodios WHERE fecha < ? "
                            "ORDER BY fecha DESC LIMIT 1", (hoy.isoformat(),)).fetchone()
    finally:
        conn.close()


def leer_resumen(texto):
    # La respuesta del cerebro al resumir un día, en el formato que se le
    # pide (ver main._resumir_dia). Devuelve None si no trae RESUMEN: un
    # resumen vacío o con otro formato no se guarda, se reintenta otro día.
    datos = {"resumen": [], "temas": [], "cierre": [], "preferencias": []}
    actual = None
    for linea in (texto or "").splitlines():
        linea = linea.strip()
        # Gemini a veces lo marca en negrita: «**RESUMEN:**» o «**RESUMEN**:».
        clave = re.match(r"^\**(RESUMEN|TEMAS|CIERRE|PREFERENCIAS)\**\s*:\s*\**\s*(.*)$", linea, re.I)
        if clave:
            actual, linea = clave.group(1).lower(), clave.group(2).strip()
        if not actual or not linea:
            continue
        if actual == "temas":
            datos["temas"] += [t.strip(" .") for t in linea.split(",") if t.strip(" .")]
        elif actual == "preferencias":
            linea = linea.lstrip("-•* ").strip()
            if linea and _plano(linea).strip(" .") not in ("ninguna", "ninguno", "no hay"):
                datos["preferencias"].append(linea)
        else:
            datos[actual].append(linea)
    resumen = " ".join(datos["resumen"]).strip()
    if not resumen:
        return None
    return {"resumen": resumen, "temas": datos["temas"][:5],
            "cierre": " ".join(datos["cierre"]).strip().rstrip("."),
            "preferencias": datos["preferencias"]}


def consolidar(resumir, hoy=None, incluir_hoy=False):
    # Un episodio por día pendiente: UNA llamada al cerebro por día, nunca
    # por turno. resumir(fecha, turnos, hechos, preferencias) -> texto; la
    # pone main (es la que habla con el cerebro). Si falla (sin red), la
    # excepción sube: los días ya resumidos quedan, los demás esperan al
    # próximo arranque. Devuelve las fechas resumidas.
    hoy = hoy or date.today()
    hechas = []
    for fecha, turnos in dias_pendientes(hoy, incluir_hoy).items():
        datos = leer_resumen(resumir(fecha, [(rol, t) for _, rol, t in turnos],
                                     [t for _, t in listar_hechos()],
                                     [t for _, t in listar_preferencias()]))
        if datos is None:
            continue
        guardar_episodio(fecha, datos["resumen"], datos["temas"], datos["cierre"], turnos[-1][0])
        for p in datos["preferencias"]:
            guardar_preferencia(p, f"episodio {fecha}")
        hechas.append(fecha)
    return hechas


# --- Fase 16: preferencias aprendidas (visibles, nunca silenciosas) ---

# Palabras de relleno al comparar preferencias: «Tono que pidió David» y «Le
# gusta que...» no hacen distintas dos preferencias que dicen lo mismo.
_RELLENO = {"tono", "pidio", "gusta", "gustan", "prefie", "quiere", "siempre", "respon"}


def _parecidas(a, b):
    pa, pb = _plano(a).strip(" ."), _plano(b).strip(" .")
    if pa == pb or (len(pb) > 10 and pb in pa) or (len(pa) > 10 and pa in pb):
        return True
    ra, rb = _raices(a) - _RELLENO, _raices(b) - _RELLENO
    return bool(ra and rb) and len(ra & rb) / len(ra | rb) >= 0.5


def guardar_preferencia(texto, origen):
    # Devuelve el id, o None si no se guarda: ya dicha por un hecho (lo que
    # David guardó a mano no se duplica como "aprendido"), o repetida: una
    # sola fila, que sube de confianza y de fecha (Fase 25, caso sabelotodo).
    texto = (texto or "").strip()
    if not _plano(texto).strip(" ."):
        return None
    if any(_parecidas(texto, t) for _, t in listar_hechos()):
        return None
    for pid, t in listar_preferencias():
        if _parecidas(texto, t):
            conn = _conectar()
            try:
                conn.execute("UPDATE preferencias SET confianza = MIN(1.0, confianza + 0.1), "
                             "actualizado = ? WHERE id = ?", (_ahora(), pid))
                conn.commit()
            finally:
                conn.close()
            return None
    conn = _conectar()
    try:
        cur = conn.execute("INSERT INTO preferencias (texto, origen, creado) VALUES (?, ?, ?)",
                           (texto, origen, _ahora()))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def listar_preferencias():
    # [(id, texto)] en orden de creación.
    conn = _conectar()
    try:
        return conn.execute("SELECT id, texto FROM preferencias ORDER BY id").fetchall()
    finally:
        conn.close()


def _borrar(tabla, fila_id):
    conn = _conectar()
    try:
        conn.execute(f"DELETE FROM {tabla} WHERE id = ?", (fila_id,))
        conn.commit()
    finally:
        conn.close()


# --- «¿Qué has aprendido de mí?» y «olvida <n>»: una sola numeración ---
# Hechos primero, luego preferencias, luego los episodios recientes. Con
# solo hechos, los números son los de siempre: «olvida 2» no cambia.

def aprendido():
    # [(tipo, id, texto)] en el orden en que se muestran y se numeran.
    episodios = list(reversed(listar_episodios()))[:EPISODIOS_EN_LISTA]
    return ([("hecho", i, t) for i, t in listar_hechos()]
            + [("preferencia", i, t) for i, t in listar_preferencias()]
            + [("episodio", e[0], f"{e[1]}: {e[2]}") for e in episodios])


def olvidar(numero):
    # Borra el elemento número <numero> de aprendido(). Devuelve (tipo, texto) o None.
    try:
        tipo, fila_id, texto = aprendido()[int(numero) - 1]
    except (ValueError, IndexError):
        return None
    if int(numero) < 1:
        return None
    if tipo == "episodio":
        borrar_episodio(fila_id)
    else:
        _borrar("hechos" if tipo == "hecho" else "preferencias", fila_id)
    return tipo, texto


# --- Contexto para el cerebro: acotado, relevante y reciente ---

_VACIAS = {"que", "para", "como", "esto", "este", "esta", "pero", "cuando", "donde", "sobre",
           "hablamos", "hablar", "hablando", "dijiste", "dije", "recuerdas", "acuerdas", "ayer",
           "anteayer", "antier", "casper", "david", "tengo", "tienes", "hace", "dias", "algo",
           "todo", "nada", "porque", "entonces", "bueno", "hola", "gracias", "quiero", "puedes",
           "estuvimos", "estabamos", "habiamos", "sabes", "dime", "cual", "quien", "pasado"}
_NUMEROS = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7}


def _raices(texto):
    # Palabras con contenido, recortadas a 6 letras: «proyecto» y «proyectos»
    # cuentan como la misma. Sin dependencias: los embeddings son opción futura.
    return {p[:6] for p in re.findall(r"[a-z0-9]+", _plano(texto))
            if len(p) >= 4 and p not in _VACIAS}


def fechas_pedidas(mensaje, hoy):
    # Días que el mensaje nombra («ayer», «anteayer», «hace 3 días»,
    # «el lunes», «el 9 de diciembre»), como fechas ISO. Pura.
    m = _plano(mensaje)
    fechas = []
    if re.search(r"\b(?:anteayer|antier)\b", m):
        fechas.append(hoy - timedelta(days=2))
    if re.search(r"\bayer\b", m):
        fechas.append(hoy - timedelta(days=1))
    for n in re.findall(r"\bhace (\d+|un|una|dos|tres|cuatro|cinco|seis|siete) dias?\b", m):
        fechas.append(hoy - timedelta(days=int(_NUMEROS.get(n, n))))
    for dia in re.findall(r"\bel (lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b", m):
        atras = (hoy.weekday() - [_plano(d) for d in DIAS].index(dia)) % 7 or 7
        fechas.append(hoy - timedelta(days=atras))
    for d, mes in re.findall(r"\b(\d{1,2}) de (" + "|".join(MESES) + r")\b", m):
        try:
            f = date(hoy.year, MESES.index(mes) + 1, int(d))
        except ValueError:
            continue
        fechas.append(f if f <= hoy else f.replace(year=hoy.year - 1))
    return list(dict.fromkeys(f.isoformat() for f in fechas))


def _fecha_legible(fecha):
    f = date.fromisoformat(fecha)
    return f"{DIAS[f.weekday()]} {f.day} de {MESES[f.month - 1]} de {f.year}"


def episodios_para(mensaje, hoy):
    # Líneas para el prompt: los días que el mensaje nombra, los relevantes
    # por palabras y los más recientes, sin pasar de MAX_EPISODIOS_CONTEXTO
    # ni de MAX_CARACTERES_EPISODIOS. Un día nombrado sin episodio se dice
    # explícitamente, para que el cerebro no invente la conversación.
    episodios = listar_episodios()
    por_fecha = {e[1]: e for e in episodios}
    pedidas = [f for f in fechas_pedidas(mensaje, hoy) if f < hoy.isoformat()]
    palabras = _raices(mensaje)
    puntos = sorted(((len(palabras & _raices(e[2] + " " + e[3])), e[1]) for e in episodios),
                    reverse=True)
    relevantes = [f for p, f in puntos if p > 0][:EPISODIOS_RECIENTES]
    recientes = [e[1] for e in reversed(episodios)][:EPISODIOS_RECIENTES]
    elegidas, usados = [], 0
    for fecha in dict.fromkeys(pedidas + relevantes + recientes):
        if len(elegidas) >= MAX_EPISODIOS_CONTEXTO:
            break
        if fecha in por_fecha:
            _, _, resumen, temas, _ = por_fecha[fecha]
            if len(resumen) > MAX_RESUMEN:
                resumen = resumen[:MAX_RESUMEN].rsplit(" ", 1)[0] + "…"
            linea = f"{_fecha_legible(fecha)} ({fecha}): {resumen}" + (f" [temas: {temas}]" if temas else "")
        else:
            linea = (f"{_fecha_legible(fecha)} ({fecha}): NO HAY EPISODIO de ese día. Si David "
                     "pregunta por él, dile que no lo tienes; no inventes la conversación.")
        if usados + len(linea) > MAX_CARACTERES_EPISODIOS:
            continue
        elegidas.append((fecha, linea))
        usados += len(linea)
    return [linea for _, linea in sorted(elegidas)]


MAX_PREFERENCIAS_CONTEXTO = 20

# --- Fase 25: recuperación FTS5 (lo relevante más allá de 8 turnos y 5 episodios) ---

MAX_CARACTERES_RECUERDOS = 1200  # presupuesto de lo recuperado, sumado
MAX_RECUERDO = 300               # un recuerdo largo se corta
TURNOS_EN_CONTEXTO = 8           # los que ya van como historial: no se repiten
_ETIQUETAS = {"david": "David dijo", "casper": "Casper respondió", "episodio": "episodio",
              "hecho": "hecho que ya cambió"}


def recuperar(mensaje, hoy=None, excluir_fechas=(), presupuesto=MAX_CARACTERES_RECUERDOS):
    # Líneas para el prompt: turnos, episodios y hechos reemplazados que la
    # búsqueda encuentra, por relevancia (bm25) pesada por recencia, sin pasar
    # del presupuesto. Lo que ya va en el contexto (últimos turnos, episodios
    # elegidos, hechos vigentes) no se repite.
    raices = _raices(mensaje)
    if not raices:
        return []
    consulta = " OR ".join(f'"{r}"*' for r in sorted(raices))
    hoy = hoy or date.today()
    conn = _conectar()
    try:
        recientes = {i for (i,) in conn.execute("SELECT id FROM historial ORDER BY id DESC LIMIT ?",
                                                (TURNOS_EN_CONTEXTO,))}
        vigentes = {i for (i,) in conn.execute("SELECT id FROM hechos WHERE reemplazado_por IS NULL")}
        filas = conn.execute("SELECT tipo, ref, fecha, texto, bm25(memoria_fts) FROM memoria_fts "
                             "WHERE memoria_fts MATCH ? ORDER BY bm25(memoria_fts) LIMIT 40",
                             (consulta,)).fetchall()
    finally:
        conn.close()
    puntuados = []
    for tipo, ref, fecha, texto, rango in filas:
        if ((tipo in ("david", "casper") and ref in recientes) or (tipo == "hecho" and ref in vigentes)
                or (tipo == "episodio" and fecha in excluir_fechas)):
            continue
        try:
            edad = max(0, (hoy - date.fromisoformat(fecha[:10])).days)
        except ValueError:
            edad = 365
        puntuados.append((-rango * (1 + 1 / (1 + edad / 30)), fecha[:10], tipo, texto))
    lineas, usados = [], 0
    for _, fecha, tipo, texto in sorted(puntuados, reverse=True):
        if len(texto) > MAX_RECUERDO:
            texto = texto[:MAX_RECUERDO].rsplit(" ", 1)[0] + "…"
        linea = f"{fecha} ({_ETIQUETAS[tipo]}): {texto}"
        if usados + len(linea) > presupuesto:
            continue
        lineas.append(linea)
        usados += len(linea)
    return lineas


def contexto_aprendido(mensaje, hoy=None):
    # Lo que la Fase 16 añade al contexto del cerebro. Vacío = el de siempre.
    hoy = hoy or date.today()
    episodios = episodios_para(mensaje, hoy)
    elegidas = {re.search(r"\((\d{4}-\d{2}-\d{2})\)", e).group(1) for e in episodios}
    return {"preferencias": [t for _, t in listar_preferencias()][-MAX_PREFERENCIAS_CONTEXTO:],
            "episodios": episodios,
            "recuerdos": recuperar(mensaje, hoy, elegidas)}


# --- Fase 23: registro de sesiones en vivo (inicio y fin, sin contenido) ---

def inicio_sesion_vivo(fuente):
    conn = _conectar()
    try:
        cur = conn.execute("INSERT INTO sesiones_vivo (fuente, inicio) VALUES (?, ?)",
                           (fuente, _ahora()))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def fin_sesion_vivo(sid):
    conn = _conectar()
    try:
        conn.execute("UPDATE sesiones_vivo SET fin = ? WHERE id = ?", (_ahora(), sid))
        conn.commit()
    finally:
        conn.close()


def sesiones_vivo(n=10):
    # [(fuente, inicio, fin o None)] de las n últimas, la más reciente primero.
    conn = _conectar()
    try:
        return conn.execute("SELECT fuente, inicio, fin FROM sesiones_vivo "
                            "ORDER BY id DESC LIMIT ?", (n,)).fetchall()
    finally:
        conn.close()
