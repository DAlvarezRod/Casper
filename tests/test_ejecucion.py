# Fase 26: motor de ejecución. Todo con carpetas temporales (conftest): nunca
# el sandbox real, los respaldos reales ni C:\Proyectos de David.
import os
import subprocess
import threading
import time

import pytest

import cerebro
import ejecucion
import juicio
import main
import memoria

EJ = main.EJECUTORES_LLM
CODIGO = "clave-secreta-9"


def _escribir(ruta, texto):
    os.makedirs(os.path.dirname(str(ruta)), exist_ok=True)
    with open(ruta, "w", encoding="utf-8") as f:
        f.write(texto)


def _leer(ruta):
    with open(ruta, encoding="utf-8") as f:
        return f.read()


def _decisiones(herramienta):
    return [f[4] for f in juicio.registros() if f[2] == herramienta]


def _mensaje(texto):
    return main.process_message(main.normalize_text(texto))


@pytest.fixture
def con_codigo(monkeypatch):
    monkeypatch.setenv("CASPER_CODIGO", CODIGO)


@pytest.fixture
def proyecto(tmp_path):
    carpeta = tmp_path / "Proyectos" / "demo"
    carpeta.mkdir(parents=True)
    juicio.registrar_proyecto(str(carpeta))
    return carpeta


# --- Sandbox ---

def test_sandbox_ejecuta_y_captura_la_salida():
    r = EJ["ejecutar_python"](codigo="open('a.txt', 'w').write('hola')\nprint(open('a.txt').read(), 6 * 7)")
    assert "hola 42" in r and "código de salida 0" in r
    assert os.path.isfile(os.path.join(ejecucion.SANDBOX, "a.txt"))
    assert "automática" in _decisiones("ejecutar_python")


def test_el_script_no_hereda_las_claves_del_env(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "clave-real-que-no-debe-salir")
    r = EJ["ejecutar_python"](codigo="import os\nprint(sorted(k for k in os.environ if 'KEY' in k))")
    assert "clave-real" not in r and "[]" in r


def test_timeout_mata_el_proceso():
    inicio = time.monotonic()
    r = ejecucion.ejecutar_python("while True:\n    pass", tiempo=1)
    assert r.startswith("ERROR") and "lo maté" in r
    assert time.monotonic() - inicio < 15


def test_detente_mata_el_script_en_curso():
    resultado = {}
    hilo = threading.Thread(target=lambda: resultado.update(
        r=ejecucion.ejecutar_python("import time\nwhile True:\n    time.sleep(0.1)", tiempo=60)))
    hilo.start()
    time.sleep(1)
    juicio.parar()
    hilo.join(15)
    assert not hilo.is_alive()
    assert resultado["r"].startswith("Me detuve")


def test_salir_del_sandbox_sin_codigo_se_bloquea(tmp_path):
    fuera = tmp_path / "fuera.txt"
    r = EJ["ejecutar_python"](codigo=f"open(r'{fuera}', 'w').write('x')")
    assert r.startswith("ERROR") and "CASPER_CODIGO" in r
    assert not fuera.exists()
    assert juicio.pendiente["funcion"] is None
    assert "bloqueada" in _decisiones("ejecutar_python")


def test_la_guardia_frena_en_ejecucion_lo_que_el_analisis_no_ve(tmp_path):
    # La ruta se arma en tiempo de ejecución: el análisis estático no la ve.
    fuera = tmp_path / "escondido.txt"
    partes = list(str(fuera))
    r = EJ["ejecutar_python"](codigo=f"open(''.join({partes!r}), 'w').write('x')")
    assert r.startswith("ERROR: el script intentó salir del sandbox")
    assert not fuera.exists()


def test_la_guardia_no_deja_lanzar_programas():
    r = EJ["ejecutar_python"](codigo="import subprocess\nsubprocess.run(['cmd', '/c', 'echo hola'])")
    assert "no lanza otros programas" in r


def test_analisis_estatico_del_sandbox():
    assert ejecucion.salida_del_sandbox("print(1)") is None
    assert ejecucion.salida_del_sandbox("open('datos.txt', 'w').write('x')") is None
    assert ejecucion.salida_del_sandbox("open('C:/x.txt').read()")
    assert ejecucion.salida_del_sandbox("open('../fuera.txt')")
    # Red sola o red que guarda lo descargado: bien. Red + leer archivos: fuga.
    assert ejecucion.salida_del_sandbox("import requests\nprint(requests.get('u').text)") is None
    assert ejecucion.salida_del_sandbox(
        "import requests\nopen('o.json', 'w').write(requests.get('u').text)") is None
    assert "red" in ejecucion.salida_del_sandbox(
        "import urllib.request\nurllib.request.urlopen('u', data=open('a').read())")


# --- Código de aprobación ---

def test_codigo_correcto_aprueba(tmp_path, con_codigo):
    fuera = tmp_path / "fuera.txt"
    r = EJ["ejecutar_python"](codigo=f"open(r'{fuera}', 'w').write('aprobado')")
    assert "código de aprobación" in r and juicio.pendiente["codigo"]
    assert not fuera.exists()
    assert "necesita tu código" in _mensaje("si")  # un «si» pelado no basta y no cancela
    assert juicio.pendiente["funcion"] is not None
    r = _mensaje(f"si {CODIGO}")
    assert "código de salida 0" in r
    assert _leer(fuera) == "aprobado"
    assert "sí" in _decisiones("ejecutar_python")


def test_codigo_incorrecto_cancela_y_queda_en_auditoria(tmp_path, con_codigo):
    fuera = tmp_path / "fuera.txt"
    EJ["ejecutar_python"](codigo=f"open(r'{fuera}', 'w').write('x')")
    r = _mensaje("si otra-clave-1")
    assert "Código incorrecto" in r
    assert juicio.pendiente["funcion"] is None
    assert not fuera.exists()
    assert "código incorrecto" in _decisiones("ejecutar_python")
    assert _mensaje(f"si {CODIGO}") == main.AVISO_CODIGO  # ya no se puede revivir
    assert not fuera.exists()


def test_el_codigo_nunca_llega_al_prompt_ni_al_historial(tmp_path, monkeypatch, con_codigo):
    enviados = []

    def _post(url, cuerpo, *args, **kwargs):
        enviados.append(str(cuerpo))
        raise cerebro.WebError("sin conexión (pruebas)")
    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    # Escrito sin nada pendiente: se atiende aquí, no va al modelo.
    r = _mensaje(f"mi codigo es {CODIGO}")
    assert r == main.AVISO_CODIGO
    # Con una acción esperándolo: aprueba sin pasar por el modelo.
    fuera = tmp_path / "f.txt"
    EJ["ejecutar_python"](codigo=f"open(r'{fuera}', 'w').write('x')")
    _mensaje(f"si {CODIGO}")
    assert fuera.exists()
    assert not any(CODIGO in e for e in enviados)
    # El historial (lo que el modelo lee después) lo guarda oculto.
    memoria.guardar_turno("usuario", f"si {CODIGO}")
    historial = " ".join(t for _, t in memoria.obtener_historial(8))
    assert CODIGO not in historial and juicio.OCULTO in historial
    assert CODIGO not in cerebro.prompt_privado({"nombre": "D"}, main._contexto("hola"))
    assert not any(CODIGO in str(f) for f in juicio.registros())


def test_codigo_corto_cuenta_como_no_configurado(tmp_path, monkeypatch):
    monkeypatch.setenv("CASPER_CODIGO", "123")
    r = EJ["ejecutar_python"](codigo=f"open(r'{tmp_path / 'x.txt'}', 'w')")
    assert r.startswith("ERROR") and "CASPER_CODIGO" in r


# --- Alcance: vitales, secretos y Casper mismo ---

@pytest.mark.parametrize("ruta", [r"C:\Windows\System32\drivers\etc\hosts", r"C:\Program Files\x",
                                  r"C:\Program Files (x86)\y"])
def test_carpetas_vitales_bloqueadas(ruta):
    for herramienta in ("archivo_leer", "archivo_escribir", "archivo_borrar"):
        assert juicio.clase(herramienta, {"ruta": ruta}) == juicio.BLOQUEADA
    r = EJ["archivo_leer"](ruta=ruta)
    assert r.startswith("ERROR") and "bloqueada" in r
    assert "bloqueada" in _decisiones("archivo_leer")


def test_perfiles_de_otros_usuarios_bloqueados(monkeypatch, tmp_path):
    usuarios = tmp_path / "Users"
    (usuarios / "david").mkdir(parents=True)
    (usuarios / "otra").mkdir()
    monkeypatch.setattr(os.path, "expanduser", lambda r: str(usuarios / "david") if r == "~" else r)
    assert juicio.ruta_vital(str(usuarios / "otra" / "Documents"))
    assert not juicio.ruta_vital(str(usuarios / "david" / "Documents"))


def test_secretos_y_casper_mismo_bloqueados():
    assert juicio.clase("archivo_leer", {"ruta": r"C:\Proyectos\x\.env"}) == juicio.BLOQUEADA
    propio = os.path.join(os.path.dirname(juicio.__file__), "juicio.py")
    assert juicio.clase("archivo_escribir", {"ruta": propio}) == juicio.BLOQUEADA
    assert juicio.clase("archivo_borrar", {"ruta": memoria.DB_PATH}) == juicio.BLOQUEADA
    assert juicio.clase("archivo_leer", {"ruta": propio}) == juicio.AUTOMATICA
    assert juicio.clase("git_push") == juicio.clase("git_merge") == juicio.BLOQUEADA


# --- Archivos y borrado ---

def test_borrar_pide_confirmacion_con_la_ruta_exacta(proyecto):
    archivo = proyecto / "viejo.txt"
    _escribir(archivo, "adiós")
    r = EJ["archivo_borrar"](ruta=str(archivo))
    assert str(archivo) in r and "¿Seguro" in r and "copia" in r
    assert archivo.exists()
    assert "Borré" in juicio.si()
    assert not archivo.exists()
    copias = os.listdir(ejecucion.RESPALDOS)
    assert len(copias) == 1 and _leer(os.path.join(ejecucion.RESPALDOS, copias[0])) == "adiós"


def test_borrar_fuera_de_proyectos_pide_codigo(tmp_path, con_codigo):
    suelto = tmp_path / "suelto.txt"
    _escribir(suelto, "x")
    r = EJ["archivo_borrar"](ruta=str(suelto))
    assert str(suelto) in r and "código de aprobación" in r
    _mensaje("si mal-codigo-1")
    assert suelto.exists()


def test_editar_fuera_de_proyectos_base_pide_codigo(tmp_path, con_codigo):
    existente = tmp_path / "Documentos" / "plan.txt"
    _escribir(existente, "viejo")
    r = EJ["archivo_escribir"](ruta=str(existente), contenido="nuevo")
    assert "código de aprobación" in r and _leer(existente) == "viejo"
    _mensaje(f"si {CODIGO}")
    assert _leer(existente) == "nuevo"


def test_en_un_proyecto_registrado_escribir_es_automatico(proyecto):
    archivo = proyecto / "app.py"
    r = EJ["archivo_escribir"](ruta=str(archivo), contenido="print(1)")
    assert r.startswith("Escribí") and juicio.pendiente["funcion"] is None
    assert "política" in _decisiones("archivo_escribir")


def test_sin_proyecto_escribir_pregunta(tmp_path):
    r = EJ["archivo_escribir"](ruta=str(tmp_path / "Proyectos" / "otro" / "a.py"), contenido="x")
    assert "¿Seguro" in r and "crear" in r


def test_comandos_de_proyecto_son_solo_de_david(tmp_path):
    carpeta = tmp_path / "Proyectos" / "tesis"
    carpeta.mkdir(parents=True)
    assert main._es_solo_despachador(main.normalize_text(f"registra proyecto {carpeta}"))
    r = _mensaje(f"registra proyecto {carpeta}")
    assert "Proyecto registrado" in r
    assert juicio.proyecto_de(str(carpeta / "cap1.docx")) == juicio.normalizar_ruta(carpeta)
    assert str(carpeta).lower() in _mensaje("mis proyectos").lower()
    assert "ya no es un proyecto" in _mensaje(f"quita proyecto {carpeta}")
    assert juicio.proyectos() == []


def test_normalize_text_conserva_las_rutas():
    assert main.normalize_text(r"Lee C:\Proyectos\Demo\app.py, por favor") == \
        r"lee c:\proyectos\demo\app.py, por favor"  # la coma no se pega a la ruta
    assert '"c:\\mis cosas\\a b.txt"' in main.normalize_text(r'abre "C:\Mis cosas\a b.txt"')


# --- Repos ---

def _git(carpeta, *args):
    return subprocess.run(["git", "-c", "user.name=Prueba", "-c", "user.email=p@p", "-C",
                           str(carpeta), *args], capture_output=True, text=True, check=True).stdout


@pytest.fixture
def repo(proyecto):
    _git(proyecto, "init", "-q", "-b", "main")
    _escribir(proyecto / "calc.py", "def suma(a, b):\n    return a - b\n")
    _escribir(proyecto / "tests" / "test_calc.py",
              "import sys, os\nsys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))\n"
              "from calc import suma\n\ndef test_suma():\n    assert suma(2, 3) == 5\n")
    _git(proyecto, "add", ".")
    _git(proyecto, "commit", "-q", "-m", "inicio")
    return proyecto


def test_repo_rama_nueva_diff_y_main_intacto(repo):
    main_antes = _git(repo, "rev-parse", "main")
    # En main no escribe nada.
    r = EJ["archivo_escribir"](ruta=str(repo / "calc.py"), contenido="x")
    assert r.startswith("ERROR") and "main" in r
    r = EJ["repo_rama"](carpeta=str(repo), nombre="Arreglar suma")
    assert "casper/arreglar-suma" in r
    assert _git(repo, "branch", "--show-current").strip() == "casper/arreglar-suma"
    EJ["archivo_escribir"](ruta=str(repo / "calc.py"), contenido="def suma(a, b):\n    return a + b\n")
    EJ["archivo_escribir"](ruta=str(repo / "LEEME.md"), contenido="# Demo\n")
    r = EJ["repo_revisar"](carpeta=str(repo))
    assert "pasaron" in r
    assert "-    return a - b" in r and "+    return a + b" in r
    assert "archivo nuevo: LEEME.md" in r
    assert "nunca hago push ni merge" in r
    assert _git(repo, "rev-parse", "main") == main_antes
    assert "a - b" in _git(repo, "show", "main:calc.py")


def test_repo_revisar_dice_si_fallan_los_tests(repo):
    EJ["repo_rama"](carpeta=str(repo), nombre="x")
    r = EJ["repo_revisar"](carpeta=str(repo))
    assert "fallaron" in r


# --- Documentos ---

CONTENIDO = "# Informe\nTexto con tildes: canción, año.\n- punto uno\n- punto dos\n"


@pytest.mark.parametrize("ext", [".md", ".txt", ".pdf", ".docx"])
def test_documentos_de_texto(proyecto, ext):
    ruta = proyecto / f"informe{ext}"
    r = EJ["documento_crear"](ruta=str(ruta), contenido=CONTENIDO)
    assert r.startswith("Creé") and ruta.exists()
    if ext == ".pdf":
        assert ruta.read_bytes().startswith(b"%PDF")
    elif ext == ".docx":
        from docx import Document
        textos = [p.text for p in Document(str(ruta)).paragraphs]
        assert "Informe" in textos and "punto uno" in textos
    else:
        assert "canción" in _leer(ruta)


@pytest.mark.parametrize("ext", [".csv", ".xlsx"])
def test_hojas_de_calculo(proyecto, ext):
    ruta = proyecto / f"datos{ext}"
    EJ["documento_crear"](ruta=str(ruta), contenido="producto,precio\ncafé,4500\npan,1200.5\n")
    if ext == ".csv":
        assert _leer(ruta).lstrip("\ufeff").splitlines() == ["producto,precio", "café,4500",
                                                             "pan,1200.5"]
    else:
        from openpyxl import load_workbook
        filas = list(load_workbook(str(ruta)).active.values)
        assert filas == [("producto", "precio"), ("café", 4500), ("pan", 1200.5)]


def test_sobrescribir_documento_pide_confirmacion_y_respalda(proyecto):
    ruta = proyecto / "acta.md"
    EJ["documento_crear"](ruta=str(ruta), contenido="v1")
    assert EJ["documento_crear"](ruta=str(ruta), contenido="v2").startswith("ERROR: ya existe")
    r = EJ["documento_sobrescribir"](ruta=str(ruta), contenido="v2")
    assert "¿Seguro" in r and str(ruta) in r and _leer(ruta) == "v1"
    assert "Sobrescribí" in juicio.si()
    assert _leer(ruta) == "v2"
    assert "v1" in [_leer(os.path.join(ejecucion.RESPALDOS, c)) for c in os.listdir(ejecucion.RESPALDOS)]


def test_archivo_escribir_no_pisa_documentos_binarios(proyecto):
    ruta = proyecto / "informe.pdf"
    EJ["documento_crear"](ruta=str(ruta), contenido="x")
    assert "documento_sobrescribir" in EJ["archivo_escribir"](ruta=str(ruta), contenido="texto")


# --- Privacidad: archivos solo a Gemini ---

def test_archivos_y_rutas_nunca_van_a_nemotron():
    import agente
    env = {"GEMINI_API_KEY": "x", "NVIDIA_API_KEY": "y"}
    assert agente.elegir_cerebro(r"analiza c:\proyectos\demo\app.py", env) == ("gemini", None)
    assert agente.elegir_cerebro("analiza el archivo de mi tesis", env) == ("gemini", None)
    assert {"archivo_leer", "repo_revisar", "ejecutar_python"} <= agente.PERSONALES


# --- Buscar archivos por nombre (fix: «borra borrame.txt de mi escritorio») ---

@pytest.fixture
def casa(tmp_path, monkeypatch):
    # Perfil simulado con el escritorio redirigido a OneDrive (como el de David).
    perfil = tmp_path / "perfil"
    for v in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("USERPROFILE", str(perfil))
    monkeypatch.setenv("HOME", str(perfil))
    monkeypatch.setenv("OneDrive", str(perfil / "OneDrive"))
    (perfil / "OneDrive" / "Desktop").mkdir(parents=True)
    (perfil / "Documents").mkdir()
    (perfil / "Downloads").mkdir()
    return perfil


def test_carpetas_de_busqueda_incluyen_onedrive_y_proyectos(casa, proyecto):
    carpetas = ejecucion.carpetas_de_busqueda()
    assert str(casa / "OneDrive" / "Desktop") in carpetas
    assert str(casa / "Documents") in carpetas and str(casa / "Downloads") in carpetas
    assert ejecucion.PROYECTOS_BASE in carpetas
    assert str(proyecto) not in carpetas  # ya cubierto por PROYECTOS_BASE: no se recorre dos veces


def test_archivo_buscar_exacto_y_parcial(casa, proyecto):
    _escribir(casa / "OneDrive" / "Desktop" / "borrame.txt", "x")
    _escribir(proyecto / "notas" / "informe_final.md", "x")
    r = EJ["archivo_buscar"](nombre="borrame.txt")
    assert str(casa / "OneDrive" / "Desktop" / "borrame.txt") in r
    assert str(proyecto / "notas" / "informe_final.md") in EJ["archivo_buscar"](nombre="informe")
    assert "No encontré" in EJ["archivo_buscar"](nombre="no_existe.txt")
    assert len(_decisiones("archivo_buscar")) == 3  # automática y auditada


def test_exacto_gana_a_parcial(casa):
    _escribir(casa / "Documents" / "plan.txt", "x")
    _escribir(casa / "Documents" / "plan.txt.bak", "x")
    assert ejecucion.buscar_por_nombre("plan.txt") == [str(casa / "Documents" / "plan.txt")]


def test_borrar_por_nombre_en_escritorio_onedrive(casa, con_codigo):
    archivo = casa / "OneDrive" / "Desktop" / "borrame.txt"
    _escribir(archivo, "adiós")
    r = EJ["archivo_borrar"](ruta="borrame.txt")
    # Una coincidencia: la confirmación muestra la ruta completa; fuera de proyectos, + código.
    assert str(archivo) in r and "código de aprobación" in r
    assert archivo.exists()
    _mensaje(f"si {CODIGO}")
    assert not archivo.exists()


def test_leer_por_nombre_unico(casa):
    _escribir(casa / "Downloads" / "receta.txt", "arroz")
    r = EJ["archivo_leer"](ruta="receta.txt")
    assert str(casa / "Downloads" / "receta.txt") in r and "arroz" in r


def test_varias_coincidencias_pregunta_cual(casa, proyecto):
    _escribir(casa / "OneDrive" / "Desktop" / "lista.txt", "a")
    _escribir(proyecto / "lista.txt", "b")
    r = EJ["archivo_borrar"](ruta="lista.txt")
    assert "Pregúntale a David cuál" in r and "¿Seguro" not in r
    assert str(proyecto / "lista.txt") in r and str(casa / "OneDrive" / "Desktop" / "lista.txt") in r
    assert (proyecto / "lista.txt").exists() and _decisiones("archivo_borrar") == []


def test_ninguna_coincidencia_no_inventa(casa, proyecto):
    r = EJ["archivo_escribir"](ruta="fantasma.txt", contenido="x")
    assert r.startswith("ERROR: no encontré «fantasma.txt»")
    assert not any(f.endswith("fantasma.txt") for _, _, fs in os.walk(casa.parent) for f in fs)


def test_el_nombre_resuelto_pasa_por_el_juicio(casa, monkeypatch, tmp_path):
    # El código de Casper bajo PROYECTOS_BASE: resuelto por nombre sigue BLOQUEADO.
    propio = tmp_path / "Proyectos" / "casper_src"
    _escribir(propio / "freno_unico.py", "x")
    monkeypatch.setattr(juicio, "rutas_propias", lambda: [str(propio)])
    r = EJ["archivo_borrar"](ruta="freno_unico.py")
    assert "bloqueada" in r and (propio / "freno_unico.py").exists()
