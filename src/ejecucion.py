# Motor de ejecución de Casper (Fase 26): código, archivos, repos y documentos.
#
# Todas estas funciones son herramientas: main las envuelve con
# juicio.proteger, así que cada llamada pasa por juicio.decidir y queda en la
# auditoría. Aquí solo vive el «cómo»; el «si se puede» es de juicio.py:
#   ejecutar_python        AUTOMATICA en sandbox/; si sale de él, sí + código
#   archivo_buscar         AUTOMATICA: nombre suelto -> rutas en carpetas de David
#   archivo_leer           AUTOMATICA (salvo vitales y secretos: BLOQUEADA)
#   archivo_escribir       POLITICA (automática en proyectos registrados);
#                          editar fuera de C:\Proyectos, sí + código
#   archivo_borrar         CONFIRMAR con la ruta exacta y copia previa;
#                          fuera de proyectos conocidos, sí + código
#   repo_rama/repo_revisar POLITICA: rama casper/... y tests + diff. Nunca
#                          push ni merge (git_push y git_merge son BLOQUEADA).
#   documento_crear        POLITICA (nunca pisa); documento_sobrescribir CONFIRMAR
# Contenido de archivos = dato personal: solo Gemini (agente.PERSONALES).
import ast
import csv
import difflib
import functools
import io
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

import juicio

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SANDBOX = os.path.join(RAIZ, "sandbox")
RESPALDOS = os.path.join(RAIZ, "respaldos_ejecucion")
GUARDIA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sandbox_guardia.py")
PROYECTOS_BASE = r"C:\Proyectos"
TIEMPO = 30          # s por script, por defecto
MAX_TIEMPO = 300
TIEMPO_TESTS = 300
MAX_SALIDA = 4000
MAX_LEER = 8000
MAX_DIFF = 6000
MAX_RESPALDO = 200 * 1024 * 1024  # más grande que esto no se copia antes de borrar
RAMAS_PROTEGIDAS = ("main", "master")
DOCUMENTOS = (".md", ".txt", ".csv", ".xlsx", ".docx", ".pdf")
BINARIOS = (".xlsx", ".docx", ".pdf")
_SIN_VENTANA = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _seguro(funcion):
    # Herramienta que nunca revienta el turno: los fallos vuelven como "ERROR: ...".
    @functools.wraps(funcion)
    def envuelta(*args, **kwargs):
        try:
            return funcion(*args, **kwargs)
        except (ValueError, OSError, subprocess.SubprocessError, ImportError) as e:
            return f"ERROR: {e}"
    return envuelta


def _absoluta(ruta):
    ruta = str(ruta or "").strip().strip('"')
    if not os.path.isabs(ruta):
        raise ValueError(f"necesito la ruta completa (p. ej. C:\\Proyectos\\x\\archivo.py), no «{ruta}»")
    return os.path.realpath(ruta)


def _o_nada(ruta):
    try:
        return _absoluta(ruta)
    except ValueError:
        return None


def _recortar(texto, limite=MAX_SALIDA):
    texto = texto or ""
    return texto if len(texto) <= limite else f"(…recorté {len(texto) - limite} caracteres)\n" + texto[-limite:]


# --- Procesos: tiempo límite y «detente» ---

def _matar(p):
    if os.name == "nt":  # el árbol entero, no solo el hijo directo
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True,
                       creationflags=_SIN_VENTANA)
    p.kill()


_SECRETO_ENV = re.compile(r"KEY|SECRET|TOKEN|CODIGO|PASSWORD|CLIENT_ID", re.I)


def _entorno(minimo):
    # El .env de Casper vive en os.environ: un script nunca lo hereda.
    if minimo:
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "PATH", "PATHEXT",
                                          "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE")
               if k in os.environ}
        env.update(TEMP=SANDBOX, TMP=SANDBOX)
    else:
        env = {k: v for k, v in os.environ.items() if not _SECRETO_ENV.search(k)}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def correr(cmd, cwd, tiempo, env):
    # (código de salida o None, salida, motivo): motivo None, "tiempo" o "detenido".
    p = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                         creationflags=_SIN_VENTANA)
    limite = time.monotonic() + tiempo
    while True:
        try:
            salida, _ = p.communicate(timeout=0.2)
            return p.returncode, salida, None
        except subprocess.TimeoutExpired:
            # «detente» (juicio.parada) llega desde otro hilo: se mira cada 0,2 s.
            motivo = ("detenido" if juicio.parada.is_set()
                      else "tiempo" if time.monotonic() > limite else None)
            if motivo:
                _matar(p)
                salida, _ = p.communicate()
                return None, salida, motivo


# --- Sandbox de Python ---

_RED = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "ftplib", "smtplib",
        "websocket", "websockets", "paramiko"}
_SISTEMA = re.compile(r"expanduser|Path\.home|USERPROFILE|HOMEPATH|APPDATA|chdir")


def _parece_ruta(texto):
    return bool(re.match(r"^(?:[a-zA-Z]:[\\/]|[\\/]{2}|~)", texto)) or ".." in re.split(r"[\\/]", texto)


def _lee_archivo(nodo):
    f = nodo.func
    if isinstance(f, ast.Attribute) and f.attr in ("read_text", "read_bytes"):
        return True
    if not (isinstance(f, ast.Name) and f.id == "open"):
        return False
    modo = nodo.args[1] if len(nodo.args) > 1 else next(
        (k.value for k in nodo.keywords if k.arg == "mode"), None)
    if modo is None:
        return True
    return not (isinstance(modo, ast.Constant) and isinstance(modo.value, str)
                and any(c in modo.value for c in "wax"))


def salida_del_sandbox(codigo):
    # Motivo por el que el script saldría del sandbox (análisis estático), o None.
    # La guardia (sandbox_guardia.py) frena en tiempo de ejecución lo que esto no vea.
    try:
        arbol = ast.parse(codigo or "")
    except SyntaxError:
        return None  # que corra y Python diga el error
    red = lee = False
    for n in ast.walk(arbol):
        if isinstance(n, ast.Import):
            red |= any(a.name.split(".")[0] in _RED for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            red |= (n.module or "").split(".")[0] in _RED
        elif isinstance(n, ast.Call):
            lee |= _lee_archivo(n)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and _parece_ruta(n.value):
            if not juicio.dentro(os.path.join(SANDBOX, os.path.expanduser(n.value)), SANDBOX):
                return f"el script toca «{n.value}», fuera del sandbox"
    if _SISTEMA.search(codigo or ""):
        return "el script busca carpetas del sistema (inicio, AppData o chdir)"
    if red and lee:
        return "el script enviaría a la red datos leídos de archivos"
    return None


@_seguro
def ejecutar_python(codigo, tiempo=TIEMPO, fuera_del_sandbox=False):
    os.makedirs(SANDBOX, exist_ok=True)
    tiempo = min(max(float(tiempo or TIEMPO), 1), MAX_TIEMPO)
    script = os.path.join(SANDBOX, f"script_{datetime.now():%Y%m%d_%H%M%S_%f}.py")
    with open(script, "w", encoding="utf-8") as f:
        f.write(codigo or "")
    # Con motivo solo se llega aquí tras el sí + código de David (juicio.decidir).
    libre = bool(fuera_del_sandbox or salida_del_sandbox(codigo))
    cfg = {"sandbox": SANDBOX, "libre": libre,
           "lectura": sorted({sys.prefix, sys.base_prefix, os.path.dirname(sys.executable)}),
           "vetadas": juicio._vitales() + juicio.rutas_propias()}
    # -I ignora PYTHONIOENCODING: -X utf8 para que tildes y «» lleguen bien.
    rc, salida, motivo = correr([sys.executable, "-I", "-B", "-X", "utf8", GUARDIA, json.dumps(cfg), script],
                                SANDBOX, tiempo, _entorno(True))
    salida = _recortar(salida)
    if motivo == "detenido":
        return f"Me detuve: maté el script. Salida parcial:\n{salida}"
    if motivo == "tiempo":
        return f"ERROR: el script pasó de {tiempo:g} s y lo maté. Salida parcial:\n{salida}"
    if "CASPER_SANDBOX" in salida and not libre:
        return ("ERROR: el script intentó salir del sandbox y lo frené. Si de verdad hace falta, "
                "vuelve a correrlo con fuera_del_sandbox=true: pedirá el sí de David con su "
                f"código.\n{salida}")
    return f"Script {os.path.basename(script)} (código de salida {rc}):\n{salida or '(sin salida)'}"


def reforzada_python(codigo, tiempo=None, fuera_del_sandbox=False):
    return "correr fuera del sandbox" if fuera_del_sandbox else salida_del_sandbox(codigo)


def propuesta_python(codigo, tiempo=None, fuera_del_sandbox=False):
    return f"correr este script de Python con acceso fuera del sandbox:\n{(codigo or '')[:1500]}\n"


# --- Git ---

def _git(carpeta, *args):
    return subprocess.run(["git", "-C", carpeta, *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", creationflags=_SIN_VENTANA)


def _repo(ruta):
    # (raíz del repo, rama actual) o (None, None) si no es un repo git.
    carpeta = ruta
    while not os.path.isdir(carpeta) and os.path.dirname(carpeta) != carpeta:
        carpeta = os.path.dirname(carpeta)
    try:
        raiz = _git(carpeta, "rev-parse", "--show-toplevel")
    except OSError:  # sin git instalado
        return None, None
    if raiz.returncode:
        return None, None
    return os.path.realpath(raiz.stdout.strip()), _git(carpeta, "branch", "--show-current").stdout.strip()


def _sin_rama_protegida(ruta):
    repo, rama = _repo(ruta)
    if repo and rama in RAMAS_PROTEGIDAS:
        raise ValueError(f"«{repo}» está en {rama}: nunca trabajo directo ahí. Primero crea una "
                         "rama con repo_rama.")


@_seguro
def repo_rama(carpeta, nombre):
    repo, rama = _repo(_absoluta(carpeta))
    if not repo:
        return f"ERROR: «{carpeta}» no es un repositorio git."
    nueva = "casper/" + (re.sub(r"[^a-z0-9._-]+", "-", str(nombre).lower()).strip("-.") or "trabajo")
    hecho = _git(repo, "switch", "-c", nueva)
    if hecho.returncode:
        return f"ERROR: git no creó la rama: {hecho.stderr.strip()[:300]}"
    return (f"Rama «{nueva}» creada en «{repo}» (venía de {rama or 'ninguna'}). Trabajo aquí; "
            "main/master no se tocan. Revisar, hacer commit, merge y push es cosa de David.")


def _comando_tests(repo):
    python = os.path.join(repo, ".venv", "Scripts", "python.exe")
    python = python if os.path.isfile(python) else sys.executable
    if (os.path.isdir(os.path.join(repo, "tests"))
            or any(os.path.isfile(os.path.join(repo, f)) for f in ("pytest.ini", "conftest.py"))
            or any(re.match(r"test_.*\.py$", f) for f in os.listdir(repo))):
        return [python, "-m", "pytest", "-q"]
    try:
        with open(os.path.join(repo, "package.json"), encoding="utf-8") as f:
            if json.load(f).get("scripts", {}).get("test"):
                return [shutil.which("npm") or "npm", "test"]
    except (OSError, ValueError):
        pass
    return None


@_seguro
def repo_revisar(carpeta):
    repo, rama = _repo(_absoluta(carpeta))
    if not repo:
        return f"ERROR: «{carpeta}» no es un repositorio git."
    partes = [f"Repo «{repo}», rama {rama or '(sin rama)'}."]
    cmd = _comando_tests(repo)
    if cmd:
        rc, salida, motivo = correr(cmd, repo, TIEMPO_TESTS, _entorno(False))
        estado = {"detenido": "los paré porque me lo pediste",
                  "tiempo": f"los maté a los {TIEMPO_TESTS} s"}.get(motivo) or (
            "pasaron" if rc == 0 else f"fallaron (código {rc})")
        partes.append(f"Tests ({' '.join(os.path.basename(c) for c in cmd)}): {estado}.\n"
                      + _recortar(salida, 2000))
    else:
        partes.append("No encontré tests (pytest o npm test).")
    diff = _git(repo, "diff", "HEAD").stdout
    for nuevo in _git(repo, "ls-files", "--others", "--exclude-standard").stdout.splitlines()[:10]:
        try:
            with open(os.path.join(repo, nuevo), encoding="utf-8", errors="replace") as f:
                diff += f"\n+++ archivo nuevo: {nuevo}\n{f.read(800)}"
        except OSError:
            diff += f"\n+++ archivo nuevo: {nuevo}"
    partes.append("Diff:\n" + (diff[:MAX_DIFF] or "(sin cambios)"))
    partes.append("Para integrarlo: revísalo y haz commit y merge tú. Yo nunca hago push ni merge.")
    return "\n\n".join(partes)


# --- Archivos ---

def _en_proyectos(ruta):
    return juicio.dentro(ruta, PROYECTOS_BASE)


def _conocida(ruta):
    return juicio.dentro(ruta, SANDBOX) or bool(juicio.proyecto_de(ruta))


def _tamano(ruta):
    if os.path.isfile(ruta):
        return os.path.getsize(ruta)
    total = 0
    for carpeta, _, archivos in os.walk(ruta):
        for a in archivos:
            try:
                total += os.path.getsize(os.path.join(carpeta, a))
            except OSError:
                pass
            if total > MAX_RESPALDO:
                return total
    return total


def _respaldar(ruta):
    # Copia en respaldos_ejecucion/ (fuera de git), o None si es demasiado grande.
    if _tamano(ruta) > MAX_RESPALDO:
        return None
    os.makedirs(RESPALDOS, exist_ok=True)
    destino = os.path.join(RESPALDOS, f"{datetime.now():%Y%m%d-%H%M%S-%f}_{os.path.basename(ruta)}")
    if os.path.isdir(ruta):
        shutil.copytree(ruta, destino)
    else:
        shutil.copy2(ruta, destino)
    return destino


# --- Buscar por nombre: «borra borrame.txt de mi escritorio» ---

_CARPETAS_USUARIO = ("Desktop", "Escritorio", "Documents", "Documentos", "Downloads", "Descargas")
_SALTAR = {"node_modules", "__pycache__", "venv", "site-packages"}
MAX_PROFUNDIDAD = 6
MAX_ENCONTRADOS = 20


def carpetas_de_busqueda():
    # El escritorio real puede estar redirigido a OneDrive (OneDrive\Desktop).
    casa = os.path.expanduser("~")
    bases = [casa, os.path.join(casa, "OneDrive")] + [
        os.environ[v] for v in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial") if os.environ.get(v)]
    carpetas = [os.path.join(b, n) for b in bases for n in _CARPETAS_USUARIO]
    carpetas += [PROYECTOS_BASE] + juicio.proyectos()
    unicas = []
    for c in carpetas:
        if os.path.isdir(c) and not any(juicio.dentro(c, u) for u in unicas):
            unicas = [u for u in unicas if not juicio.dentro(u, c)] + [c]
    return unicas


def buscar_por_nombre(nombre):
    # Rutas completas: las de nombre exacto si hay; si no, las que lo contienen.
    buscado = os.path.basename(str(nombre or "").strip().strip('"')).lower()
    if not buscado:
        return []
    exactas, parciales = [], []
    for base in carpetas_de_busqueda():
        hondo = base.rstrip("\\/").count(os.sep)
        for carpeta, dirs, archivos in os.walk(base):
            dirs[:] = [d for d in dirs if d not in _SALTAR and not d.startswith(".")
                       and carpeta.count(os.sep) - hondo < MAX_PROFUNDIDAD]
            for n in archivos + dirs:
                if n.lower() == buscado:
                    exactas.append(os.path.join(carpeta, n))
                elif buscado in n.lower():
                    parciales.append(os.path.join(carpeta, n))
            if len(exactas) >= MAX_ENCONTRADOS:
                break
    return (exactas or parciales)[:MAX_ENCONTRADOS]


@_seguro
def archivo_buscar(nombre):
    encontradas = buscar_por_nombre(nombre)
    if not encontradas:
        return (f"No encontré «{nombre}» en Escritorio, Documentos, Descargas, {PROYECTOS_BASE} "
                "ni en los proyectos registrados.")
    return f"Encontré {len(encontradas)} para «{nombre}»:\n" + "\n".join(encontradas)


def con_busqueda(funcion):
    # Va POR FUERA de juicio.proteger: el juicio (vitales, código de Casper,
    # proyectos) ve siempre la ruta ya resuelta, nunca el nombre suelto.
    @functools.wraps(funcion)
    def envuelta(ruta=None, **resto):
        nombre = str(ruta or "").strip().strip('"')
        if not nombre or os.path.isabs(nombre) or re.search(r"[\\/~:]", nombre):
            return funcion(ruta=ruta, **resto)
        encontradas = buscar_por_nombre(nombre)
        if not encontradas:
            return (f"ERROR: no encontré «{nombre}» en las carpetas de David (Escritorio, Documentos, "
                    f"Descargas, {PROYECTOS_BASE}). Pídele la ruta completa; no la inventes.")
        if len(encontradas) > 1:
            return (f"ERROR: hay {len(encontradas)} coincidencias para «{nombre}». Pregúntale a "
                    "David cuál es:\n" + "\n".join(encontradas))
        return funcion(ruta=encontradas[0], **resto)
    return envuelta


@_seguro
def leer_archivo(ruta):
    r = _absoluta(ruta)
    if os.path.isdir(r):
        nombres = sorted(os.listdir(r))
        lista = [n + ("\\" if os.path.isdir(os.path.join(r, n)) else "") for n in nombres[:200]]
        return f"Carpeta «{r}» ({len(nombres)} elementos):\n" + "\n".join(lista)
    if not os.path.isfile(r):
        return f"ERROR: no existe «{r}»."
    with open(r, encoding="utf-8", errors="replace") as f:
        texto = f.read(MAX_LEER + 1)
    return f"Archivo «{r}»:\n{texto[:MAX_LEER]}" + ("\n(…sigue)" if len(texto) > MAX_LEER else "")


@_seguro
def escribir_archivo(ruta, contenido):
    r = _absoluta(ruta)
    if os.path.isfile(r) and r.lower().endswith(BINARIOS):
        return "ERROR: ese documento ya existe; para reemplazarlo usa documento_sobrescribir (pide sí/no)."
    _sin_rama_protegida(r)
    copia = _respaldar(r) if os.path.isfile(r) else None
    os.makedirs(os.path.dirname(r), exist_ok=True)
    with open(r, "w", encoding="utf-8", newline="") as f:
        f.write(contenido or "")
    return f"Escribí «{r}»" + (f" (copia de antes: {copia})." if copia else " (archivo nuevo).")


@_seguro
def propuesta_escribir(ruta, contenido):
    r = _absoluta(ruta)
    _sin_rama_protegida(r)
    if not os.path.isfile(r):
        return f"crear «{r}» ({len(contenido or '')} caracteres)"
    with open(r, encoding="utf-8", errors="replace") as f:
        viejo = f.read()
    cambio = "\n".join(difflib.unified_diff(viejo.splitlines(), (contenido or "").splitlines(),
                                            "antes", "después", lineterm="", n=1))
    return f"editar «{r}» (guardo una copia antes). Cambio:\n{cambio[:1500]}\n"


def reforzada_escribir(ruta, contenido=None):
    r = _o_nada(ruta)
    if r and os.path.exists(r) and not _en_proyectos(r):
        return f"editar «{r}», fuera de {PROYECTOS_BASE}"
    return None


@_seguro
def borrar(ruta):
    r = _absoluta(ruta)
    if not os.path.exists(r):
        return f"ERROR: no existe «{r}»."
    _sin_rama_protegida(r)
    copia = _respaldar(r)
    if os.path.isdir(r):
        shutil.rmtree(r)
    else:
        os.remove(r)
    return f"Borré «{r}». " + (f"Copia: {copia}" if copia else "No había copia (era demasiado grande).")


@_seguro
def propuesta_borrar(ruta):
    r = _absoluta(ruta)
    if not os.path.exists(r):
        return f"ERROR: no existe «{r}»."
    _sin_rama_protegida(r)
    que = "la carpeta" if os.path.isdir(r) else "el archivo"
    copia = ("guardo una copia antes en respaldos_ejecucion" if _tamano(r) <= MAX_RESPALDO
             else "pesa más de 200 MB: NO habrá copia")
    return f"borrar {que} «{r}» ({copia})"


def reforzada_borrar(ruta):
    r = _o_nada(ruta)
    if r and os.path.exists(r) and not _conocida(r):
        return f"borrar «{r}», fuera de tus proyectos conocidos"
    return None


# --- Documentos ---

def _filas(contenido):
    return [fila for fila in csv.reader(io.StringIO(contenido or "")) if fila]


def _celda(valor):
    for tipo in (int, float):
        try:
            return tipo(valor)
        except ValueError:
            pass
    return valor


def _generar(r, contenido):
    ext = os.path.splitext(r)[1].lower()
    if ext not in DOCUMENTOS:
        raise ValueError(f"no sé generar «{ext or 'sin extensión'}»; puedo: {', '.join(DOCUMENTOS)}")
    os.makedirs(os.path.dirname(r), exist_ok=True)
    lineas = (contenido or "").splitlines()
    if ext in (".md", ".txt"):
        with open(r, "w", encoding="utf-8", newline="") as f:
            f.write(contenido or "")
    elif ext == ".csv":
        with open(r, "w", encoding="utf-8-sig", newline="") as f:  # -sig: Excel lee bien las tildes
            csv.writer(f).writerows(_filas(contenido))
    elif ext == ".xlsx":
        from openpyxl import Workbook
        libro = Workbook()
        for fila in _filas(contenido):
            libro.active.append([_celda(c.strip()) for c in fila])
        libro.save(r)
    elif ext == ".docx":
        from docx import Document
        doc = Document()
        for linea in lineas:
            titulo = re.match(r"(#{1,3})\s+(.*)", linea)
            if titulo:
                doc.add_heading(titulo[2], len(titulo[1]))
            elif re.match(r"\s*[-*]\s+", linea):
                doc.add_paragraph(re.sub(r"^\s*[-*]\s+", "", linea), style="List Bullet")
            else:
                doc.add_paragraph(linea)
        doc.save(r)
    else:
        from fpdf import FPDF
        pdf = FPDF()
        pdf.add_page()
        for linea in lineas:
            titulo = re.match(r"(#{1,3})\s+(.*)", linea)
            pdf.set_font("Helvetica", "B" if titulo else "", 16 - 2 * len(titulo[1]) if titulo else 11)
            texto = titulo[2] if titulo else linea
            # shortcut: las fuentes base del PDF son latin-1 (tildes y ñ sí; emojis no).
            texto = texto.encode("latin-1", "replace").decode("latin-1")
            if texto.strip():
                pdf.multi_cell(0, 6, texto, new_x="LMARGIN", new_y="NEXT")
            else:
                pdf.ln(4)
        pdf.output(r)


@_seguro
def documento_crear(ruta, contenido):
    r = _absoluta(ruta)
    if os.path.exists(r):
        return (f"ERROR: ya existe «{r}»; no lo piso. Para reemplazarlo usa documento_sobrescribir "
                "(pide sí/no y guarda copia).")
    _sin_rama_protegida(r)
    _generar(r, contenido)
    return f"Creé «{r}»."


@_seguro
def documento_sobrescribir(ruta, contenido):
    r = _absoluta(ruta)
    if not os.path.isfile(r):
        return f"ERROR: no existe «{r}»; para uno nuevo usa documento_crear."
    _sin_rama_protegida(r)
    copia = _respaldar(r)
    _generar(r, contenido)
    return f"Sobrescribí «{r}». Copia de antes: {copia}"


@_seguro
def propuesta_sobrescribir(ruta, contenido):
    r = _absoluta(ruta)
    if not os.path.isfile(r):
        return f"ERROR: no existe «{r}»; para uno nuevo usa documento_crear."
    _sin_rama_protegida(r)
    return f"sobrescribir el documento «{r}» (guardo una copia antes)"
