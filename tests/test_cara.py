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
    c._ir_al_chat = lambda: None      # OBSIDIAN: sin pestañas, el chat vive en Inicio
    c._evento = lambda evento: None    # la máquina de estados del avatar
    c._anotar = lambda texto: None     # el registro del panel derecho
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


def test_parpadeo_con_escala_suave():
    assert cara.apertura_ojos(1.0) == 1.0
    assert cara.apertura_ojos(cara.PARPADEO_DURA / 2) < 1e-9  # cerrados a mitad
    cuarto = cara.apertura_ojos(cara.PARPADEO_DURA / 4)
    assert 0 < cuarto < 1  # a medio cerrar, no de golpe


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




# --- OBSIDIAN ---

import inspect
import re

import diseno


def test_no_queda_el_boton_cambiar_cerebro():
    # Casper elige el modelo solo (agente.elegir_cerebro): en la cara no hay
    # selector, solo un indicador del modelo activo.
    fuente = inspect.getsource(cara)
    assert "Cambiar cerebro" not in fuente
    for viejo in ("toggle_cerebro", "alternar_proveedor", "guardar_proveedor", "cargar_proveedor"):
        assert not hasattr(cara, viejo) and not hasattr(cara.Cara, viejo)
    assert "MODELO" in fuente and hasattr(cara.Cara, "_modelo_activo")


def test_paleta_y_fuentes_centralizadas():
    assert diseno.PALETA == {"negro": "#050505", "carbon": "#0C0C0C", "grafito": "#151515",
                             "metal": "#252525", "acero": "#454545", "plata": "#A6A6A6",
                             "blanco": "#EEEEEE", "rojo": "#8B0000", "rojo_vivo": "#E32636"}
    # Ningún color escrito a mano fuera del sistema de diseño.
    import avatar
    for modulo in (cara, avatar):
        assert re.findall(r"#[0-9A-Fa-f]{6}\b", inspect.getsource(modulo)) == [], modulo.__name__
    assert {r: f[0] for r, f in diseno.FUENTES.items()} == {
        "titulo": "Space Grotesk", "tecnica": "IBM Plex Mono", "texto": "Inter",
        "indicador": "Rajdhani SemiBold"}
    for archivo in diseno.ARCHIVOS_FUENTES:  # descargadas al repo, no a mano en Windows
        assert os.path.exists(os.path.join(diseno.CARPETA_FUENTES, archivo)), archivo


def test_fuente_con_respaldo_del_sistema():
    assert diseno.fuente("texto", 10, disponibles={"Inter"}) == ("Inter", 10)
    assert diseno.fuente("texto", 10, disponibles=set()) == ("Segoe UI", 10)
    assert diseno.fuente("titulo", 14, "bold", set()) == ("Bahnschrift", 14, "bold")
    assert diseno.titulo_espaciado("Casper") == "C A S P E R"


def test_interacciones_en_su_rango():
    assert 0.15 <= diseno.RAPIDA <= diseno.MEDIA <= diseno.LENTA <= 0.35
    assert diseno.ARRANQUE > diseno.LENTA and diseno.CAMBIO_FORMA > diseno.LENTA


def test_secciones_solo_reales_o_marcadas():
    reales = {c for c, _, _, existe in cara.SECCIONES if existe}
    assert reales == {"inicio", "conversaciones", "memoria", "tareas", "sistema", "configuracion"}
    assert {c for c, _, _, existe in cara.SECCIONES if not existe} == {"proyectos", "automatizaciones"}
    for clave in reales - {"inicio"}:  # cada una tiene su vista de verdad
        assert hasattr(cara.Cara, f"_crear_{clave}")


def test_memoria_relevante_solo_lo_que_hay():
    hechos = [(1, "Nací en 2007"), (2, "Estudio en la Javeriana"), (3, "Mi examen de física es el lunes")]
    assert cara.memoria_relevante(hechos, "cuándo es el examen de FÍSICA") == [
        "Mi examen de física es el lunes"]
    assert cara.memoria_relevante(hechos, "que es la vida") == []


def test_flota_sin_rebotar():
    valores = [cara.flotacion(t / 10) for t in range(100)]
    assert max(valores) <= 3 and min(valores) >= -3


def test_voces_configurables_con_una_local():
    assert cara.VOCES[0][1] == "es-ES-AlvaroNeural"
    assert any(v is None for _, v in cara.VOCES)  # la opción que no sale del equipo


# --- Fase 11: la escucha nunca se queda atascada en LISTENING ---

def test_escucha_colgada_solo_si_listening_sin_micro():
    assert cara.escucha_colgada("escuchando", False, desde=0, ahora=cara.ARRANQUE_MICRO_MAX + 1)
    assert not cara.escucha_colgada("escuchando", False, desde=0, ahora=1)   # aún abriendo
    assert not cara.escucha_colgada("escuchando", True, desde=0, ahora=999)  # grabando de verdad
    assert not cara.escucha_colgada("pensando", False, desde=0, ahora=999)


def _cara_de_voz():
    c = _cara_sin_ventana()
    c.modo_voz, c._sesion_voz, c.estado = True, 1, "escuchando"
    hechos = []
    c._listo = lambda evento="listo": hechos.append(("listo", evento))
    c._salir_modo_voz = lambda: hechos.append("salir_voz")
    c._chat = lambda quien, texto: hechos.append((quien, texto))
    c.enviar = lambda texto, hablar=False: hechos.append(("enviar", texto))
    c.parar_todo = lambda: hechos.append("parar")
    return c, hechos


def test_detente_dicho_cierra_la_sesion_de_voz_sin_turno():
    c, hechos = _cara_de_voz()
    c._escuchado(("Detente", None), 1)
    assert hechos == [("listo", "listo"), "salir_voz", "parar"]


def test_resultado_de_una_escucha_vieja_se_ignora():
    c, hechos = _cara_de_voz()
    c._escuchado(("que hora es", None), 0)  # el vigilante ya la cerró (sesión 1)
    assert hechos == []
    c._escuchado(("que hora es", None), 1)
    assert hechos[-1] == ("enviar", "que hora es")


def test_vigilante_cierra_la_escucha_colgada(monkeypatch):
    c, hechos = _cara_de_voz()
    c._estado_desde = 0.0
    monkeypatch.setattr(cara.time, "perf_counter", lambda: cara.ARRANQUE_MICRO_MAX + 1)
    monkeypatch.setitem(cara.voz.micro, "abierto", False)
    c._vigilar_escucha()
    assert cara.voz.detener.is_set() and c._sesion_voz == 2
    assert ("listo", "listo") in hechos and "salir_voz" in hechos
    assert any(h[0] == "casper" and "no respondió" in h[1] for h in hechos if isinstance(h, tuple))
    cara.voz.detener.clear()


def test_invocar_trae_la_cara_y_enfoca_la_entrada():
    c = _cara_sin_ventana()
    hechos = []
    c.prefs = {"siempre_encima": False}
    c.cerrar_compacto = lambda: hechos.append("compacto")
    c.mostrar = lambda: hechos.append("mostrar")
    c.mostrar_vista = lambda v: hechos.append(("vista", v))
    c.root = SimpleNamespace(attributes=lambda *a: hechos.append(("encima", a[1])),
                             after=lambda ms, f: f())
    c.entrada = SimpleNamespace(focus_force=lambda: hechos.append("foco"))
    c.invocar()
    assert hechos == ["compacto", "mostrar", ("vista", "inicio"), ("encima", True),
                      ("encima", False), "foco"]


import ast  # noqa: E402


# --- Los bucles de la ventana sobreviven a un fallo al dibujar ---

class CaraMuda(cara.Cara):
    # Solo los bucles: sin ventana, con una raíz que apunta lo que se programa.
    def __init__(self):
        self.programado, self.notas, self._fallos_vistos = [], [], set()
        self.root = self

    def after(self, ms, funcion):
        self.programado.append((ms, funcion))

    def _anotar(self, texto):
        self.notas.append(texto)

    def _paso_de_dibujo(self):
        raise RuntimeError("lienzo roto")

    _cada_segundo = _paso_de_dibujo


def test_un_fallo_al_dibujar_no_para_los_bucles(tmp_path, monkeypatch):
    monkeypatch.setattr(cara, "FALLOS", str(tmp_path / "fallos.log"))
    c = CaraMuda()
    for _ in range(3):
        c._tick()
    c._tick_lento()
    assert [f for _, f in c.programado] == [c._tick] * 3 + [c._tick_lento]
    assert all(ms > 0 for ms, _ in c.programado)
    # Se anota una vez, no treinta por segundo, y el archivo dice dónde fue.
    assert len(c.notas) == 1 and "lienzo roto" in c.notas[0]
    assert (tmp_path / "fallos.log").read_text(encoding="utf-8").count("Traceback") == 1


def test_el_bucle_usa_la_espera_que_pide_el_cuadro():
    c = CaraMuda()
    c._paso_de_dibujo = lambda: 33
    c._tick()
    assert c.programado == [(33, c._tick)] and c.notas == []


def test_ningun_metodo_de_la_cara_pisa_a_otro():
    # Dos métodos con el mismo nombre en una clase: el segundo borra al primero sin avisar.
    clase = next(n for n in ast.parse(inspect.getsource(cara)).body
                 if isinstance(n, ast.ClassDef) and n.name == "Cara")
    nombres = [m.name for m in clase.body if isinstance(m, ast.FunctionDef)]
    assert sorted(nombres) == sorted(set(nombres))


def test_las_ondas_aguantan_que_el_microfono_escriba_a_la_vez(monkeypatch):
    from PIL import ImageTk
    monkeypatch.setattr(ImageTk, "PhotoImage", lambda img: img)
    c = CaraMuda()
    c.prefs, c._avatares, c._fotos = {"animaciones_reducidas": True}, {100: None}, {}
    c._niveles = cara.deque([0.0] * 40, maxlen=40)
    c._cuadro = lambda alto, t: SimpleNamespace(width=100, height=100)
    barras = []
    lienzo = SimpleNamespace(
        winfo_width=lambda: 400, winfo_height=lambda: 200, delete=lambda *a: None,
        create_image=lambda *a, **k: None,
        create_rectangle=lambda *a, **k: (barras.append(a), c._niveles.append(500.0)))
    lienzo = type("Lienzo", (), {k: staticmethod(v) for k, v in vars(lienzo).items()})()
    c._pintar_rostro(lienzo, 100, 0.0, True)
    assert len(barras) == 40


class VarFalsa:
    def __init__(self, valor):
        self.valor = valor

    def get(self):
        return self.valor

    def set(self, valor):
        self.valor = valor


def test_f11_quita_y_pone_la_pantalla_completa_y_se_recuerda():
    assert cara.preferencias.DEFECTO["pantalla_completa"] is True
    c, puesto = CaraMuda(), {}
    c.root = SimpleNamespace(attributes=puesto.__setitem__)
    c.var_reducir, c.var_encima, c.var_previa = VarFalsa(False), VarFalsa(False), VarFalsa(True)
    c.var_completa = VarFalsa(True)
    c.alternar_pantalla_completa()
    assert puesto["-fullscreen"] is False and cara.preferencias.cargar()["pantalla_completa"] is False
    c.alternar_pantalla_completa()
    assert puesto["-fullscreen"] is True and cara.preferencias.cargar()["pantalla_completa"] is True
