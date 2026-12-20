# Guardia del sandbox (Fase 26). ejecucion.py corre cada script así:
#   python -I -B -X utf8 sandbox_guardia.py <config json> <script>
# Antes de correr el script instala un audit hook (PEP 578) que niega:
#   - leer o escribir fuera de la carpeta sandbox (leer Python mismo sí vale),
#     salvo con «libre» (David aprobó con sí + código);
#   - carpetas vitales y secretos (.env, credenciales/), siempre, aun libre;
#   - lanzar otros programas (subprocess, os.system...), siempre.
# La red queda permitida. Los errores llevan la marca CASPER_SANDBOX para que
# ejecucion.py sepa que el script intentó salir.
# shortcut: un audit hook no es una frontera de seguridad (ctypes lo salta);
# es la segunda capa tras el análisis estático de ejecucion.py. Si hiciera
# falta aislamiento real: Windows Sandbox o un contenedor.
import json
import os
import sys

MARCA = "CASPER_SANDBOX"
cfg = json.loads(sys.argv[1])
script = sys.argv[2]


def _norm(ruta):
    return os.path.normcase(os.path.realpath(ruta))


SANDBOX = _norm(cfg["sandbox"])
LECTURA = [_norm(r) for r in cfg["lectura"]]
VETADAS = [_norm(r) for r in cfg["vetadas"]]
LIBRE = bool(cfg["libre"])
ESCRIBE = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
PROCESOS = ("subprocess.Popen", "os.system", "os.startfile", "os.spawn", "os.exec",
            "os.posix_spawn", "os.fork")
RUTA_ESCRIBE = ("os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate", "os.utime",
                "shutil.rmtree", "shutil.copyfile", "shutil.move")


def _dentro(ruta, base):
    try:
        return os.path.commonpath([ruta, base]) == base
    except ValueError:
        return False


def _revisar(ruta, escribe):
    if ruta is None or isinstance(ruta, int):
        return
    r = _norm(os.fsdecode(ruta))
    nombre = os.path.basename(r)
    if (nombre == ".env" or nombre.startswith(".env.") or "credenciales" in r.split(os.sep)
            or any(_dentro(r, v) for v in VETADAS)):
        raise PermissionError(f"{MARCA}: «{r}» está bloqueada en el código de Casper")
    if LIBRE or _dentro(r, SANDBOX) or (not escribe and any(_dentro(r, b) for b in LECTURA)):
        return
    raise PermissionError(f"{MARCA}: «{r}» queda fuera del sandbox")


def _guardia(evento, args):
    if evento == "open":
        ruta, modo, flags = args
        escribe = (any(c in modo for c in "wax+") if isinstance(modo, str)
                   else bool((flags or 0) & ESCRIBE))
        _revisar(ruta, escribe)
    elif evento in RUTA_ESCRIBE:
        _revisar(args[0], True)
    elif evento in ("os.rename", "os.link", "os.symlink"):
        _revisar(args[0], True)
        _revisar(args[1], True)
    elif evento in ("os.listdir", "os.scandir"):
        _revisar(args[0] if args and args[0] not in (None, "") else ".", False)
    elif evento.startswith(PROCESOS):
        raise PermissionError(f"{MARCA}: el sandbox no lanza otros programas")


import runpy  # noqa: E402  (antes del hook: es parte de Python, no del script)

sys.path[0] = SANDBOX  # el script no ve src/ de Casper
sys.argv = [script]
sys.addaudithook(_guardia)
runpy.run_path(script, run_name="__main__")
