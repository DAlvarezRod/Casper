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


def test_el_prompt_sabe_que_tiene_cara_y_formas():
    import cerebro
    prompt = cerebro._prompt_sistema({"nombre": "David Prueba"})
    assert "Tienes rostro" in prompt and "Nunca digas que no tienes cara" in prompt
    for nombre in ("CORE", "INDUSTRIAL", "ENCUBIERTO", "SINTÉTICO"):
        assert nombre in prompt
