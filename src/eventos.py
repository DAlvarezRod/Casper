# Motor de eventos de Casper (Fase 28): reacciona a lo que pasa, no solo a mensajes.
#
# Reglas deterministas vigilan (un hilo que mira cada TICK segundos); el LLM
# solo despierta cuando una regla con acción «tarea» dispara. Nada de bucle
# permanente de modelo.
#
#   Fuentes: tiempo (hora diaria, cuenta atrás, cada N), correo y calendario
#   (revisión periódica, intervalo configurable), sistema (batería, app que se
#   cuelga o se cierra, archivo nuevo en carpeta, USB) y Casper (plan o sesión
#   de Terra terminada, cuota, token de Google por vencer).
#
# Seguridad:
#   - Solo David crea, edita, pausa o borra reglas, por comando (comando()):
#     process_message es la única entrada y el modelo no tiene herramienta
#     para tocarlas.
#   - El contenido de un correo o archivo que dispara una regla es DATO: la
#     acción es la que David escribió. En una tarea, el dato va aparte,
#     marcado, y el turno corre con juicio.origen.regla: toda acción CONFIRMAR
#     exige sí + código (David no estaba delante cuando se propuso).
#   - Correo, calendario, archivos y apps nunca van a Nemotron (juicio.origen.personal).
#   - Cada disparo queda en la auditoría.
import base64
import collections
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timedelta

import control
import juicio
import memoria

TICK = 15                      # s entre vueltas del vigilante
ANTISPAM = 300                 # s mínimos entre dos disparos de una regla (defecto)
REVISION_DEFECTO = 5           # min entre revisiones de correo y calendario
SILENCIO_DEFECTO = "23:00-07:00"
AVISO_TOKEN_DIAS = 6           # el refresh token de Google (app en pruebas) vence a los 7 días
# Fuentes cuyo dato no es personal: sus tareas pueden ir a cualquier modelo.
NO_PERSONALES = ("tiempo", "bateria", "brillo", "usb")

FABRICA = (
    "cuando el token de google este por vencer, avisame para reconectarlo",
    "cuando la bateria baje del 20%, avisame",
    "cuando llegue un correo importante, avisame",
    "cuando falten 15 minutos para un evento, avisame",
    "cuando termine un plan o una sesion de terra, avisame",
)

# Hooks: la cara pone al_avisar (mensaje en la cara) y es_frontal; main pone
# al_ejecutar(accion, dato, personal) -> texto (el bucle normal, con juicio).
al_avisar = None
al_ejecutar = None
es_frontal = lambda: False  # noqa: E731
# main pone su tabla de apps («bloc de notas» -> notepad.exe) para vigilar el proceso correcto.
apps = {}


# --- Base de datos ---

def _db():
    conn = sqlite3.connect(memoria.DB_PATH)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS reglas ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT NOT NULL, fuente TEXT NOT NULL, "
        "condicion TEXT NOT NULL, accion TEXT NOT NULL, tipo TEXT NOT NULL, "
        "activa INTEGER NOT NULL DEFAULT 1, max_disparos INTEGER, disparos INTEGER NOT NULL DEFAULT 0, "
        "intervalo INTEGER NOT NULL, urgente INTEGER NOT NULL DEFAULT 0, silencio TEXT, "
        "ultimo REAL, creada REAL NOT NULL, fabrica INTEGER NOT NULL DEFAULT 0)")
    conn.execute("CREATE TABLE IF NOT EXISTS eventos_config (clave TEXT PRIMARY KEY, valor TEXT)")
    return conn


def _config(clave, defecto=None):
    conn = _db()
    try:
        fila = conn.execute("SELECT valor FROM eventos_config WHERE clave = ?", (clave,)).fetchone()
    finally:
        conn.close()
    return defecto if fila is None else fila[0]


def _fijar(clave, valor):
    conn = _db()
    try:
        conn.execute("INSERT OR REPLACE INTO eventos_config VALUES (?, ?)", (clave, str(valor)))
        conn.commit()
    finally:
        conn.close()


_COLUMNAS = ("id", "texto", "fuente", "condicion", "accion", "tipo", "activa", "max_disparos",
             "disparos", "intervalo", "urgente", "silencio", "ultimo", "creada", "fabrica")


def reglas():
    _sembrar_fabrica()
    conn = _db()
    try:
        filas = conn.execute(f"SELECT {', '.join(_COLUMNAS)} FROM reglas ORDER BY id").fetchall()
    finally:
        conn.close()
    lista = [dict(zip(_COLUMNAS, f)) for f in filas]
    for r in lista:
        r["condicion"] = json.loads(r["condicion"])
    return lista


def _guardar(r, fabrica=False):
    conn = _db()
    try:
        cur = conn.execute(
            "INSERT INTO reglas (texto, fuente, condicion, accion, tipo, max_disparos, intervalo, "
            "urgente, silencio, creada, fabrica) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (r["texto"], r["fuente"], json.dumps(r["condicion"]), r["accion"], r["tipo"],
             r["max_disparos"], r["intervalo"], int(r["urgente"]), r.get("silencio"),
             fuentes["reloj"](), int(fabrica)))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _actualizar(rid, **campos):
    if "condicion" in campos:
        campos["condicion"] = json.dumps(campos["condicion"])
    conn = _db()
    try:
        conn.execute(f"UPDATE reglas SET {', '.join(f'{k} = ?' for k in campos)} WHERE id = ?",
                     (*campos.values(), rid))
        conn.commit()
    finally:
        conn.close()


def _borrar(rid):
    conn = _db()
    try:
        conn.execute("DELETE FROM reglas WHERE id = ?", (rid,))
        conn.commit()
    finally:
        conn.close()
    _vistos.pop(rid, None)


def _sembrar_fabrica():
    # Una sola vez por base: si David borra una de fábrica, no vuelve.
    if _config("fabrica"):
        return
    _fijar("fabrica", 1)
    for texto in FABRICA:
        _guardar(interpretar(texto), fabrica=True)


def activos():
    return _config("activos", "1") == "1"


def silencio_global():
    return _config("silencio", SILENCIO_DEFECTO)


def revision_min():
    return max(1, int(_config("revision", REVISION_DEFECTO)))


# --- Interpretar «cuando <condición>, <acción>» (determinista: sin modelo) ---

def _segundos(cantidad, unidad):
    return int(cantidad) * (3600 if unidad.startswith("hora") else 60)


def _hhmm(digitos, ampm=""):
    # El texto llega normalizado: «6:30» es «630», «6am» es «6 am».
    h, m = (int(digitos), 0) if len(digitos) <= 2 else (int(digitos[:-2]), int(digitos[-2:]))
    if ampm == "pm" and h < 12:
        h += 12
    if ampm == "am" and h == 12:
        h = 0
    if h > 23 or m > 59:
        raise ValueError("esa hora no existe")
    return f"{h:02d}:{m:02d}"


_CASPER = {"token": r"\btoken\b", "plan": r"\b(?:termine|acabe)n? (?:un |el |mi )?plan\b",
           "terra": r"\bterra\b", "cuota": r"\bcuota\b"}


def _condicion(c):
    # (fuente, parámetros) o None si no es una condición que sé vigilar.
    c = c.strip()
    casper = [e for e, p in _CASPER.items() if re.search(p, c)]
    if casper:
        return "casper", {"eventos": casper}
    m = re.search(r"(?:todos los dias|cada dia)(?: a las?)? (\d{1,4})\s*(am|pm)?\b", c)
    if m:
        return "tiempo", {"hora": _hhmm(m.group(1), m.group(2) or "")}
    m = re.search(r"\b(?:en|dentro de|pasen) (\d+) (minutos?|horas?)\b", c)
    if m and not re.search(r"evento|reunion", c):
        return "tiempo", {"en": fuentes["reloj"]() + _segundos(*m.groups())}
    m = re.search(r"\bcada (\d+) (minutos?|horas?)\b", c)
    if m:
        return "tiempo", {"cada": _segundos(*m.groups())}
    m = re.search(r"bateria\D*(\d{1,3})", c)
    if m:
        return "bateria", {"umbral": int(m.group(1))}
    # Solo «por debajo»: «suba de 80%» no encaja y recibe el aviso de regla no creada.
    m = re.search(r"brillo.*?\b(?:baje|menos|debajo|bajo)\D*(\d{1,3})", c)
    if m:
        return "brillo", {"umbral": int(m.group(1))}
    if re.search(r"\busb\b", c):
        cambios = [x for x, p in (("conectado", r"(?<!des)conect"), ("desconectado", r"desconect"))
                   if re.search(p, c)]
        return "usb", {"cambios": cambios or ["conectado", "desconectado"]}
    m = re.search(r"archivo.* en (.+)$", c)
    if m:
        carpeta = m.group(1).strip().strip('"')
        if not os.path.isdir(carpeta):
            raise ValueError(f"no encuentro la carpeta {carpeta}")
        return "archivo", {"carpeta": carpeta}
    if re.search(r"correo|e-?mail", c):
        p = {}
        m = re.search(r"\bde (\S+)", c)
        if m:
            p["de"] = m.group(1)
        m = re.search(r"\b(?:que diga|con la palabra|sobre|que mencione) (.+)$", c)
        if m:
            p["palabra"] = m.group(1).strip()
        if "importante" in c:
            p["importante"] = True
        return "correo", p
    if re.search(r"evento|reunion", c):
        p = {}
        m = re.search(r"(\d+) minutos?", c)
        if m:
            p["antes"] = int(m.group(1)) * 60
        if re.search(r"cambie|modifique|mueva", c):
            p["cambio"] = True
        if re.search(r"cancel", c):
            p["cancelado"] = True
        return ("calendario", p) if p else None
    m = re.search(r"\b(?:se )?(abra|abre|inicie|arranque|congele|cuelgue|bloquee|cierre)n? "
                  r"(?:el |la |mi )?(.+)$", c)
    if m:
        app, verbo = m.group(2).strip(), m.group(1)
        como = "cerrada" if verbo == "cierre" else "colgada" if verbo in ("congele", "cuelgue", "bloquee") \
            else "abierta"
        p = {"app": app, "como": como}
        proceso = apps.get(app, "").lower().removesuffix(".exe")
        if proceso and proceso != app:
            p["proceso"] = proceso
        return "app", p
    return None


_AVISAR = re.compile(r"^(?:avisame|avisa|dime|notificame|recuerdame)\b")
# Suena a regla aunque la acción no sea avisar: entonces nunca va al modelo (escritura fantasma).
_SUENA = re.compile(r"(?:cada vez que|(?:avisame|avisa|notificame|me avisas) cuando)\b")


def _plano(t):
    t = unicodedata.normalize("NFD", (t or "").lower())
    return "".join(ch for ch in t if not unicodedata.combining(ch)).strip()


def _como_regla(t):
    # Variantes habladas -> «cuando <condición>, <acción>». t ya va en minúsculas y sin tildes.
    t = re.sub(r"[¿?¡!]", "", t).strip(" .")
    t = re.sub(r",?\s*\b(?:vale|ok|okay|porfa|por favor)$", "", t).strip(" ,.")
    t = re.sub(r"^cada vez que\b", "cuando", t)
    m = re.match(r"(?:avisame|avisa|notificame|me avisas) cuando (.+)$", t)
    if m:
        t = f"cuando {m.group(1)}, avisame"
    t = re.sub(r"\bme (?:avisas|avisa|notificas)\b", "avisame", t)
    m = re.fullmatch(r"cuando ([^,]+?)\s+(avisame.*)", t)
    if m:
        t = f"cuando {m.group(1)}, {m.group(2)}"
    return t


def _accion(a):
    # (acción limpia, extras). Los modificadores los escribe David en la acción.
    a, extra = a.strip(" ."), {"urgente": False, "max_disparos": None, "intervalo": None}
    if re.search(r"\burgente\b", a):
        extra["urgente"] = True
        a = re.sub(r",?\s*\b(?:es )?urgente\b", "", a)
    m = re.search(r",?\s*\b(?:como )?maximo (\d+) (?:veces|vez)\b", a)
    if m:
        extra["max_disparos"] = int(m.group(1))
        a = a.replace(m.group(0), "")
    m = re.search(r",?\s*\bcomo mucho cada (\d+) minutos?\b", a)
    if m:
        extra["intervalo"] = int(m.group(1)) * 60
        a = a.replace(m.group(0), "")
    return a.strip(" ,."), extra


def interpretar(texto):
    # Regla lista para guardar, o None si no es «cuando <condición>, <acción>».
    # ValueError con el motivo si la condición se entiende pero es imposible.
    m = re.fullmatch(r"cuando (.+?),\s*(.+)", texto.strip())
    if not m:
        return None
    cond = _condicion(m.group(1))
    if cond is None:
        return None
    accion, extra = _accion(m.group(2))
    if not accion:
        return None
    fuente, condicion = cond
    intervalo = extra["intervalo"]
    if intervalo is None:
        intervalo = min(ANTISPAM, condicion.get("cada", ANTISPAM))
    return {"texto": f"cuando {m.group(1).strip()}, {accion}", "fuente": fuente,
            "condicion": condicion, "accion": accion,
            "tipo": "avisar" if _AVISAR.match(accion) else "tarea",
            "max_disparos": extra["max_disparos"] or (1 if "en" in condicion else None),
            "intervalo": intervalo, "urgente": extra["urgente"]}


# --- Fuentes reales (las pruebas las sustituyen todas) ---

def _correo_real():
    from conectores.gmail import Gmail, _cabeceras
    g = Gmail()
    datos = g.http("GET", "messages", params={"q": "is:unread in:inbox newer_than:1d",
                                              "maxResults": 10}) or {}
    correos = []
    for m in datos.get("messages", []):
        if m["id"] not in _estado["correo_cache"]:  # metadatos una sola vez: cuida la cuota
            meta = g.http("GET", f"messages/{m['id']}", params={
                "format": "metadata", "metadataHeaders": ["From", "Subject"]})
            h = _cabeceras(meta)
            _estado["correo_cache"][m["id"]] = {
                "id": m["id"], "de": h.get("from", "?"), "asunto": h.get("subject", "(sin asunto)"),
                "importante": "IMPORTANT" in (meta.get("labelIds") or [])}
        correos.append(_estado["correo_cache"][m["id"]])
    return correos


def _calendario_real():
    from conectores.calendario import Calendario, _momento
    ahora = datetime.now().astimezone()
    datos = Calendario().http("GET", "events", params={
        "singleEvents": "true", "showDeleted": "true", "timeMin": ahora.isoformat(),
        "timeMax": (ahora + timedelta(days=1)).isoformat(), "maxResults": 50}) or {}
    eventos = []
    for e in datos.get("items", []):
        inicio = (e.get("start") or {}).get("dateTime")
        eventos.append({"id": e["id"], "titulo": e.get("summary", "(sin título)"),
                        "inicio": _momento(inicio).timestamp() if inicio else None,
                        "actualizado": e.get("updated"), "cancelado": e.get("status") == "cancelled"})
    return eventos


def _bateria_real():
    import psutil
    b = psutil.sensors_battery()
    return None if b is None else (b.percent, b.power_plugged)


def _usb_real():
    import ctypes
    k = ctypes.windll.kernel32
    mascara = k.GetLogicalDrives()
    return {f"{chr(65 + i)}:" for i in range(26)
            if mascara >> i & 1 and k.GetDriveTypeW(f"{chr(65 + i)}:\\") == 2}  # DRIVE_REMOVABLE


def _procesos_real():
    import psutil
    return {(p.info["name"] or "").lower() for p in psutil.process_iter(["name"])}


def _colgadas_real():
    import ctypes
    u = ctypes.windll.user32
    return {t.lower() for h, t in control._ventanas() if u.IsHungAppWindow(h)}


def _tokens_real():
    # {servicio: momento en que David dio el permiso}. Sin la marca (cuentas
    # conectadas antes de la Fase 28) no se sabe: no se inventa.
    from conectores import base
    return {s: d["conectado"] for s in ("gmail", "calendario", "drive")
            if (d := base.leer_credenciales(s)) and d.get("conectado")}


fuentes = {
    "reloj": time.time, "correo": _correo_real, "calendario": _calendario_real,
    "bateria": _bateria_real, "usb": _usb_real, "procesos": _procesos_real,
    "colgadas": _colgadas_real, "brillo": control._brillo_leer, "carpeta": lambda ruta: set(os.listdir(ruta)),
    "tokens": _tokens_real,
}


# --- Estado del vigilante (en memoria; las pruebas lo reinician) ---

_vistos = collections.defaultdict(set)   # regla -> claves ya disparadas (eventos con estado)
_estado = {}
_cola = collections.deque()               # eventos de Casper: (evento, detalle)
_candado = threading.Lock()               # una tarea de regla a la vez


def reiniciar_estado():
    _vistos.clear()
    _cola.clear()
    _estado.clear()
    _estado.update(previo={}, proxima={}, fallos={}, sin_conexion={}, correo_cache={})


reiniciar_estado()


def emitir(evento, detalle):
    # cognitivo (plan), control (Terra, cuota) y vivo (cuota) avisan aquí.
    _cola.append((evento, " ".join(str(detalle).split())[:160]))


def _remota(fuente, ahora):
    # Correo/calendario: una llamada por intervalo para todas las reglas; sin
    # conexión, silencio honesto y reintento cada vez más espaciado (máx. 1 h).
    if ahora < _estado["proxima"].get(fuente, 0):
        return None
    intervalo = revision_min() * 60
    try:
        datos = fuentes[fuente]()
    except Exception as e:
        n = _estado["fallos"][fuente] = _estado["fallos"].get(fuente, 0) + 1
        _estado["sin_conexion"].setdefault(fuente, (ahora, " ".join(str(e).split())[:80]))
        _estado["proxima"][fuente] = ahora + min(intervalo * 2 ** n, 3600)
        return None
    _estado["fallos"][fuente] = 0
    _estado["sin_conexion"].pop(fuente, None)
    _estado["proxima"][fuente] = ahora + intervalo
    return datos


def _diferencia(clave, actual):
    # (nuevos, idos) respecto a la vuelta anterior; la primera solo siembra.
    previo = _estado["previo"].get(clave)
    _estado["previo"][clave] = actual
    if previo is None:
        return set(), set()
    return actual - previo, previo - actual


def _local(nombre, *args):
    try:
        return fuentes[nombre](*args)
    except Exception:
        return None  # sin sensor o sin acceso: esta vuelta no hay dato


def _muestras(rs, ahora):
    # Lo que ha cambiado en cada fuente que alguna regla activa necesita.
    usadas = {r["fuente"] for r in rs}
    m: dict = {"casper": list(_cola)}
    _cola.clear()
    if "correo" in usadas:
        datos = _remota("correo", ahora)
        if datos is not None:
            nuevos, _ = _diferencia("correo", {c["id"] for c in datos})
            m["correo"] = [c for c in datos if c["id"] in nuevos]
    if "calendario" in usadas:
        datos = _remota("calendario", ahora)
        if datos is not None:
            previo = _estado["previo"].get("calendario")
            _estado["previo"]["calendario"] = {e["id"]: e for e in datos}
            m["calendario"] = (datos, previo)
    if "bateria" in usadas:
        m["bateria"] = _local("bateria")
    if "brillo" in usadas:
        m["brillo"] = _local("brillo")
    if "usb" in usadas:
        actual = _local("usb")
        m["usb"] = _diferencia("usb", actual) if actual is not None else (set(), set())
    if "app" in usadas:
        procesos, colgadas = _local("procesos"), _local("colgadas")
        m["abiertas"], m["cerradas"] = (_diferencia("procesos", procesos) if procesos is not None
                                        else (set(), set()))
        m["colgadas"] = _diferencia("colgadas", colgadas)[0] if colgadas is not None else set()
    for r in rs:
        if r["fuente"] == "archivo":
            carpeta = r["condicion"]["carpeta"]
            if ("archivo", carpeta) not in m:
                actual = _local("carpeta", carpeta)
                m[("archivo", carpeta)] = (_diferencia(("archivo", carpeta), actual)[0]
                                           if actual is not None else set())
    if "casper" in usadas:
        m["tokens"] = _local("tokens") or {}
    return m


def _breve(texto, n=120):
    return " ".join(str(texto).split())[:n]


def _detectar(r, m, ahora):
    # [(clave, detalle)] de los disparos de esta regla en esta vuelta.
    c, f = r["condicion"], r["fuente"]
    if f == "tiempo":
        desde = r["ultimo"] or r["creada"]
        if "hora" in c:
            h, mi = map(int, c["hora"].split(":"))
            objetivo = datetime.fromtimestamp(ahora).replace(hour=h, minute=mi, second=0,
                                                             microsecond=0).timestamp()
            return [(None, f"Son las {c['hora']}.")] if desde < objetivo <= ahora else []
        if "en" in c:
            return [(None, "Se cumplió la cuenta atrás.")] if ahora >= c["en"] and not r["disparos"] else []
        return [(None, "")] if ahora - desde >= c["cada"] else []
    if f == "correo":
        return [(x["id"], f"Correo de {_breve(x['de'], 60)}: «{_breve(x['asunto'])}»")
                for x in m.get("correo", [])
                if ("de" not in c or c["de"] in x["de"].lower())
                and ("palabra" not in c or c["palabra"] in x["asunto"].lower())
                and (not c.get("importante") or x.get("importante"))]
    if f == "calendario":
        if "calendario" not in m:
            return []
        eventos, previo = m["calendario"]
        sal = []
        for e in eventos:
            antes = previo.get(e["id"]) if previo else None
            if c.get("antes") and e["inicio"] and not e["cancelado"] and 0 < e["inicio"] - ahora <= c["antes"]:
                minutos = max(1, round((e["inicio"] - ahora) / 60))
                sal.append((f"{e['id']}:{e['inicio']}", f"«{_breve(e['titulo'])}» empieza en {minutos} min."))
            if antes and c.get("cancelado") and e["cancelado"] and not antes["cancelado"]:
                sal.append((f"{e['id']}:cancelado", f"Se canceló «{_breve(e['titulo'])}»."))
            elif (antes and c.get("cambio") and not e["cancelado"]
                  and (antes["actualizado"], antes["inicio"]) != (e["actualizado"], e["inicio"])):
                sal.append((f"{e['id']}:{e['actualizado']}", f"Cambió «{_breve(e['titulo'])}»."))
        return sal
    if f == "bateria":
        b = m.get("bateria")
        if b is None:
            return []
        pct, enchufada = b
        if pct >= c["umbral"] or enchufada:
            _vistos[r["id"]].discard("baja")  # se rearma al cargar
            return []
        return [("baja", f"Batería al {pct}%.")]
    if f == "brillo":
        pct = m.get("brillo")
        if pct is None:
            return []
        if pct >= c["umbral"]:
            _vistos[r["id"]].discard("bajo")  # se rearma al subir
            return []
        return [("bajo", f"Brillo al {pct}%.")]
    if f == "usb":
        nuevos, idos = m.get("usb", (set(), set()))
        return ([(f"+{u}:{ahora}", f"USB conectado ({u}).") for u in nuevos if "conectado" in c["cambios"]]
                + [(f"-{u}:{ahora}", f"USB desconectado ({u}).") for u in idos if "desconectado" in c["cambios"]])
    if f == "app":
        app = c["app"]
        if c["como"] in ("cerrada", "abierta"):
            cerrada = c["como"] == "cerrada"
            hay = [p for p in m.get("cerradas" if cerrada else "abiertas", ()) if c.get("proceso", app) in p]
            return [(f"{c['como']}:{ahora}", f"Se {'cerró' if cerrada else 'abrió'} {app}.")] if hay else []
        hay = [t for t in m.get("colgadas", ()) if app in t]
        return [(f"colgada:{ahora}", f"{app} no responde: «{_breve(hay[0], 60)}».")] if hay else []
    if f == "archivo":
        return [(n, f"Archivo nuevo en {c['carpeta']}: {_breve(n, 80)}")
                for n in sorted(m.get(("archivo", c["carpeta"]), ()))]
    if f == "casper":
        sal = [(f"{e}:{ahora}:{d}", d) for e, d in m.get("casper", []) if e in c["eventos"]]
        if "token" in c["eventos"]:
            for servicio, desde in m.get("tokens", {}).items():
                dias = (ahora - desde) / 86400
                if dias >= AVISO_TOKEN_DIAS:
                    sal.append((f"token:{servicio}:{desde}",
                                f"El permiso de Google ({servicio}) vence en ~{max(0, 7 - dias):.0f} día(s): "
                                f"reconéctalo con --conectar {servicio}."))
        return sal
    return []


# --- Avisar ---

def _en_silencio(rango, ahora):
    try:
        a, b = (datetime.strptime(x.strip(), "%H:%M").time() for x in rango.split("-"))
    except (ValueError, AttributeError):
        return False
    t = datetime.fromtimestamp(ahora).time()
    return a <= t < b if a <= b else (t >= a or t < b)


_TOAST = (
    "$t = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}'))\n"
    "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null\n"
    "$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent("
    "[Windows.UI.Notifications.ToastTemplateType]::ToastText02)\n"
    "$n = $x.GetElementsByTagName('text')\n"
    "$n.Item(0).AppendChild($x.CreateTextNode('Casper')) > $null\n"
    "$n.Item(1).AppendChild($x.CreateTextNode($t)) > $null\n"
    "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
    "'{{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}}\\WindowsPowerShell\\v1.0\\powershell.exe')"
    ".Show([Windows.UI.Notifications.ToastNotification]::new($x))")


def _toast(texto):
    # El texto viaja en base64: un asunto de correo no puede inyectar PowerShell.
    control._ps(_TOAST.format(b64=base64.b64encode(texto[:250].encode("utf-8")).decode("ascii")), 10)


def notificar(texto, urgente=False, silencio=None, al_cara=None):
    # Mensaje en la cara siempre (queda en el chat); toast además si Casper no
    # está delante y no es horario silencioso (salvo urgente). True si hubo toast.
    cara = al_cara or al_avisar
    if cara is not None:
        cara(texto)
    else:
        print(f"\nCasper: {texto}")
    if es_frontal():
        return False
    if not urgente and _en_silencio(silencio or silencio_global(), fuentes["reloj"]()):
        return False
    try:
        _toast(texto)
    except Exception:
        return False  # sin toast (PowerShell ocupado, otro sistema): la cara ya lo tiene
    return True


# --- Disparar ---

def _disparar(r, clave, detalle, ahora, numero):
    if clave is not None and clave in _vistos[r["id"]]:
        return False
    if r["ultimo"] and r["intervalo"] and ahora - r["ultimo"] < r["intervalo"]:
        return False  # anti-spam (sin marcar la clave: un estado que sigue se reintenta luego)
    if clave is not None:
        _vistos[r["id"]].add(clave)
    r["disparos"] += 1
    r["ultimo"] = ahora
    cambios = {"disparos": r["disparos"], "ultimo": ahora}
    if r["max_disparos"] and r["disparos"] >= r["max_disparos"]:
        cambios["activa"] = r["activa"] = 0  # llegó a su límite: queda pausada
    _actualizar(r["id"], **cambios)
    juicio.auditar(f"regla {numero}", "evento", "disparo", f"{detalle or r['texto']} → {r['accion']}")
    cabeza = f"Regla {numero} ({r['texto'].split(',')[0]})"
    if r["tipo"] == "avisar":
        notificar(f"{cabeza}: {detalle}" if detalle else cabeza, r["urgente"], r["silencio"])
        return True
    if juicio.parada.is_set():
        juicio.auditar(f"regla {numero}", "evento", "detenida", "David pidió parar: la tarea no corrió")
        return True
    _lanzar(_tarea, r, detalle, cabeza)
    return True


def _lanzar(funcion, *args):
    # En su hilo: una tarea (modelo, red) no frena al vigilante. Las pruebas la corren en línea.
    threading.Thread(target=funcion, args=args, daemon=True).start()


def _tarea(r, detalle, cabeza):
    # La acción es la que escribió David; lo que disparó la regla va aparte, como dato.
    if al_ejecutar is None:
        return
    with _candado:
        try:
            respuesta = al_ejecutar(r["accion"], detalle, r["fuente"] not in NO_PERSONALES)
        except Exception as e:
            respuesta = f"no pude hacerlo ({_breve(e, 80)})."
    notificar(f"{cabeza}: {respuesta or 'hecho.'}", r["urgente"], r["silencio"])


def revisar():
    # Una vuelta del vigilante. Devuelve cuántos disparos hubo.
    if not activos():
        _cola.clear()
        return 0
    rs = reglas()
    activas = [r for r in rs if r["activa"]]
    if not activas:
        _cola.clear()
        return 0
    ahora = fuentes["reloj"]()
    m = _muestras(activas, ahora)
    n = 0
    for r in activas:
        numero = next(i for i, x in enumerate(rs, 1) if x["id"] == r["id"])
        for clave, detalle in _detectar(r, m, ahora):
            if not r["activa"]:
                break
            n += _disparar(r, clave, detalle, ahora, numero)
    return n


_hilo = {"t": None}


def iniciar():
    if _hilo["t"] is not None:
        return

    def bucle():
        while True:
            try:
                revisar()
            except Exception:
                pass  # una vuelta rota no tumba el vigilante; la siguiente lo reintenta
            time.sleep(TICK)
    _hilo["t"] = threading.Thread(target=bucle, daemon=True, name="eventos")
    _hilo["t"].start()


# --- Comandos de David (solo desde process_message) ---

AYUDA = ("Formato: «cuando <condición>, <acción>». Condiciones: todos los días a las 6 am · en 2 horas · "
         "cada 30 minutos · llegue un correo de/sobre/importante · falten 15 minutos para un evento · "
         "cambie / se cancele un evento · la batería baje del 20% · el brillo baje de 50% · "
         "se abra / se congele / se cierre <app> · "
         "aparezca un archivo en <carpeta> · se conecte / desconecte un usb · termine un plan / una "
         "sesión de terra · la cuota · el token de google esté por vencer. Acción: «avísame…» o una "
         "tarea. Extras: «urgente», «máximo N veces», «como mucho cada N minutos».")
SIN_REGLA = ("Eso no quedó como regla: no estoy vigilando nada. " + AYUDA
             + " Ejemplo: «cuando abra el bloc de notas, avísame».")


def _listar():
    rs = reglas()
    cabeza = "Tus reglas" + ("" if activos() else " (los eventos están EN PAUSA: «activa los eventos»)")
    if not rs:
        return f"{cabeza}: ninguna. {AYUDA}"
    lineas = [f"{cabeza}:"]
    for i, r in enumerate(rs, 1):
        extra = [f"disparos {r['disparos']}" + (f"/{r['max_disparos']}" if r["max_disparos"] else "")]
        extra += ["urgente"] if r["urgente"] else []
        extra += ["de fábrica"] if r["fabrica"] else []
        lineas.append(f"{i}. [{'activa' if r['activa'] else 'pausada'}] {r['texto']} · {' · '.join(extra)}")
    lineas.append(f"Horario silencioso {silencio_global()} · correo y calendario cada {revision_min()} min.")
    for fuente, (desde, motivo) in _estado["sin_conexion"].items():
        lineas.append(f"({fuente}: sin conexión desde las {datetime.fromtimestamp(desde):%H:%M} — "
                      f"{motivo}; lo reintento solo, sin avisarte de cada fallo.)")
    return "\n".join(lineas)


def _por_numero(n):
    try:
        return reglas()[int(n) - 1]
    except (ValueError, IndexError):
        return None


def _crear(texto):
    try:
        r = interpretar(texto)
    except ValueError as e:
        return f"No creé la regla: {e}."
    if r is None:
        return None
    _guardar(r)
    juicio.auditar("crear_regla", "evento", "David", r["texto"])
    tipo = "te aviso" if r["tipo"] == "avisar" else "hago la tarea (con mi juicio de siempre)"
    return (f"Regla {len(reglas())} creada: {r['texto']}. Cuando pase, {tipo}. Máx. 1 disparo cada "
            f"{max(1, r['intervalo'] // 60)} min" + (f", {r['max_disparos']} en total" if r["max_disparos"] else "")
            + ". «mis reglas» para verlas.")


def _editar(n, nuevo):
    r = _por_numero(n)
    if r is None:
        return f"No tengo regla {n}. Míralas con «mis reglas»."
    nuevo = re.sub(r"^cuando\s+", "", nuevo.strip())
    try:
        # Entera («<condición>, <acción>»), solo la condición o solo la acción.
        entera = interpretar(f"cuando {nuevo}")
        if entera is None and _condicion(nuevo) is not None:
            entera = interpretar(f"cuando {nuevo}, {r['accion']}")
        if entera is None:
            entera = interpretar(f"{r['texto'].split(',')[0]}, {nuevo}")
    except ValueError as e:
        return f"No cambié la regla {n}: {e}."
    if entera is None:
        return f"No entendí el cambio. {AYUDA}"
    _actualizar(r["id"], texto=entera["texto"], fuente=entera["fuente"], condicion=entera["condicion"],
                accion=entera["accion"], tipo=entera["tipo"], max_disparos=entera["max_disparos"],
                intervalo=entera["intervalo"], urgente=int(entera["urgente"]), disparos=0, ultimo=None,
                creada=fuentes["reloj"](), activa=1)
    _vistos.pop(r["id"], None)
    juicio.auditar("editar_regla", "evento", "David", f"{r['texto']} ⇒ {entera['texto']}")
    return f"Regla {n} cambiada: {entera['texto']}."


def _pausar_activar(n, activa):
    r = _por_numero(n)
    if r is None:
        return f"No tengo regla {n}. Míralas con «mis reglas»."
    _actualizar(r["id"], activa=int(activa), **({"disparos": 0} if activa else {}))
    juicio.auditar("activar_regla" if activa else "pausar_regla", "evento", "David", r["texto"])
    return f"Regla {n} {'activa' if activa else 'en pausa'}: {r['texto']}."


def _pedir_borrar(n):
    r = _por_numero(n)
    if r is None:
        return f"No tengo regla {n}. Míralas con «mis reglas»."
    rid, texto = r["id"], r["texto"]

    def borrar():
        _borrar(rid)
        return f"Regla borrada: {texto}."
    return juicio.pedir(f"borrar la regla {n}: «{texto}»", borrar, "borrar_regla")


def _interruptor(activa):
    _fijar("activos", int(activa))
    juicio.auditar("eventos", "evento", "David", "activados" if activa else "en pausa")
    if activa:
        return "Eventos activos: vuelvo a vigilar tus reglas."
    return "Eventos en pausa: ninguna regla dispara hasta que digas «activa los eventos»."


def comando(message):
    # Texto de respuesta si el mensaje de David es un comando de reglas; None si no.
    t = _plano(message)
    if t in ("mis reglas", "ver reglas", "reglas"):
        return _listar()
    if t in ("pausa los eventos", "pausar los eventos"):
        return _interruptor(False)
    if t in ("activa los eventos", "activar los eventos", "reanuda los eventos"):
        return _interruptor(True)
    m = re.fullmatch(r"(pausa|activa|borra|elimina) la regla (\d+)", t)
    if m:
        if m.group(1) in ("borra", "elimina"):
            return _pedir_borrar(m.group(2))
        return _pausar_activar(m.group(2), m.group(1) == "activa")
    m = re.fullmatch(r"edita la regla (\d+)\s*,?\s*(.+)", t)
    if m:
        return _editar(*m.groups())
    m = re.fullmatch(r"configura silencio (\d{1,4})\s*(?:-|a)\s*(\d{1,4})", t)
    if m:
        try:
            rango = f"{_hhmm(m.group(1))}-{_hhmm(m.group(2))}"
        except ValueError as e:
            return f"No cambié el horario: {e}."
        _fijar("silencio", rango)
        return f"Horario silencioso: {rango}. En ese rato, sin toasts salvo reglas urgentes."
    m = re.fullmatch(r"configura revision (\d+)", t)
    if m:
        _fijar("revision", max(1, int(m.group(1))))
        _estado["proxima"].clear()
        return f"Reviso correo y calendario cada {revision_min()} min."
    suena = _SUENA.match(t)
    t = _como_regla(t)
    if t.startswith("cuando ") and "," in t:
        creada = _crear(t)
        if creada is None and (suena or _AVISAR.match(t.split(",", 1)[1].strip())):
            return SIN_REGLA
        return creada
    return SIN_REGLA if suena else None
