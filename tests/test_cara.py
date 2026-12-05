# Pruebas de la lógica no-GUI de la cara (Fase 9): ninguna abre ventanas.
import os

import cara


def test_saludo_por_hora():
    assert cara.saludo(5, "David") == "Buenos días, David"
    assert cara.saludo(11, "David") == "Buenos días, David"
    assert cara.saludo(12, "David") == "Buenas tardes, David"
    assert cara.saludo(18, "David") == "Buenas tardes, David"
    assert cara.saludo(19, "David") == "Buenas noches, David"
    assert cara.saludo(0, "David") == "Buenas noches, David"
    assert cara.saludo(4, "David") == "Buenas noches, David"


def test_nombre_corto_es_el_primer_nombre():
    assert cara.nombre_corto() == "David"


def test_estados_del_orbe():
    assert set(cara.ESTADOS_ORBE) == {"reposo", "escuchando", "pensando", "hablando"}
    # Escuchando pulsa más rápido que el reposo.
    assert cara.ESTADOS_ORBE["escuchando"]["periodo"] < cara.ESTADOS_ORBE["reposo"]["periodo"]
    assert cara.ESTADOS_ORBE["pensando"]["adorno"] == "anillo"
    assert cara.ESTADOS_ORBE["hablando"]["adorno"] == "ondas"


def test_radio_orbe_respira_alrededor_de_la_base():
    radios = [cara.radio_orbe("reposo", t / 10) for t in range(40)]
    assert min(radios) < 60 < max(radios)
    assert max(radios) <= 60 * 1.04 + 1e-9


def test_ojos_parpadean():
    assert not cara.ojos_abiertos(0.05)
    assert cara.ojos_abiertos(1.0)
    assert not cara.ojos_abiertos(cara.PARPADEO_CADA + 0.05)


def test_hoy_quita_el_buenos_dias_del_resumen():
    secciones = cara.armar_hoy("Buenos días. Hoy es lunes.", "t", "r", "n")
    assert secciones[0] == ("Resumen", "Hoy es lunes.")
    assert [titulo for titulo, _ in secciones] == ["Resumen", "Tareas", "Recordatorios", "Notas"]


def test_toggle_de_proveedor():
    env = {}
    assert cara.proveedor_actual(env) == "ollama"  # mismo defecto que cerebro
    assert cara.alternar_proveedor(env) == "gemini"
    assert env["CASPER_LLM"] == "gemini"
    assert cara.alternar_proveedor(env) == "ollama"
    assert env["CASPER_LLM"] == "ollama"


def test_toggle_cambia_el_entorno_que_lee_el_cerebro(monkeypatch):
    monkeypatch.setenv("CASPER_LLM", "ollama")
    cara.alternar_proveedor()
    assert os.environ["CASPER_LLM"] == "gemini"


def test_etiquetas_de_proveedor():
    assert cara.etiqueta_proveedor("gemini") == "Gemini 3.5 Flash-Lite · nube"
    assert cara.etiqueta_proveedor("ollama") == "Ollama · local, sin clave"


def test_busqueda_de_memoria():
    hechos = [(7, "Nací en 2007"), (9, "Prefiero respuestas cortas"), (12, "Estudio en la Javeriana")]
    # Sin acentos ni mayúsculas, y con la posición en la lista completa
    # (la que espera memoria.borrar_hecho), no el id de la base.
    assert cara.filtrar_hechos(hechos, "naci") == [(1, "Nací en 2007")]
    assert cara.filtrar_hechos(hechos, "JAVERIANA") == [(3, "Estudio en la Javeriana")]
    assert len(cara.filtrar_hechos(hechos, "")) == 3
    assert cara.filtrar_hechos(hechos, "xyz") == []


def test_icono_del_tray():
    img = cara.crear_icono(64)
    assert img.size == (64, 64)
    assert img.getpixel((0, 0))[3] == 0  # esquina transparente
