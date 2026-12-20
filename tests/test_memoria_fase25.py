# Fase 25: perfil, metadatos, contradicciones, deduplicación, FTS5, skills y
# bóveda de Obsidian. Todo con archivos temporales (conftest): nunca el
# casper.db, el PERFIL.md, las skills ni la bóveda reales de David.
import copy
import json
import os
import sqlite3
from datetime import date, timedelta

import agente
import boveda
import cerebro
import juicio
import main
import memoria
import perfil
import skills

USUARIO = {"nombre": "David Prueba"}


def _escribir(ruta, texto):
    os.makedirs(os.path.dirname(str(ruta)), exist_ok=True)
    with open(ruta, "w", encoding="utf-8", newline="") as f:
        f.write(texto)


def _leer(ruta):
    with open(ruta, encoding="utf-8", newline="") as f:
        return f.read()


# --- PERFIL.md ---

def test_perfil_se_inyecta_en_el_prompt_privado():
    _escribir(perfil.RUTA, "# Perfil\n## Finanzas\n- sueldo: 3.500.000 COP\n")
    contexto = main._contexto("cuanto puedo ahorrar")
    assert "3.500.000" in contexto["perfil"]
    assert "3.500.000" in cerebro.prompt_privado(USUARIO, contexto)
    assert "3.500.000" not in cerebro._prompt_sistema(USUARIO)  # el público, nunca


def test_perfil_con_tope_y_aviso_una_sola_vez(monkeypatch):
    _escribir(perfil.RUTA, "## Notas\n" + "- dato largo de prueba\n" * 400)
    texto, aviso = perfil.leer()
    assert len(texto) <= perfil.MAX_CARACTERES + 40
    assert "tope" in aviso
    monkeypatch.setitem(perfil._avisado, "hecho", False)
    assert "tope" in perfil.aviso_unico()
    assert perfil.aviso_unico() is None


def test_sin_perfil_sigue_y_lo_dice_una_vez(monkeypatch):
    monkeypatch.setitem(perfil._avisado, "hecho", False)
    assert main._contexto("hola")["perfil"] == ""
    primera = main.process_message("dado")
    assert "No encontré PERFIL.md" in primera
    assert "PERFIL" not in main.process_message("dado")


def test_agrega_a_mi_perfil_anade_una_linea_sin_tocar_el_resto():
    original = ("# Perfil de David\r\n\r\n## Finanzas\r\n- sueldo: 3.500.000\r\n\r\n"
                "## Trabajo\r\n- practicante en X\r\n")
    _escribir(perfil.RUTA, original)
    r = main.process_message(main.normalize_text("agrega a mi perfil: gasto fijo en finanzas: 1.200.000"))
    assert "Finanzas" in r
    nuevo = _leer(perfil.RUTA)
    lineas = nuevo.split("\r\n")
    assert lineas.index("- gasto fijo en finanzas 1.200.000") == lineas.index("- sueldo: 3.500.000") + 1
    # El resto, intacto y en su orden (con sus CRLF).
    assert nuevo.replace("- gasto fijo en finanzas 1.200.000\r\n", "") == original
    # Lo que no calza con ninguna sección va a «Notas» (que se crea).
    assert "Notas" in main.process_message("agrega a mi perfil me gusta el cafe sin azucar")
    assert _leer(perfil.RUTA).endswith("## Notas\r\n- me gusta el cafe sin azucar\r\n")
    # Queda en la auditoría como AUTOMATICA.
    assert [(f[2], f[3]) for f in juicio.registros()].count(("perfil_agregar", juicio.AUTOMATICA)) == 2
    assert main.cmd_agregar_perfil in main.SOLO_DESPACHADOR


# --- Metadatos y migración ---

def test_migracion_conserva_la_memoria_vieja_y_le_pone_metadatos():
    conn = sqlite3.connect(memoria.DB_PATH)  # el esquema de antes de la Fase 25
    conn.execute("CREATE TABLE hechos (id INTEGER PRIMARY KEY AUTOINCREMENT, texto TEXT NOT NULL, "
                 "creado TEXT NOT NULL)")
    conn.execute("CREATE TABLE historial (id INTEGER PRIMARY KEY AUTOINCREMENT, rol TEXT NOT NULL, "
                 "texto TEXT NOT NULL, creado TEXT NOT NULL)")
    conn.execute("INSERT INTO hechos (texto, creado) VALUES ('naci en 2007', '2026-01-01 10:00:00')")
    conn.execute("INSERT INTO historial (rol, texto, creado) VALUES "
                 "('usuario', 'el compilador del parser falla', '2026-01-01 10:00:00')")
    conn.commit()
    conn.close()
    assert memoria.listar_hechos() == [(1, "naci en 2007")]
    datos = memoria.metadatos("hechos", 1)
    assert (datos["origen"], datos["confianza"], datos["creado"]) == ("David", 1.0, "2026-01-01 10:00:00")
    for _ in range(10):  # lo viejo queda indexado (relleno: fuera de los 8 recientes)
        memoria.guardar_turno("usuario", "relleno")
    assert any("compilador" in r for r in memoria.recuperar("el parser", date(2026, 1, 2)))


def test_preferencias_y_episodios_guardan_origen_fecha_y_confianza():
    pid = memoria.guardar_preferencia("Le gustan las respuestas breves", "conversación")
    datos = memoria.metadatos("preferencias", pid)
    assert datos["origen"] == "conversación" and datos["confianza"] == 0.6 and datos["creado"]
    memoria.guardar_episodio("2026-12-01", "Hablamos del parser.", ["parser"], "lo dejamos", 1)
    ep = memoria.metadatos("episodios", memoria.listar_episodios()[0][0])
    assert ep["origen"] == "resumen del día" and ep["confianza"] == 0.8 and ep["fecha"] == "2026-12-01"


# --- Contradicciones ---

def test_contradiccion_reemplaza_en_codigo_y_se_menciona():
    main.process_message(main.normalize_text("recuerda que mi color favorito es el azul"))
    r = main.process_message(main.normalize_text("Mi color favorito es el rojo"))
    assert "Actualicé: antes azul, ahora rojo" in r
    assert [t for _, t in memoria.listar_hechos()] == ["mi color favorito es el rojo"]
    sabe = main.process_message("que sabes de mi")
    assert "rojo" in sabe and "azul" not in sabe
    # El viejo no se borró: queda marcado como reemplazado por el nuevo.
    conn = sqlite3.connect(memoria.DB_PATH)
    filas = conn.execute("SELECT texto, reemplazado_por FROM hechos ORDER BY id").fetchall()
    conn.close()
    assert filas == [("mi color favorito es el azul", 2), ("mi color favorito es el rojo", None)]
    assert memoria.metadatos("hechos", 2)["origen"] == "conversación"
    assert ("memoria_actualizar", juicio.AUTOMATICA) in [(f[2], f[3]) for f in juicio.registros()]
    # «recuerda que...» también actualiza y lo dice.
    r = main.process_message(main.normalize_text("recuerda que mi color favorito es el verde"))
    assert r.startswith("Actualicé: antes rojo, ahora verde")


def test_sin_contradiccion_no_toca_nada():
    memoria.guardar_hecho("mi color favorito es el azul")
    assert memoria.contradice("mi color favorito es el azul") is None  # lo mismo
    assert memoria.contradice("que es mi color favorito es el rojo") is None  # pregunta
    assert memoria.contradice("mi perro es el mejor") is None  # otra clave, nada guardado
    r = memoria.registrar_hecho("mi color favorito es el azul")
    assert r["repetido"] and memoria.metadatos("hechos", r["id"])["actualizado"]


# --- Deduplicación (el caso sabelotodo) ---

def test_preferencia_repetida_se_guarda_una_vez_y_sube_su_confianza():
    r1 = main.process_message("creete un poco sabelotodo")
    assert "Lo anoto como preferencia" in r1
    r2 = main.process_message("creete un poco sabelotodo")
    assert "Lo anoto" not in r2
    assert memoria.guardar_preferencia("Le gusta que Casper sea un poco sabelotodo", "episodio") is None
    prefs = memoria.listar_preferencias()
    assert len(prefs) == 1
    assert memoria.metadatos("preferencias", prefs[0][0])["confianza"] > 0.6
    # Lo distinto sí se guarda.
    assert memoria.guardar_preferencia("Le gustan las explicaciones largas", "episodio")


# --- Recuperación FTS5 ---

def test_fts5_encuentra_un_episodio_viejo_relevante_y_respeta_el_presupuesto():
    hoy = date(2026, 12, 20)
    memoria.guardar_episodio((hoy - timedelta(days=90)).isoformat(),
                             "Diseñamos el parser de expresiones del compilador.", ["parser"], "x", 1)
    for d in range(1, 12):
        memoria.guardar_episodio((hoy - timedelta(days=d)).isoformat(),
                                 f"Hablamos de cocina y del almuerzo {d}.", ["cocina"], "x", 1)
    lineas = memoria.recuperar("como iba el parser", hoy)
    assert lineas and "parser" in lineas[0] and "episodio" in lineas[0]
    # Muchos turnos relevantes: entra lo que cabe en el presupuesto, nada más.
    for i in range(60):
        memoria.guardar_turno("usuario", f"el parser falla con el caso {i} " + "detalle " * 30)
    lineas = memoria.recuperar("como iba el parser", hoy, presupuesto=800)
    assert lineas and sum(map(len, lineas)) <= 800
    # Lo que ya va en el contexto (los 8 últimos turnos) no se repite.
    assert not any("caso 59" in l for l in memoria.recuperar("parser caso", hoy))


def test_recuperacion_entra_al_contexto_sin_repetir_los_episodios_elegidos():
    hoy = date.today()
    memoria.guardar_episodio((hoy - timedelta(days=2)).isoformat(), "Repasamos el parser.", ["parser"],
                             "x", 1)
    contexto = memoria.contexto_aprendido("el parser", hoy)
    assert any("parser" in e for e in contexto["episodios"])
    assert not any("episodio" in r for r in contexto["recuerdos"])
    assert memoria.contexto_aprendido("hola", hoy)["recuerdos"] == []


# --- Skills ---

def _skills():
    _escribir(os.path.join(skills.CARPETA, "cotizar-cliente.md"), "PASO SECRETO DE COTIZAR")
    _escribir(os.path.join(skills.CARPETA, "reporte-semanal.md"), "PASO DEL REPORTE")


def test_skill_solo_se_carga_cuando_se_pide():
    _skills()
    assert skills.para("hola casper") is None
    assert "PASO SECRETO" in skills.para("usa la skill cotizar cliente para acme")
    assert "PASO SECRETO" in skills.para("necesito cotizar-cliente acme")
    assert "PASO DEL REPORTE" in skills.para("hazme el reporte semanal")
    assert "no existe" in skills.para("usa la skill volar")
    assert main._contexto("que hora es")["skill"] is None


def test_skill_va_al_prompt_solo_de_ese_turno(monkeypatch):
    _skills()
    cuerpos = []
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(cerebro, "post_json", lambda url, cuerpo, **kw: cuerpos.append(
        copy.deepcopy(cuerpo)) or {"candidates": [{"content": {"parts": [{"text": "listo"}]}}]})
    for m in ("usa la skill cotizar cliente", "hola"):
        agente.pensar(m, {}, USUARIO, main._contexto(m))
    assert "PASO SECRETO" in json.dumps(cuerpos[0], ensure_ascii=False)
    assert "PASO SECRETO" not in json.dumps(cuerpos[1], ensure_ascii=False)


def test_las_skills_de_ejemplo_existen_en_el_repo():
    carpeta = os.path.join(os.path.dirname(__file__), "..", "skills")
    assert {"cotizar-cliente.md", "reporte-semanal.md"} <= set(os.listdir(carpeta))


# --- Bóveda de Obsidian ---

def test_boveda_dormida_sin_configurar_no_rompe_nada():
    assert boveda.raiz() is None
    assert boveda.recuperar("mis recetas") == []
    assert main._contexto("mis recetas")["boveda"] == []
    assert main.EJECUTORES_LLM["boveda_buscar"](consulta="x") == boveda.DORMIDA
    assert main.EJECUTORES_LLM["boveda_crear_nota"](titulo="a", contenido="b") == boveda.DORMIDA


def _boveda(monkeypatch, tmp_path):
    raiz = tmp_path / "boveda"
    _escribir(raiz / "Cocina" / "Arepas.md",
              "---\ntags: [receta, casa]\n---\n# Arepas\nMasa de maiz, sal y agua. Ver [[Desayunos]].\n#favorita\n")
    _escribir(raiz / "Desayunos.md", "Lista de desayunos de la semana.\n")
    _escribir(raiz / ".obsidian" / "config.md", "no se indexa arepas")
    monkeypatch.setenv("CASPER_BOVEDA", str(raiz))
    return raiz


def test_boveda_indexa_y_recupera_solo_lo_relevante(monkeypatch, tmp_path):
    raiz = _boveda(monkeypatch, tmp_path)
    lineas = boveda.recuperar("como hago arepas")
    assert len(lineas) == 1 and "[[Arepas]]" in lineas[0] and "(Cocina)" in lineas[0]
    assert "#receta" in lineas[0] and "#favorita" in lineas[0]
    assert sum(map(len, lineas)) <= boveda.MAX_CARACTERES_CONTEXTO
    assert boveda.recuperar("motores de cohetes") == []
    # Reindexa lo que cambia (y lo borrado sale del índice).
    _escribir(raiz / "Desayunos.md", "Changua los domingos.\n")
    os.utime(raiz / "Desayunos.md", (1, 1))
    assert "Changua" in boveda.recuperar("changua")[0]
    os.remove(raiz / "Desayunos.md")
    assert boveda.recuperar("changua") == []
    assert "la enlazan" in boveda.leer("Arepas")


def test_boveda_crea_notas_sola_y_nunca_pisa_ni_sale_de_la_boveda(monkeypatch, tmp_path):
    raiz = _boveda(monkeypatch, tmp_path)
    crear = main.EJECUTORES_LLM["boveda_crear_nota"]
    assert "Creé" in crear(titulo="Plan", contenido="Ver [[Arepas]] #plan")
    assert _leer(raiz / "Casper" / "Plan.md") == "Ver [[Arepas]] #plan"
    assert "Creé" in crear(titulo="Idea", contenido="x", carpeta="Proyectos/Nuevos")
    assert (raiz / "Proyectos" / "Nuevos" / "Idea.md").exists()
    assert crear(titulo="Plan", contenido="otra").startswith("ERROR: ya existe")
    assert crear(titulo="x", contenido="y", carpeta="../fuera").startswith("ERROR")
    assert crear(titulo="../x", contenido="y").startswith("ERROR")
    assert not (tmp_path / "fuera").exists()
    assert juicio.pendiente["funcion"] is None  # nada esperó un sí


def test_boveda_editar_y_borrar_piden_si_y_guardan_respaldo(monkeypatch, tmp_path):
    raiz = _boveda(monkeypatch, tmp_path)
    nota = raiz / "Cocina" / "Arepas.md"
    original = _leer(nota)
    nuevo = original.replace("sal y agua", "sal, agua y queso")
    r = main.EJECUTORES_LLM["boveda_editar_nota"](nota="Arepas", contenido=nuevo)
    assert r.startswith("¿Seguro que quieres editar la nota «Cocina/Arepas.md»")
    assert "+Masa de maiz, sal, agua y queso" in r
    assert _leer(nota) == original  # sin sí, nada cambia
    assert "Edité" in juicio.si()
    assert _leer(nota) == nuevo
    respaldos = os.listdir(boveda.RESPALDOS)
    assert len(respaldos) == 1 and _leer(os.path.join(boveda.RESPALDOS, respaldos[0])) == original
    # Quitar enlaces o etiquetas se rechaza antes de proponer.
    r = main.EJECUTORES_LLM["boveda_editar_nota"](nota="Arepas", contenido="solo masa")
    assert r.startswith("ERROR") and "[[Desayunos]]" in r and "#favorita" in r
    assert juicio.pendiente["funcion"] is None
    # Borrar: sí/no; con «no», la nota sigue.
    assert "borrar la nota" in main.EJECUTORES_LLM["boveda_borrar_nota"](nota="Desayunos")
    juicio.no()
    assert (raiz / "Desayunos.md").exists()
    juicio.nuevo_turno()  # la misma propuesta en otro turno no es «repetida»
    main.EJECUTORES_LLM["boveda_borrar_nota"](nota="Desayunos")
    assert "Borré" in juicio.si() and not (raiz / "Desayunos.md").exists()
    assert len(os.listdir(boveda.RESPALDOS)) == 2
    decisiones = [(f[2], f[4]) for f in juicio.registros()]
    assert ("boveda_editar_nota", "sí") in decisiones and ("boveda_borrar_nota", "no") in decisiones


# --- Nemotron nunca recibe perfil, memoria, skills ni bóveda ---

def _red(monkeypatch, gemini, nemotron):
    llamadas, guiones = [], {"gemini": list(gemini), "nemotron": list(nemotron)}

    def _post(url, cuerpo, headers=None, timeout=None):
        quien = "nemotron" if "nvidia.com" in url else "gemini"
        llamadas.append((quien, json.dumps(cuerpo, ensure_ascii=False)))
        guion = guiones[quien]
        return guion.pop(0) if len(guion) > 1 else guion[0]

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-prueba")
    monkeypatch.setenv("CASPER_LLM", "nemotron")  # el peor caso: Nemotron elegido
    return llamadas


def _gem(t):
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": t}]}}]}


def _nemo(t=None, llamada=None):
    msg = {"role": "assistant", "content": t}
    if llamada:
        msg["tool_calls"] = [{"id": "1", "type": "function", "function": {
            "name": llamada[0], "arguments": json.dumps(llamada[1])}}]
    return {"choices": [{"message": msg}]}


def test_nemotron_nunca_recibe_perfil_ni_memoria(monkeypatch):
    _escribir(perfil.RUTA, "## Finanzas\n- PERFIL-SECRETO sueldo\n")
    memoria.guardar_hecho("HECHO-SECRETO de David")
    memoria.guardar_preferencia("PREFERENCIA-SECRETA de tono", "conversación")
    llamadas = _red(monkeypatch, [_gem("hola")], [_nemo("respuesta")])
    m = "explica a fondo los agujeros negros"
    assert agente.pensar(m, {}, USUARIO, main._contexto(m)) == "respuesta"
    nemo = [c for q, c in llamadas if q == "nemotron"]
    assert nemo and not any(s in c for c in nemo
                            for s in ("PERFIL-SECRETO", "HECHO-SECRETO", "PREFERENCIA-SECRETA"))


def test_turno_con_skill_recuerdos_o_boveda_va_solo_a_gemini(monkeypatch, tmp_path):
    _skills()
    _boveda(monkeypatch, tmp_path)
    memoria.guardar_turno("usuario", "RECUERDO-SECRETO sobre agujeros negros")
    for _ in range(10):  # el turno viejo queda fuera del historial: solo lo trae la búsqueda
        memoria.guardar_turno("usuario", "relleno")
    llamadas = _red(monkeypatch, [_gem("hecho")], [_nemo("no debería")])
    for m in ("usa la skill cotizar cliente y explica a fondo", "explica a fondo las arepas",
              "explica a fondo los agujeros"):
        llamadas.clear()
        contexto = main._contexto(m)
        assert agente.usa_memoria(contexto), m
        assert agente.pensar(m, {}, USUARIO, contexto) == "hecho"
        assert [q for q, _ in llamadas] == ["gemini"], m


def test_nemotron_no_ve_lo_que_devuelve_la_boveda(monkeypatch, tmp_path):
    _boveda(monkeypatch, tmp_path)
    llamadas = _red(monkeypatch, [_gem("listo")],
                    [_nemo(llamada=("boveda_buscar", {"consulta": "arepas"}))])
    m = "explica a fondo los volcanes"
    assert not agente.usa_memoria(main._contexto(m))
    texto = agente.pensar(m, main.EJECUTORES_LLM, USUARIO, main._contexto(m))
    assert texto == "listo"
    assert [q for q, _ in llamadas] == ["nemotron", "gemini"]
    assert "Masa de maiz" not in llamadas[0][1] and "Masa de maiz" in llamadas[1][1]
