# Las cuatro formas de Casper: qué forma toca según el turno (puro) y que
# el render con las imágenes reales de assets/ funcione sin abrir ventanas.
import pytest

import avatar
import main

FLASH, NEMO = "gemini-3.5-flash-lite", "nvidia/nemotron-3-ultra-550b-a55b"


@pytest.mark.parametrize("herramientas, modelos, segundos, forma", [
    ([], [FLASH], 1.0, "core"),                                    # conversación
    (["hora"], [FLASH, FLASH], 2.0, "core"),                       # tarea del día
    (["nota", "tarea", "temporizador"], [FLASH] * 3, 4.0, "industrial"),  # proceso
    (["investigar"], [FLASH, FLASH], 3.0, "encubierto"),           # investiga
    (["correo_leer"], [FLASH], 2.0, "encubierto"),                 # lee correo
    (["ver_notas", "drive_leer", "nota"], [FLASH] * 3, 5.0, "encubierto"),  # leer gana a muchas
    (["hora", "fecha"], [FLASH, FLASH, NEMO], 6.0, "sintetico"),   # escaló a Nemotron
    ([], [FLASH], 20.0, "sintetico"),                              # largo y profundo
    (["nota", "tarea", "hora"], [FLASH] * 3, 20.0, "industrial"),  # largo pero con manos
    # Fix formas: una sola herramienta de código o de búsqueda ya cambia la forma.
    (["ejecutar_python"], [FLASH], 2.0, "industrial"),
    (["repo_rama"], [FLASH], 2.0, "industrial"),
    (["repo_revisar"], [FLASH], 2.0, "industrial"),
    (["documento_crear"], [FLASH], 2.0, "industrial"),
    (["documento_sobrescribir"], [FLASH], 2.0, "industrial"),
    (["boveda_buscar"], [FLASH], 2.0, "encubierto"),
    (["ejecutar_python"], [FLASH, NEMO], 3.0, "sintetico"),        # escalar sigue mandando
    (["ejecutar_python"], [FLASH], 20.0, "sintetico"),             # largo y profundo, igual
])
def test_forma_segun_el_turno(herramientas, modelos, segundos, forma):
    assert avatar.forma_para(herramientas, modelos, segundos) == forma


def test_nemotron_elegido_no_es_escalada():
    # Con Nemotron de cerebro todos los pasos son Nemotron: no es "escalar".
    assert avatar.forma_para(["hora"], [NEMO, NEMO], 2.0) == "core"


def test_brillo_de_ojos_por_estado():
    for estado in avatar.OJOS:
        valores = [avatar.brillo_ojos(estado, t / 20) for t in range(200)]
        assert all(0 <= v <= 1 for v in valores)
    medio = lambda e: sum(avatar.brillo_ojos(e, t / 20) for t in range(200)) / 200
    assert medio("reposo") < medio("pensando") and medio("reposo") < medio("escuchando")


def test_transicion_encoge_y_vuelve():
    assert avatar.escala_transicion(0) == avatar.escala_transicion(1) == 1
    assert avatar.escala_transicion(0.5) == pytest.approx(1 - avatar.ENCOGE)


def test_mirada_fija_es_rara():
    # Petición absurda marcada por el modelo: sí, pero no dos veces seguidas.
    assert avatar.mirada_toca(True, False, ahora=100, ultima=None, azar=0.9)
    assert not avatar.mirada_toca(True, False, ahora=150, ultima=100, azar=0.0)
    # Tras un error, solo a veces; y nunca en un turno normal.
    assert avatar.mirada_toca(False, True, ahora=1000, ultima=None, azar=0.1)
    assert not avatar.mirada_toca(False, True, ahora=1000, ultima=None, azar=0.9)
    assert not avatar.mirada_toca(False, False, ahora=1000, ultima=None, azar=0.0)


def test_inclinacion_tras_dos_segundos():
    assert avatar.inclinacion(0) == avatar.inclinacion(1.9) == 0
    assert 0 < avatar.inclinacion(avatar.MIRADA_FIJA + 0.2) < avatar.INCLINACION
    assert avatar.inclinacion(avatar.MIRADA_FIJA + 1) == pytest.approx(avatar.INCLINACION)


def test_es_error():
    assert avatar.es_error("ERROR: no pude controlar el volumen")
    assert avatar.es_error("No pude acceder al micrófono: ...")
    assert not avatar.es_error("Son las 10:00.")


def test_render_de_las_cuatro_formas():
    a = avatar.Avatar(alto=100)
    for forma in avatar.FORMAS:
        img = a.cuadro(forma, forma, 1, "reposo", 0)
        assert img.size == a.tam and img.mode == "RGB"
        assert a.ojos[forma].getbbox() is not None  # encontró los ojos
    medio = a.cuadro("core", "industrial", 0.5, "pensando", 0.1, angulo=9)
    assert medio.size == a.tam


def test_marca_de_mirada_no_se_muestra(monkeypatch):
    monkeypatch.setattr(main, "_procesar", lambda m: "⟨mirada⟩ David... eres consciente de que tuve "
                                                     "que presenciar eso, ¿verdad?")
    r = main.process_message("voy a lamer la bateria")
    assert r.startswith("David...") and "⟨" not in r and main.ultimo_gesto["mirada"]
    monkeypatch.setattr(main, "_procesar", lambda m: "Son las 10:00.")
    assert main.process_message("hora") == "Son las 10:00." and not main.ultimo_gesto["mirada"]


# --- Forma manual (OBSIDIAN) ---

@pytest.mark.parametrize("mensaje, forma", [
    ("entra en modo sintetico", "sintetico"), ("modo industrial", "industrial"),
    ("casper, ponte en modo encubierto", "encubierto"), ("vuelve al modo core", "core"),
    ("cambia a forma industrial", "industrial"),
    ("modo automatico", "auto"), ("vuelve a modo automatico", "auto"),
    # En vivo «Vuelve a Core» no cambió la cara: sin «modo» y con verbo de vuelta.
    ("vuelve a core", "core"), ("regresa a core", "core"), ("regresa al modo encubierto", "encubierto"),
    ("cambia a sintetico", "sintetico"), ("cambia al modo industrial", "industrial"),
    ("ponte en modo encubierto", "encubierto"), ("ponte en industrial", "industrial"),
    ("casper, vuelve a la forma core", "core"), ("pasa a industrial", "industrial"),
    ("vuelve a automatico", "auto"), ("regresa al modo automatico", "auto"),
    ("core", None), ("vuelve a casa", None), ("cambia a modo avion", None),
    ("que es el modo avion", None), ("explicame el modo industrial de produccion", None),
    ("hola", None)])
def test_pedir_forma(mensaje, forma):
    assert avatar.pedir_forma(mensaje) == forma


def test_entra_en_modo_sintetico_cambia_la_cara_de_verdad(monkeypatch):
    monkeypatch.setattr(main, "_procesar", lambda m: pytest.fail("no debe ir al modelo"))
    r = main.process_message("entra en modo sintetico")
    assert avatar.forma_manual["forma"] == "sintetico" and "SINTÉTICO" in r
    assert avatar.forma_visible("core") == "sintetico"  # manda sobre la automática
    main.process_message("modo industrial")
    assert avatar.forma_visible("encubierto") == "industrial"
    main.process_message("modo automatico")
    assert avatar.forma_manual["forma"] is None and avatar.forma_visible("encubierto") == "encubierto"


def test_vuelve_a_core_con_mayusculas_y_tildes_cambia_la_cara(monkeypatch):
    # main pasa el mensaje tal cual llega de la voz o el teclado.
    monkeypatch.setattr(main, "_procesar", lambda m: pytest.fail("no debe ir al modelo"))
    main.process_message("Entra en modo Sintético")
    assert avatar.forma_manual["forma"] == "sintetico"
    main.process_message("Vuelve a Core.")
    assert avatar.forma_manual["forma"] == "core"
    main.process_message("Regresa a automático")
    assert avatar.forma_manual["forma"] is None


def test_el_prompt_sabe_que_tiene_cara_y_formas():
    import cerebro
    prompt = cerebro._prompt_sistema({"nombre": "David Prueba"})
    assert "Tienes rostro" in prompt and "Nunca digas que no tienes cara" in prompt
    for nombre in ("CORE", "INDUSTRIAL", "ENCUBIERTO", "SINTÉTICO"):
        assert nombre in prompt


# --- Máquina de estados del avatar (OBSIDIAN) ---

def test_cada_estado_tiene_ojos_y_etiqueta():
    assert set(avatar.ESTADOS) == set(avatar.OJOS) == set(avatar.ETIQUETAS)
    assert avatar.ETIQUETAS["reposo"] == "IDLE" and avatar.ETIQUETAS["alerta"] == "ALERT"


def test_un_turno_completo():
    e = avatar.siguiente_estado("reposo", "turno")
    assert e == "pensando"
    e = avatar.siguiente_estado(e, avatar.evento_de_herramienta("investigar"))
    assert e == "analizando"
    e = avatar.siguiente_estado(e, avatar.evento_de_herramienta("nota"))
    assert e == "ejecutando"
    e = avatar.siguiente_estado(e, "hablar")
    assert e == "hablando"
    assert avatar.siguiente_estado(e, "listo") == "reposo"


def test_estados_breves_vuelven_solos():
    for estado in avatar.TRANSITORIOS:
        assert avatar.siguiente_estado(estado, "expira") == "reposo"
    assert avatar.siguiente_estado("alerta", "expira") == "alerta"  # el sí/no sigue pendiente


def test_dormir_y_despertar_solo_desde_su_estado():
    assert avatar.siguiente_estado("reposo", "inactivo") == "dormido"
    assert avatar.siguiente_estado("pensando", "inactivo") == "pensando"  # nunca a mitad de turno
    assert avatar.siguiente_estado("dormido", "despertar") == "reposo"
    assert avatar.siguiente_estado("hablando", "despertar") == "hablando"


def test_sin_red_y_vuelta():
    assert avatar.siguiente_estado("reposo", "sin_red") == "desconectado"
    assert avatar.siguiente_estado("desconectado", "red") == "reposo"
    assert avatar.siguiente_estado("pensando", "red") == "pensando"


def test_alerta_error_confuso_sarcasmo():
    assert avatar.siguiente_estado("pensando", "confirmacion") == "alerta"
    assert avatar.siguiente_estado("pensando", "error") == "error"
    assert avatar.siguiente_estado("pensando", "desconocido") == "confuso"
    assert avatar.siguiente_estado("pensando", "mirada") == "sarcasmo"
    assert avatar.OJOS["alerta"][0] == avatar.OJOS["error"][0] == "#E32636"  # rojo solo aquí
    rojos = [e for e, (color, *_) in avatar.OJOS.items() if color == "#E32636"]
    assert sorted(rojos) == ["alerta", "error"]


def test_evento_inventado_falla_en_voz_alta():
    with pytest.raises(ValueError):
        avatar.siguiente_estado("reposo", "bailar")


def test_sarcasmo_entrecierra_un_ojo_y_hablando_sigue_la_voz():
    assert avatar.gesto("sarcasmo")[1] < 1
    assert avatar.brillo_ojos("hablando", 0, pulso=1) > avatar.brillo_ojos("hablando", 0, pulso=0)


def test_render_de_todos_los_estados_y_del_arranque():
    a = avatar.Avatar(alto=80)
    for estado in avatar.ESTADOS:
        assert a.cuadro("core", "core", 1, estado, 0.3).size == a.tam
    for p in (0, 0.5, 0.9, 1):
        assert a.ensamblar("industrial", p).size == a.tam
    # Al empezar el arranque no hay ojos encendidos: los ojos llegan al final.
    assert a.ensamblar("core", 0.2).convert("L").getextrema()[1] < 200


def test_forma_manual_manda_sobre_el_codigo(monkeypatch):
    monkeypatch.setitem(avatar.forma_manual, "forma", "core")
    automatica = avatar.forma_para(["ejecutar_python"], [FLASH], 2.0)
    assert automatica == "industrial" and avatar.forma_visible(automatica) == "core"
