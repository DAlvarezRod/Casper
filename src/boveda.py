# Bóveda de Obsidian (Fase 25): la ruta va en el .env (CASPER_BOVEDA). Sin
# ella, todo esto duerme: recuperar() da [] y las herramientas lo dicen.
#
# El índice (casper.db, FTS5) es el conocimiento completo; al prompt solo
# entran los fragmentos relevantes, con presupuesto. Nunca la bóveda entera.
# Se reindexa lo que cambió (por fecha de modificación) en cada consulta.
#
# Escritura, siempre por juicio.py:
#   crear nota          AUTOMATICA (nunca pisa una que exista)
#   editar / borrar     CONFIRMAR: muestra el cambio, espera sí/no, guarda
#                       copia en respaldos_boveda/ (fuera de la bóveda y de git).
# Un cambio que quite enlaces [[...]] o etiquetas #... se rechaza.
# Contenido de la bóveda = dato personal: va solo a Gemini/Ollama, nunca a Nemotron.
import difflib
import os
import re
import sqlite3
from datetime import datetime

import memoria

RESPALDOS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "respaldos_boveda")
CARPETA_CASPER = "Casper"
MAX_CARACTERES_CONTEXTO = 1500  # fragmentos por turno, sumados
MAX_FRAGMENTO = 700             # tamaño de cada trozo indexado
MAX_LEER = 6000
DORMIDA = "ERROR: la bóveda de Obsidian no está configurada (CASPER_BOVEDA en el .env)."
_ENLACE = re.compile(r"\[\[([^\]|#]+)")
_ETIQUETA = re.compile(r"(?<![\w&/#])#([^\s#.,;:!?()\[\]{}'\"]+)")
_PROHIBIDOS = re.compile(r'[\\/:*?"<>|]|^\.')


def raiz():
    ruta = os.environ.get("CASPER_BOVEDA", "").strip()
    return os.path.realpath(ruta) if ruta and os.path.isdir(ruta) else None


def _conectar():
    conn = sqlite3.connect(memoria.DB_PATH)
    conn.execute("CREATE TABLE IF NOT EXISTS boveda_notas (ruta TEXT PRIMARY KEY, mtime REAL NOT NULL, "
                 "titulo TEXT NOT NULL, carpeta TEXT NOT NULL, etiquetas TEXT NOT NULL, "
                 "enlaces TEXT NOT NULL)")
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS boveda_fts USING fts5("
                 "texto, titulo, etiquetas, ruta UNINDEXED, carpeta UNINDEXED)")
    return conn


def etiquetas_de(texto):
    # Etiquetas en línea (#idea, #proyecto/casper) y las del frontmatter (tags:).
    tags = set()
    cuerpo = texto
    if texto.startswith("---"):
        fin = texto.find("\n---", 3)
        if fin != -1:
            front, cuerpo = texto[3:fin], texto[fin + 4:]
            m = re.search(r"^tags:\s*(.*(?:\n\s+-.*)*)", front, re.M)
            if m:
                tags |= {t.strip(" -[]'\"#") for t in re.split(r"[,\n]", m.group(1)) if t.strip(" -[]'\"#")}
    cuerpo = re.sub(r"```.*?```", "", cuerpo, flags=re.S)
    return tags | {t for t in _ETIQUETA.findall(cuerpo) if not t.isdigit()}


def enlaces_de(texto):
    return {e.strip() for e in _ENLACE.findall(texto) if e.strip()}


def _trozos(texto):
    trozos, actual = [], ""
    for parrafo in re.split(r"\n\s*\n", texto):
        if actual and len(actual) + len(parrafo) > MAX_FRAGMENTO:
            trozos.append(actual)
            actual = ""
        actual = (actual + "\n\n" + parrafo).strip()
        while len(actual) > MAX_FRAGMENTO:
            trozos.append(actual[:MAX_FRAGMENTO])
            actual = actual[MAX_FRAGMENTO:]
    return trozos + ([actual] if actual else [])


def indexar():
    # Reindexa lo nuevo o cambiado y saca lo borrado. Devuelve cuántas notas tocó.
    base = raiz()
    if not base:
        return 0
    vistas = {}
    for carpeta, dirs, archivos in os.walk(base):
        dirs[:] = [d for d in dirs if not d.startswith(".")]  # .obsidian, .trash
        for a in archivos:
            if a.lower().endswith(".md"):
                ruta = os.path.join(carpeta, a)
                vistas[os.path.relpath(ruta, base).replace("\\", "/")] = os.path.getmtime(ruta)
    conn = _conectar()
    try:
        guardadas = dict(conn.execute("SELECT ruta, mtime FROM boveda_notas"))
        tocadas = [r for r in guardadas if r not in vistas]
        tocadas += [r for r, m in vistas.items() if guardadas.get(r) != m]
        for rel in tocadas:
            conn.execute("DELETE FROM boveda_notas WHERE ruta = ?", (rel,))
            conn.execute("DELETE FROM boveda_fts WHERE ruta = ?", (rel,))
            if rel not in vistas:
                continue
            try:
                with open(os.path.join(base, rel), encoding="utf-8", errors="replace") as f:
                    texto = f.read()
            except OSError:
                continue
            titulo, carpeta = os.path.basename(rel)[:-3], os.path.dirname(rel)
            tags = " ".join(sorted(etiquetas_de(texto)))
            conn.execute("INSERT INTO boveda_notas VALUES (?, ?, ?, ?, ?, ?)",
                         (rel, vistas[rel], titulo, carpeta, tags, "|".join(sorted(enlaces_de(texto)))))
            for trozo in _trozos(texto) or [""]:
                conn.execute("INSERT INTO boveda_fts VALUES (?, ?, ?, ?, ?)",
                             (trozo, titulo, tags, rel, carpeta))
        conn.commit()
        return len(tocadas)
    finally:
        conn.close()


def _buscar(consulta, presupuesto):
    raices = memoria._raices(consulta)
    if not raices:
        return []
    indexar()
    conn = _conectar()
    try:
        filas = conn.execute(
            "SELECT ruta, titulo, carpeta, etiquetas, texto FROM boveda_fts WHERE boveda_fts MATCH ? "
            "ORDER BY bm25(boveda_fts, 1.0, 3.0, 2.0) LIMIT 30",
            (" OR ".join(f'"{r}"*' for r in sorted(raices)),)).fetchall()
    finally:
        conn.close()
    lineas, usados, por_nota = [], 0, {}
    for ruta, titulo, carpeta, tags, texto in filas:
        if por_nota.get(ruta, 0) >= 2:
            continue
        texto = " ".join(texto.split())
        linea = (f"[[{titulo}]] ({carpeta or 'raíz'})" + (f" #{' #'.join(tags.split())}" if tags else "")
                 + f": {texto}")
        if usados + len(linea) > presupuesto:
            continue
        lineas.append(linea)
        usados += len(linea)
        por_nota[ruta] = por_nota.get(ruta, 0) + 1
    return lineas


def recuperar(mensaje):
    # Fragmentos relevantes para el prompt de este turno. Nunca rompe el turno.
    if not raiz():
        return []
    try:
        return _buscar(mensaje, MAX_CARACTERES_CONTEXTO)
    except (OSError, sqlite3.Error):
        return []


# --- Herramientas (main las envuelve con juicio.proteger) ---

def _resolver(nota):
    # Ruta absoluta (dentro de la bóveda) de una nota existente, por ruta o título.
    base = raiz()
    nombre = (nota or "").strip().replace("\\", "/").removesuffix(".md")
    indexar()
    conn = _conectar()
    try:
        filas = conn.execute("SELECT ruta FROM boveda_notas WHERE lower(ruta) = lower(?) "
                             "OR lower(titulo) = lower(?) ORDER BY length(ruta)",
                             (nombre + ".md", os.path.basename(nombre))).fetchall()
    finally:
        conn.close()
    if not filas:
        raise ValueError(f"no hay una nota «{nota}» en la bóveda")
    return _dentro(base, filas[0][0]), filas[0][0]


def _dentro(base, rel):
    ruta = os.path.realpath(os.path.join(base, rel))
    if os.path.commonpath([base, ruta]) != base:
        raise ValueError("esa ruta sale de la bóveda")
    return ruta


def buscar(consulta):
    if not raiz():
        return DORMIDA
    return "\n".join(_buscar(consulta, 3000)) or "No encontré nada sobre eso en tu bóveda."


def leer(nota):
    if not raiz():
        return DORMIDA
    try:
        ruta, rel = _resolver(nota)
    except ValueError as e:
        return f"ERROR: {e}"
    with open(ruta, encoding="utf-8", errors="replace") as f:
        texto = f.read()
    titulo = os.path.basename(rel)[:-3]
    conn = _conectar()
    try:
        entrantes = [t for t, e in conn.execute("SELECT titulo, enlaces FROM boveda_notas")
                     if titulo in e.split("|")]
    finally:
        conn.close()
    extra = (f"\n\n(Enlaza a: {', '.join(f'[[{e}]]' for e in sorted(enlaces_de(texto)))}"
             f"; la enlazan: {', '.join(f'[[{t}]]' for t in entrantes) or 'ninguna'})")
    return f"Nota «{rel}»:\n{texto[:MAX_LEER]}" + extra


def crear_nota(titulo, contenido, carpeta=CARPETA_CASPER):
    base = raiz()
    if not base:
        return DORMIDA
    titulo = (titulo or "").strip().removesuffix(".md")
    partes = [p for p in (carpeta or "").replace("\\", "/").split("/") if p.strip()]
    if not titulo or _PROHIBIDOS.search(titulo) or any(p in ("..", ".") or _PROHIBIDOS.search(p)
                                                      for p in partes):
        return f"ERROR: «{carpeta}/{titulo}» no es un nombre de nota válido."
    rel = "/".join(partes + [titulo + ".md"])
    try:
        ruta = _dentro(base, rel)
    except ValueError as e:
        return f"ERROR: {e}"
    if os.path.exists(ruta):
        return f"ERROR: ya existe «{rel}»; no la piso. Para cambiarla, edítala (pide sí/no)."
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    with open(ruta, "x", encoding="utf-8", newline="") as f:
        f.write(contenido or "")
    indexar()
    return f"Creé la nota «{rel}» en tu bóveda."


def _perdidos(viejo, nuevo):
    return ([f"[[{e}]]" for e in sorted(enlaces_de(viejo) - enlaces_de(nuevo))]
            + [f"#{t}" for t in sorted(etiquetas_de(viejo) - etiquetas_de(nuevo))])


def _respaldar(ruta, rel):
    os.makedirs(RESPALDOS, exist_ok=True)
    copia = os.path.join(RESPALDOS, f"{datetime.now():%Y%m%d-%H%M%S}_{rel.replace('/', '__')}")
    with open(ruta, encoding="utf-8", errors="replace", newline="") as f:
        texto = f.read()
    with open(copia, "w", encoding="utf-8", newline="") as g:
        g.write(texto)
    return copia


def propuesta_editar(nota, contenido):
    # Texto que completa «¿Seguro que quieres ...?»: el cambio, para decidir viéndolo.
    if not raiz():
        return DORMIDA
    try:
        ruta, rel = _resolver(nota)
    except ValueError as e:
        return f"ERROR: {e}"
    with open(ruta, encoding="utf-8", errors="replace") as f:
        viejo = f.read()
    perdidos = _perdidos(viejo, contenido or "")
    if perdidos:
        return (f"ERROR: ese cambio quitaría {', '.join(perdidos)} de «{rel}». Conserva los enlaces "
                "y etiquetas que ya tiene la nota.")
    cambio = "\n".join(difflib.unified_diff(viejo.splitlines(), (contenido or "").splitlines(),
                                            "antes", "después", lineterm="", n=1))
    return f"editar la nota «{rel}» de tu bóveda (guardo una copia antes). Cambio:\n{cambio[:1500]}\n"


def editar_nota(nota, contenido):
    if not raiz():
        return DORMIDA
    try:
        ruta, rel = _resolver(nota)
    except ValueError as e:
        return f"ERROR: {e}"
    with open(ruta, encoding="utf-8", errors="replace", newline="") as f:
        perdidos = _perdidos(f.read(), contenido or "")
    if perdidos:
        return f"ERROR: no edito «{rel}»: quitaría {', '.join(perdidos)}."
    copia = _respaldar(ruta, rel)
    with open(ruta, "w", encoding="utf-8", newline="") as f:  # sin traducir finales de línea
        f.write(contenido or "")
    indexar()
    return f"Edité «{rel}». Copia de antes: {copia}"


def propuesta_borrar(nota):
    if not raiz():
        return DORMIDA
    try:
        return f"borrar la nota «{_resolver(nota)[1]}» de tu bóveda (guardo una copia antes)"
    except ValueError as e:
        return f"ERROR: {e}"


def borrar_nota(nota):
    if not raiz():
        return DORMIDA
    try:
        ruta, rel = _resolver(nota)
    except ValueError as e:
        return f"ERROR: {e}"
    copia = _respaldar(ruta, rel)
    os.remove(ruta)
    indexar()
    return f"Borré «{rel}». Copia: {copia}"
