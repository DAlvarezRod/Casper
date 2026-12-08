# Pruebas de la lógica no-GUI de la cara (Fase 9): ninguna abre ventanas.
import os
import queue
from types import SimpleNamespace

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


def test_hoy_deja_el_resumen_tal_cual():
    # El resumen ya saluda según la hora: la cara no lo recorta.
    secciones = cara.armar_hoy("Buenas tardes. Hoy es lunes.", "t", "r", "n")
    assert secciones[0] == ("Resumen", "Buenas tardes. Hoy es lunes.")
    assert [titulo for titulo, _ in secciones] == ["Resumen", "Tareas", "Recordatorios", "Notas"]


def test_responder_normaliza_y_despacha(monkeypatch):
    recibidos = []
    monkeypatch.setattr(cara.casper, "process_message", lambda m: recibidos.append(m) or "ok")
    assert cara.responder("Qué HORA es") == "ok"
    assert recibidos == [cara.casper.normalize_text("Qué HORA es")]


def _cara_sin_ventana():
    # Una Cara sin tkinter: solo los atributos que tocan enviar/aviso.
    c = object.__new__(cara.Cara)
    c.ocupado = False
    c.entrada = SimpleNamespace(get=lambda: "", delete=lambda *a: None)
    c.tabs = SimpleNamespace(select=lambda i: None)
    c._chat = lambda quien, texto: None
    c.en_fondo = lambda trabajo, al_terminar: al_terminar(trabajo())
    return c


def test_el_chat_pasa_por_responder(monkeypatch):
    llamadas = []
    monkeypatch.setattr(cara, "responder", lambda m: llamadas.append(m) or "hola David")
    c = _cara_sin_ventana()
    c._respuesta = lambda pregunta, r, hablar: llamadas.append(("respuesta", r))
    c.enviar("hola")
    assert llamadas == ["hola", ("respuesta", "hola David")]


def test_aviso_de_recordatorio_entra_por_la_cola():
    c = _cara_sin_ventana()
    c.cola = queue.Queue()
    avisos = []
    c.aviso = avisos.append
    c._encolar_aviso("llamar al banco")
    assert avisos == []  # aún no: tkinter lo procesa en su hilo
    c.cola.get_nowait()()
    assert avisos == ["llamar al banco"]
    assert cara.texto_aviso("llamar al banco") == "⏰ Recordatorio: llamar al banco"


def test_toggle_de_proveedor():
    # Tres cerebros en ciclo (8 dic: Nemotron entra al selector).
    env = {}
    assert cara.proveedor_actual(env) == "ollama"  # mismo defecto que cerebro
    assert cara.alternar_proveedor(env) == "gemini"
    assert env["CASPER_LLM"] == "gemini"
    assert cara.alternar_proveedor(env) == "nemotron"
    assert env["CASPER_LLM"] == "nemotron"
    assert cara.alternar_proveedor(env) == "ollama"
    assert env["CASPER_LLM"] == "ollama"


def test_toggle_cambia_el_entorno_que_lee_el_cerebro(monkeypatch):
    monkeypatch.setenv("CASPER_LLM", "ollama")
    cara.alternar_proveedor()
    assert os.environ["CASPER_LLM"] == "gemini"


def test_etiquetas_de_proveedor():
    assert cara.etiqueta_proveedor("gemini") == "Gemini 3.5 Flash-Lite · nube"
    assert cara.etiqueta_proveedor("ollama") == "Ollama · local, sin clave"
    assert cara.etiqueta_proveedor("nemotron") == "Nemotron · NVIDIA registra entradas"


def test_la_eleccion_de_cerebro_persiste_entre_arranques(tmp_path):
    ruta = str(tmp_path / "preferencias.json")
    env = {"CASPER_LLM": "gemini"}
    cara.guardar_proveedor(cara.alternar_proveedor(env), ruta)
    nuevo_arranque = {"CASPER_LLM": "ollama"}  # lo que diga el .env
    assert cara.cargar_proveedor(nuevo_arranque, ruta) == "nemotron"
    assert nuevo_arranque["CASPER_LLM"] == "nemotron"
    assert "nvapi" not in open(ruta, encoding="utf-8").read()  # solo el nombre


def test_preferencias_rotas_o_ajenas_no_cambian_el_cerebro(tmp_path):
    env = {"CASPER_LLM": "gemini"}
    assert cara.cargar_proveedor(env, str(tmp_path / "no-existe.json")) == "gemini"
    rota = tmp_path / "rota.json"
    rota.write_text("{no es json", encoding="utf-8")
    assert cara.cargar_proveedor(env, str(rota)) == "gemini"
    rara = tmp_path / "rara.json"
    rara.write_text('{"cerebro": "gpt"}', encoding="utf-8")
    assert cara.cargar_proveedor(env, str(rara)) == "gemini"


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


# --- Pulido visual: matemática pura, sin ventanas ---

def test_suavizar_acelera_y_frena():
    assert cara.suavizar(0) == 0 and cara.suavizar(1) == 1
    assert cara.suavizar(0.5) == 0.5
    assert cara.suavizar(-3) == 0 and cara.suavizar(7) == 1  # se recorta
    # Nunca lineal: arranca y termina más lento que una recta.
    assert cara.suavizar(0.1) < 0.1
    assert cara.suavizar(0.9) > 0.9
    valores = [cara.suavizar(i / 20) for i in range(21)]
    assert valores == sorted(valores)  # monótona


def test_respiracion_de_tres_segundos():
    assert cara.ESTADOS_ORBE["reposo"]["periodo"] == 3.0
    assert abs(cara.radio_orbe("reposo", 0.4) - cara.radio_orbe("reposo", 3.4)) < 1e-9


def test_transicion_del_orbe_interpola():
    t = 0.37
    a, b = cara.radio_orbe("reposo", t), cara.radio_orbe("escuchando", t)
    assert cara.radio_transicion("reposo", "escuchando", t, 0) == a
    assert cara.radio_transicion("reposo", "escuchando", t, 1) == b
    medio = cara.radio_transicion("reposo", "escuchando", t, 0.5)
    assert min(a, b) <= medio <= max(a, b)


def test_parpadeo_con_escala_suave():
    assert cara.apertura_ojos(1.0) == 1.0
    assert cara.apertura_ojos(cara.PARPADEO_DURA / 2) < 1e-9  # cerrados a mitad
    cuarto = cara.apertura_ojos(cara.PARPADEO_DURA / 4)
    assert 0 < cuarto < 1  # a medio cerrar, no de golpe


def test_rectangulo_redondeado():
    import math
    import pytest
    pts = cara.puntos_redondeados(10, 20, 110, 60, 8)
    xs, ys = pts[0::2], pts[1::2]
    assert len(pts) == 4 * 9 * 2  # 4 esquinas x (8 tramos + 1) puntos
    assert (min(xs), max(xs), min(ys), max(ys)) == pytest.approx((10, 110, 20, 60))
    assert pts[:2] == pytest.approx([102, 20])  # la esquina empieza a r del borde
    # Todos los puntos de la esquina superior derecha están a r de su centro.
    for x, y in zip(xs[:9], ys[:9]):
        assert math.hypot(x - 102, y - 28) == pytest.approx(8)
    # Un radio enorme se recorta a media altura: queda una píldora.
    pildora = cara.puntos_redondeados(0, 0, 100, 30, 99)
    assert pildora[:2] == pytest.approx([85, 0])
    assert pildora[16:18] == pytest.approx([100, 15])  # el lado es medio círculo
    # Radio negativo = esquinas a 90°, sin romper.
    assert cara.puntos_redondeados(0, 0, 10, 10, -5)[:2] == pytest.approx([10, 0])


def test_burbujas_a_cada_lado():
    tu = cara.caja_burbuja("tu", 400, 100, 20, 30)
    casper_ = cara.caja_burbuja("casper", 400, 100, 20, 30)
    assert tu[2] == 400 - cara.BURBUJA_MARGEN  # pegada a la derecha
    assert casper_[0] == cara.BURBUJA_MARGEN    # pegada a la izquierda
    px, py = cara.BURBUJA_PAD
    assert tu[2] - tu[0] == 100 + 2 * px and tu[3] - tu[1] == 20 + 2 * py
    assert tu[1] == casper_[1] == 30


def test_burbuja_larga_no_se_sale():
    ancho = 400
    for quien in ("tu", "casper"):
        x1, _, x2, _ = cara.caja_burbuja(quien, ancho, cara.ancho_max_texto(ancho), 200, 0)
        assert x1 >= cara.BURBUJA_MARGEN and x2 <= ancho - cara.BURBUJA_MARGEN
        assert x2 - x1 <= ancho * cara.BURBUJA_MAX
    assert cara.ancho_max_texto(10) == 60  # mínimo legible aunque el chat sea diminuto


def test_pildora_de_pestana():
    assert cara.pildora_pestana(0, 3, 300, 36) == (3, 3, 97, 33)
    assert cara.pildora_pestana(2, 3, 300, 36) == (203, 3, 297, 33)
