# Cara de Casper (Fase 9): una app de bandeja para Windows.
# Es una capa ENCIMA de Casper, no un segundo Casper: cada mensaje pasa
# por el mismo dispatcher de la CLI (main.process_message), la memoria
# es memoria.py y la voz es voz.py. Aquí solo vive lo visual.
#
# Arriba: lógica pura (saludo, estados del orbe, briefing, proveedor,
# búsqueda de memoria), testeable sin abrir ventanas (tests/test_cara.py).
# Abajo: la ventana tkinter y el icono de pystray.
#
# Ejecutar desde la raíz del repo: .venv\Scripts\python.exe -m src.cara
import json
import math
import os
import queue
import random
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import ttk

# Los módulos de Casper se importan entre sí por nombre corto
# ("from voz import ..."), así que src/ tiene que estar en el path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agente  # noqa: E402
import avatar  # noqa: E402
import main as casper  # noqa: E402  (carga el .env al importarse)
import memoria  # noqa: E402

BLANCO = "#FFFFFF"
CEREZA = "#FF2E4D"
TEAL = "#0B6E6E"
SOL = "#FFC53D"
FONDO = "#14161A"
FONDO_2 = "#1E2127"
GRIS = "#9AA0A6"
BURBUJA_CASPER = "#2A2E35"  # gris oscuro neutro: se distingue del fondo del chat


# --- Lógica pura ---

def nombre_corto():
    # "David Esteban Álvarez Rodriguez" -> "David".
    return casper.USUARIO["nombre"].split()[0]


def saludo(hora, nombre):
    # Mismas franjas que el resumen de la CLI.
    return f"{casper.saludo_hora(hora)}, {nombre}"


def responder(mensaje):
    # Única entrada al cerebro desde la cara: el mismo camino que la CLI.
    return casper.process_message(casper.normalize_text(mensaje))


def texto_aviso(texto):
    return f"⏰ Recordatorio: {texto}"


# Cada estado del orbe: periodo de la respiración (s), amplitud (fracción
# del radio) y qué adorno lleva (anillo girando u ondas).
ESTADOS_ORBE = {
    "reposo":     {"periodo": 3.0, "amplitud": 0.04, "adorno": None},
    "escuchando": {"periodo": 0.8, "amplitud": 0.08, "adorno": None},
    "pensando":   {"periodo": 3.0, "amplitud": 0.03, "adorno": "anillo"},
    "hablando":   {"periodo": 2.0, "amplitud": 0.05, "adorno": "ondas"},
}
TRANSICION_ORBE = 0.3  # segundos para pasar de un estado a otro
PARPADEO_CADA = 4.0   # segundos entre parpadeos
PARPADEO_DURA = 0.2   # segundos que dura un parpadeo (cerrar + abrir)


def suavizar(x):
    # Easing cúbico de entrada y salida: acelera y frena. x fuera de [0, 1] se recorta.
    x = min(1.0, max(0.0, x))
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def radio_orbe(estado, t, base=60):
    # El seno ya acelera y frena solo: respira sin pasos lineales.
    p = ESTADOS_ORBE[estado]
    return base * (1 + p["amplitud"] * math.sin(2 * math.pi * t / p["periodo"]))


def radio_transicion(desde, hacia, t, f, base=60):
    # Mezcla la respiración de dos estados; f (ya suavizado) va de 0 a 1.
    return radio_orbe(desde, t, base) * (1 - f) + radio_orbe(hacia, t, base) * f


def apertura_ojos(t):
    # 1 = abiertos, 0 = cerrados; el parpadeo cierra y abre con un seno.
    x = t % PARPADEO_CADA
    return 1.0 if x >= PARPADEO_DURA else 1 - math.sin(math.pi * x / PARPADEO_DURA)


def ojos_abiertos(t):
    return apertura_ojos(t) > 0.5


def puntos_redondeados(x1, y1, x2, y2, r, pasos=8):
    # Rectángulo redondeado para Canvas.create_polygon (tkinter no lo trae):
    # cada esquina es un cuarto de círculo de radio r muestreado en pasos
    # tramos, en sentido horario desde arriba a la derecha. r se recorta a
    # media altura/anchura, así un radio enorme da una píldora.
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = []
    for cx, cy, desde in ((x2 - r, y1 + r, -90), (x2 - r, y2 - r, 0),
                          (x1 + r, y2 - r, 90), (x1 + r, y1 + r, 180)):
        for k in range(pasos + 1):
            a = math.radians(desde + 90 * k / pasos)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


BURBUJA_PAD = (12, 8)  # relleno horizontal y vertical dentro de la burbuja
BURBUJA_MARGEN = 12    # distancia al borde del chat
BURBUJA_MAX = 0.75     # fracción del ancho del chat que puede ocupar una burbuja


def ancho_max_texto(ancho_chat):
    return max(60, int(ancho_chat * BURBUJA_MAX) - 2 * BURBUJA_PAD[0])


def caja_burbuja(quien, ancho_chat, ancho_texto, alto_texto, y):
    # (x1, y1, x2, y2): las de David a la derecha, las de Casper a la izquierda.
    w = ancho_texto + 2 * BURBUJA_PAD[0]
    h = alto_texto + 2 * BURBUJA_PAD[1]
    x1 = ancho_chat - BURBUJA_MARGEN - w if quien == "tu" else BURBUJA_MARGEN
    return (x1, y, x1 + w, y + h)


def pildora_pestana(i, n, ancho, alto, margen=3):
    # Fondo píldora de la pestaña i de n en una barra de ancho x alto.
    seg = ancho / n
    return (i * seg + margen, margen, (i + 1) * seg - margen, alto - margen)


def armar_hoy(resumen, tareas, recordatorios, notas):
    # Secciones de la pestaña Hoy: [(título, texto)].
    return [
        ("Resumen", resumen),
        ("Tareas", tareas),
        ("Recordatorios", recordatorios),
        ("Notas", notas),
    ]


PROVEEDORES = ("ollama", "gemini", "nemotron")
# La elección de cerebro sobrevive a reiniciar la cara. Junto a notas.json,
# fuera de git (.gitignore). Solo guarda el nombre: nunca claves.
RUTA_PREFERENCIAS = "preferencias.json"


def proveedor_actual(env=os.environ):
    # Mismo valor por defecto que cerebro.responder.
    return env.get("CASPER_LLM", "ollama").lower()


def alternar_proveedor(env=os.environ):
    # cerebro y agente leen CASPER_LLM en cada llamada: cambiarla aquí cambia
    # el cerebro en caliente. Las claves nunca pasan por aquí: siguen en .env.
    actual = proveedor_actual(env)
    i = PROVEEDORES.index(actual) if actual in PROVEEDORES else -1
    nuevo = PROVEEDORES[(i + 1) % len(PROVEEDORES)]
    env["CASPER_LLM"] = nuevo
    return nuevo


def guardar_proveedor(proveedor, ruta=None):
    with open(ruta or RUTA_PREFERENCIAS, "w", encoding="utf-8") as f:
        json.dump({"cerebro": proveedor}, f)


def cargar_proveedor(env=os.environ, ruta=None):
    # La última elección gana al .env; un archivo roto o ajeno se ignora.
    try:
        with open(ruta or RUTA_PREFERENCIAS, encoding="utf-8") as f:
            elegido = json.load(f).get("cerebro")
    except (OSError, ValueError, AttributeError):
        return proveedor_actual(env)
    if elegido in PROVEEDORES:
        env["CASPER_LLM"] = elegido
    return proveedor_actual(env)


def etiqueta_proveedor(proveedor):
    if proveedor == "gemini":
        return "Gemini 3.5 Flash-Lite · nube"
    if proveedor == "nemotron":
        return "Nemotron · NVIDIA registra entradas"
    return "Ollama · local, sin clave"


def activar_dpi():
    # Pendiente de la Fase 9: sin esto, a escala >100 % Windows estira la
    # ventana como un mapa de bits (borrosa y más grande). Con el proceso
    # DPI-aware se pinta a píxel real, y tk scaling se fija en 96 ppp
    # (Cara.__init__) para que las fuentes midan lo mismo que al 100 %.
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
        return True
    except Exception:  # fuera de Windows, o Windows anterior a 8.1
        try:
            ctypes.windll.user32.SetProcessDPIAware()
            return True
        except Exception:
            return False


def filtrar_hechos(hechos, consulta):
    # hechos: [(id, texto)] de memoria.listar_hechos().
    # Devuelve [(posición, texto)]: posición 1-based en la lista COMPLETA,
    # que es lo que espera memoria.borrar_hecho aunque haya filtro.
    q = casper.normalize_text(consulta)
    return [(i + 1, texto) for i, (_, texto) in enumerate(hechos)
            if q in casper.normalize_text(texto)]


def _mezclar(c1, c2, f):
    # Interpola dos colores "#RRGGBB"; f=0 da c1, f=1 da c2.
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))


def crear_icono(tam=64):
    # El orbe del tray: degradado sol -> cereza con dos ojos.
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (tam, tam), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pasos = tam // 2
    for i in range(pasos):
        m = i * (tam / 2) / pasos * 0.6
        d.ellipse([m, m, tam - 1 - m, tam - 1 - m], fill=_mezclar(CEREZA, SOL, i / pasos))
    ojo = tam * 0.09
    for cx in (tam * 0.38, tam * 0.62):
        d.ellipse([cx - ojo, tam * 0.42 - ojo * 1.4, cx + ojo, tam * 0.42 + ojo * 1.4], fill=FONDO)
    return img


# --- GUI ---

def animar(widget, dur, paso, fin=None):
    # Llama paso(e) con e suavizado de 0 a 1 durante dur segundos (~60 fps).
    # Devuelve cortar(terminar=False): para la animación; con terminar=True
    # salta antes al estado final.
    t0, vivo = time.perf_counter(), [True]

    def cuadro():
        if not vivo[0]:
            return
        x = min(1.0, (time.perf_counter() - t0) / dur)
        paso(suavizar(x))
        if x < 1:
            widget.after(15, cuadro)
        else:
            vivo[0] = False
            if fin:
                fin()

    def cortar(terminar=False):
        if vivo[0] and terminar:
            paso(1.0)
            if fin:
                fin()
        vivo[0] = False

    cuadro()
    return cortar


def _es_hex(c):
    return isinstance(c, str) and len(c) == 7 and c.startswith("#")


def fundir(raiz, dur=0.18):
    # Fundido de entrada: todos los colores de raiz (y sus hijos, items de
    # Canvas y etiquetas de Text) parten del fondo y llegan a su color real.
    # tkinter no tiene transparencia por widget: esto la imita.
    cambios = []

    def capturar(w):
        for op in ("bg", "fg"):
            try:
                c = w.cget(op)
            except tk.TclError:  # widgets ttk no tienen bg/fg
                continue
            if _es_hex(c) and c.lower() != FONDO.lower():
                cambios.append((lambda v, w=w, op=op: w.config({op: v}), c))
        if isinstance(w, tk.Canvas):
            for item in w.find_all():
                for op in ("fill", "outline"):
                    try:
                        c = w.itemcget(item, op)
                    except tk.TclError:  # p. ej. items "window"
                        continue
                    if _es_hex(c):
                        cambios.append((lambda v, w=w, i=item, op=op: w.itemconfigure(i, {op: v}), c))
        if isinstance(w, tk.Text):
            for tag in w.tag_names():
                c = w.tag_cget(tag, "foreground")
                if _es_hex(c):
                    cambios.append((lambda v, w=w, t=tag: w.tag_config(t, foreground=v), c))
        for hijo in w.winfo_children():
            capturar(hijo)

    capturar(raiz)

    def paso(e):
        for poner, color in cambios:
            try:
                poner(_mezclar(FONDO, color, e))
            except tk.TclError:  # el widget se destruyó a mitad del fundido
                pass

    return animar(raiz, dur, paso)


class Pildora(tk.Canvas):
    # Botón plano en forma de píldora (tk.Button no redondea esquinas).
    def __init__(self, padre, texto, comando, color, texto_color=BLANCO, fondo=FONDO,
                 fuente=("Segoe UI", 10, "bold"), padx=16, pady=7):
        f = tkfont.Font(root=padre, font=fuente)
        w, h = f.measure(texto) + 2 * padx, f.metrics("linespace") + 2 * pady
        super().__init__(padre, width=w, height=h, bg=fondo, highlightthickness=0, cursor="hand2")
        self.color, self.hover = color, _mezclar(color, BLANCO, 0.18)
        self.forma = self.create_polygon(puntos_redondeados(0, 0, w - 1, h - 1, h / 2),
                                         fill=color, outline="")
        self.create_text(w / 2, h / 2, text=texto, fill=texto_color, font=fuente)
        self.bind("<Enter>", lambda e: self.itemconfigure(self.forma, fill=self.hover))
        self.bind("<Leave>", lambda e: self.itemconfigure(self.forma, fill=self.color))
        self.bind("<Button-1>", lambda e: comando())


class Caja(tk.Canvas):
    # Contenedor con esquinas redondeadas: los widgets van en self.dentro.
    # llenar=False: la caja mide lo que su contenido. llenar=True: el contenido
    # ocupa lo que la caja reciba del pack (p. ej. expand=True).
    def __init__(self, padre, color=FONDO_2, radio=14, pad=8, fondo=FONDO, llenar=False):
        super().__init__(padre, bg=fondo, highlightthickness=0, width=1, height=1)
        self.pad, self.radio = pad, radio
        self.forma = self.create_polygon(puntos_redondeados(0, 0, 1, 1, 0),
                                         fill=color, outline="")
        self.dentro = tk.Frame(self, bg=color)
        # place y no create_window: un item "window" fuera de la zona visible
        # (la caja nace con 1 px) nunca se mapea y la caja no crecería.
        if llenar:
            self.dentro.place(x=pad, y=pad, relwidth=1, width=-2 * pad, relheight=1, height=-2 * pad)
        else:
            self.dentro.place(x=pad, y=pad, relwidth=1, width=-2 * pad)
            self.dentro.bind("<Configure>", lambda e: self.config(height=e.height + 2 * pad))
        self.bind("<Configure>", lambda e: self.coords(
            self.forma, *puntos_redondeados(0, 0, e.width - 1, e.height - 1, self.radio)))


class Pestanas(tk.Canvas):
    # Barra propia de pestañas: un fondo píldora teal se desliza bajo la activa
    # y el contenido nuevo entra con un fundido corto. select(i) como ttk.Notebook.
    def __init__(self, padre, nombres, marcos, alto=36):
        super().__init__(padre, height=alto, bg=FONDO, highlightthickness=0, cursor="hand2")
        self.marcos, self.actual, self.alto, self.x = marcos, 0, alto, 0.0
        self._cortar_slide = self._cortar_fundido = lambda terminar=False: None
        self.pildora = self.create_polygon(puntos_redondeados(0, 0, 1, 1, 0),
                                           fill=TEAL, outline="")
        self.textos = [self.create_text(0, alto / 2, text=n, fill=GRIS,
                                        font=("Segoe UI", 10, "bold")) for n in nombres]
        marcos[0].pack(fill="both", expand=True)
        self.bind("<Configure>", lambda e: self._dibujar(self._x_de(self.actual)))
        self.bind("<Button-1>", lambda e: self.select(
            int(e.x * len(marcos) / max(1, self.winfo_width()))))

    def _x_de(self, i):
        return pildora_pestana(i, len(self.marcos), self.winfo_width(), self.alto)[0]

    def _dibujar(self, x):
        n, ancho = len(self.marcos), self.winfo_width()
        x1, y1, x2, y2 = pildora_pestana(0, n, ancho, self.alto)
        self.x = x
        self.coords(self.pildora, *puntos_redondeados(x, y1, x + x2 - x1, y2, self.alto))
        seg = ancho / n
        for k, t in enumerate(self.textos):
            self.coords(t, (k + 0.5) * seg, self.alto / 2)
            # El texto se ilumina según lo cerca que pase la píldora.
            cerca = max(0.0, 1 - abs(x - self._x_de(k)) / seg)
            self.itemconfigure(t, fill=_mezclar(GRIS, BLANCO, cerca))

    def select(self, i):
        if i == self.actual or not 0 <= i < len(self.marcos):
            return
        self._cortar_slide()
        self._cortar_fundido(terminar=True)  # deja el fundido anterior con sus colores reales
        self.marcos[self.actual].pack_forget()
        self.actual = i
        self.marcos[i].pack(fill="both", expand=True)
        self._cortar_fundido = fundir(self.marcos[i])
        desde, hasta = self.x, self._x_de(i)
        self._cortar_slide = animar(self, 0.22, lambda e: self._dibujar(desde + (hasta - desde) * e))


class Cara:
    def __init__(self):
        self.tk = tk
        self.cola = queue.Queue()  # trabajo para el hilo de tkinter
        self.estado = "reposo"
        self.ocupado = False
        self.t0 = datetime.now().timestamp()
        self.mensajes = []  # [(quien, texto)] del chat, para redibujar burbujas
        # Forma del avatar (avatar.py) y lo que lleva el turno para elegirla.
        self.forma = self._forma_previa = "core"
        self._cambio_forma = time.perf_counter()
        self._turno = {"herramientas": [], "modelos": [], "desde": None}
        self._mirada = {"desde": None, "ultima": None}
        cargar_proveedor()

        activar_dpi()
        self.root = root = tk.Tk()
        root.tk.call("tk", "scaling", 96 / 72)  # fuentes como al 100 % (ver activar_dpi)
        root.title("Casper")
        root.geometry("440x720")
        root.configure(bg=FONDO)
        # Cerrar la ventana solo la esconde: Casper sigue en el tray.
        root.protocol("WM_DELETE_WINDOW", root.withdraw)

        estilo = ttk.Style(root)
        estilo.theme_use("clam")
        estilo.configure("Vertical.TScrollbar", background=FONDO_2, troughcolor=FONDO,
                         bordercolor=FONDO, lightcolor=FONDO_2, darkcolor=FONDO_2,
                         arrowcolor=GRIS, gripcount=0, arrowsize=10)

        try:
            self.avatar = avatar.Avatar(alto=190, fondo=FONDO)
        except Exception:  # sin assets/: el orbe de siempre
            self.avatar = None
        self._foto = None  # el PhotoImage vivo (tkinter lo suelta si nadie lo guarda)
        self.canvas = tk.Canvas(root, width=440, height=210, bg=FONDO, highlightthickness=0)
        self.canvas.pack(pady=(8, 0))
        self.lbl_saludo = tk.Label(root, bg=FONDO, fg=BLANCO, font=("Segoe UI", 16, "bold"))
        self.lbl_saludo.pack()
        Pildora(root, "🎤  Hablar", self.voz, CEREZA).pack(pady=(10, 16))

        # El pie se empaqueta antes que las pestañas para que no lo tapen.
        pie = Caja(root, radio=16, pad=4)
        pie.pack(fill="x", side="bottom", padx=16, pady=(0, 14))
        self.lbl_cerebro = tk.Label(pie.dentro, bg=FONDO_2, fg=GRIS, font=("Segoe UI", 9),
                                    text=etiqueta_proveedor(proveedor_actual()))
        self.lbl_cerebro.pack(side="left", padx=10)
        Pildora(pie.dentro, "Cambiar cerebro", self.toggle_cerebro, TEAL, fondo=FONDO_2,
                fuente=("Segoe UI", 9), padx=12, pady=4).pack(side="right")

        # Primero se construye el contenido (sin empaquetar), luego la barra
        # de pestañas encima y por último el contenedor debajo de ella.
        cont = tk.Frame(root, bg=FONDO)
        marcos = [tk.Frame(cont, bg=FONDO) for _ in range(3)]
        self._crear_hoy(marcos[0])
        self._crear_chat(marcos[1])
        self._crear_memoria(marcos[2])
        self.tabs = Pestanas(root, ["Hoy", "Chat", "Memoria"], marcos)
        self.tabs.pack(fill="x", padx=16, pady=(0, 10))
        cont.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        self.cargar_hoy()
        self.cargar_memoria()
        # Los recordatorios suenan en el hilo del temporizador: el aviso
        # entra por la cola para tocar tkinter desde su propio hilo.
        casper._AVISO_RECORDATORIO = self._encolar_aviso
        # Cada paso del bucle agente llega desde el hilo del turno: por la cola.
        agente.al_paso = lambda h, m: self.cola.put(lambda: self._paso(h, m))
        self._tick()

    # El orbe no salta de estado: recuerda de dónde viene y cuándo cambió.
    @property
    def estado(self):
        return self._estado

    @estado.setter
    def estado(self, nuevo):
        self._estado_previo = getattr(self, "_estado", nuevo)
        self._estado = nuevo
        self._cambio = time.perf_counter()

    # -- hilos: tkinter solo se toca desde su propio hilo --
    def en_fondo(self, trabajo, al_terminar):
        # trabajo() corre en otro hilo (red, LLM, micrófono); al_terminar
        # recibe su resultado en el hilo de tkinter, vía la cola.
        def correr():
            try:
                r = trabajo()
            except Exception as e:
                r = f"Error: {e}"
            self.cola.put(lambda: al_terminar(r))
        threading.Thread(target=correr, daemon=True).start()

    def _tick(self):
        while not self.cola.empty():
            self.cola.get_nowait()()
        self.lbl_saludo.config(text=saludo(datetime.now().hour, nombre_corto()))
        if self.ocupado and self._turno["desde"] is not None:
            # Un turno que se alarga sin herramientas también cambia de forma.
            self._poner_forma(self._forma_del_turno())
        self._dibujar_orbe(datetime.now().timestamp() - self.t0)
        self.root.after(16, self._tick)

    # -- formas de Casper --
    def _forma_del_turno(self):
        t = self._turno
        return avatar.forma_para(t["herramientas"], t["modelos"], time.perf_counter() - t["desde"])

    def _paso(self, herramientas, modelos):
        self._turno.update(herramientas=herramientas, modelos=modelos)
        if self._turno["desde"] is not None:
            self._poner_forma(self._forma_del_turno())

    def _poner_forma(self, forma):
        if forma != self.forma:
            self._forma_previa, self.forma = self.forma, forma
            self._cambio_forma = time.perf_counter()

    def _volver_a_core(self):
        if not self.ocupado:
            self._poner_forma("core")

    # -- orbe --
    def _dibujar_orbe(self, t):
        c, cx, cy = self.canvas, 220, 105
        c.delete("all")
        f = suavizar((time.perf_counter() - self._cambio) / TRANSICION_ORBE)
        # Con avatar, el orbe ya no se pinta: sus adornos (ondas al hablar,
        # anillo al pensar) quedan detrás de la cabeza.
        r = radio_transicion(self._estado_previo, self.estado, t, f,
                             base=86 if self.avatar else 60)
        # Adornos del estado que se va y del que llega, cada uno con su peso.
        pesos = {}
        for estado, peso in ((self._estado_previo, 1 - f), (self.estado, f)):
            adorno = ESTADOS_ORBE[estado]["adorno"]
            pesos[adorno] = pesos.get(adorno, 0) + peso
        if pesos.get("ondas", 0) > 0.01:
            k = pesos["ondas"]
            for i in range(3):
                fase = (t / 1.5 + i / 3) % 1
                rr = r + fase * 35
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, width=2,
                              outline=_mezclar(FONDO, _mezclar(SOL, FONDO, fase), k))
        if pesos.get("anillo", 0) > 0.01:
            k, ra = pesos["anillo"], r + 14
            c.create_arc(cx - ra, cy - ra, cx + ra, cy + ra, start=(t * 240) % 360,
                         extent=100, style="arc", outline=_mezclar(FONDO, TEAL, k), width=4)
            c.create_arc(cx - ra, cy - ra, cx + ra, cy + ra, start=(t * 240 + 180) % 360,
                         extent=60, style="arc", outline=_mezclar(FONDO, BLANCO, k), width=2)
        if self.avatar is not None:
            self._dibujar_avatar(t, cx, cy)
            return
        pasos = 18
        for i in range(pasos):
            ri = r * (1 - i / pasos * 0.85)
            dy = -r * 0.25 * i / pasos  # el brillo amarillo sube un poco
            c.create_oval(cx - ri, cy + dy - ri, cx + ri, cy + dy + ri,
                          fill=_mezclar(CEREZA, SOL, i / pasos), outline="")
        ojo_w, ojo_h = r * 0.11, max(1, r * 0.17 * apertura_ojos(t))
        for ox in (-r * 0.28, r * 0.28):
            c.create_oval(cx + ox - ojo_w, cy - r * 0.1 - ojo_h,
                          cx + ox + ojo_w, cy - r * 0.1 + ojo_h, fill=FONDO, outline="")

    def _dibujar_avatar(self, t, cx, cy):
        from PIL import ImageTk
        f = (time.perf_counter() - self._cambio_forma) / avatar.TRANSICION
        desde = self._mirada["desde"]
        if desde is not None:
            # Mirada fija: ojos encendidos y quietos, y la cabeza se ladea.
            img = self.avatar.cuadro(self._forma_previa, self.forma, suavizar(f), self.estado, t,
                                     brillo=1.0, angulo=avatar.inclinacion(time.perf_counter() - desde))
        else:
            img = self.avatar.cuadro(self._forma_previa, self.forma, suavizar(f), self.estado, t,
                                     apertura=apertura_ojos(t))
        self._foto = ImageTk.PhotoImage(img)
        self.canvas.create_image(cx, cy, image=self._foto)

    def _rueda(self, lienzo):
        # La rueda del ratón solo mueve este lienzo mientras el puntero está encima.
        lienzo.bind("<Enter>", lambda e: lienzo.bind_all(
            "<MouseWheel>", lambda ev: lienzo.yview_scroll(-ev.delta // 120, "units")))
        lienzo.bind("<Leave>", lambda e: lienzo.unbind_all("<MouseWheel>"))

    # -- pestaña Hoy --
    def _crear_hoy(self, marco):
        # Banner de recordatorio: oculto hasta que suene uno; entra deslizándose
        # desde arriba dentro de un marco cuya altura se anima. Clic lo cierra.
        self.banner_marco = tk.Frame(marco, bg=FONDO, height=1)
        self.banner = Caja(self.banner_marco, color=SOL, radio=12, pad=4)
        self.banner_lbl = tk.Label(self.banner.dentro, bg=SOL, fg=FONDO, anchor="w",
                                   justify="left", wraplength=360, cursor="hand2",
                                   font=("Segoe UI", 10, "bold"), padx=10, pady=4)
        self.banner_lbl.pack(fill="x")
        for w in (self.banner, self.banner.dentro, self.banner_lbl):
            w.bind("<Button-1>", lambda e: self._deslizar_banner(abrir=False))
        self._banner_f = 0.0
        self._cortar_banner = lambda terminar=False: None

        self.caja_hoy = Caja(marco, radio=16, pad=8, llenar=True)
        self.caja_hoy.pack(fill="both", expand=True)
        self.txt_hoy = tk.Text(self.caja_hoy.dentro, bg=FONDO_2, fg=BLANCO, relief="flat",
                               bd=0, highlightthickness=0, wrap="word",
                               font=("Segoe UI", 10), padx=8, pady=4, spacing1=2)
        self.txt_hoy.tag_config("titulo", foreground=SOL, font=("Segoe UI", 11, "bold"),
                                spacing1=4, spacing3=4)
        self.txt_hoy.pack(fill="both", expand=True)

    def _deslizar_banner(self, abrir):
        self._cortar_banner()
        self.banner_lbl.update_idletasks()
        alto = self.banner_lbl.winfo_reqheight() + 2 * self.banner.pad
        total = alto + 10  # el banner más el aire que lo separa del informe
        if abrir:
            self.banner_marco.pack(fill="x", before=self.caja_hoy)
        desde, hasta = self._banner_f, (1.0 if abrir else 0.0)

        def paso(e):
            self._banner_f = desde + (hasta - desde) * e
            h = max(1, round(total * self._banner_f))
            self.banner_marco.config(height=h)
            self.banner.place(x=0, y=h - total, relwidth=1, height=alto)

        self._cortar_banner = animar(self.root, 0.2, paso,
                                     None if abrir else self.banner_marco.pack_forget)

    # -- avisos de recordatorio --
    def _encolar_aviso(self, texto):
        self.cola.put(lambda: self.aviso(texto))

    def aviso(self, texto):
        self.banner_lbl.config(text=texto_aviso(texto) + "   ✕")
        self._deslizar_banner(abrir=True)
        self._chat("casper", texto_aviso(texto))
        self.mostrar()

    def cargar_hoy(self):
        self._escribir_hoy([("Cargando el informe de hoy…", "")])
        self.en_fondo(lambda: armar_hoy(casper.cmd_resumen(), casper.cmd_ver_tareas(),
                                        casper.cmd_ver_recordatorios(), casper.cmd_ver_notas()),
                      self._escribir_hoy)

    def _escribir_hoy(self, secciones):
        if isinstance(secciones, str):  # el hilo devolvió un error
            secciones = [("Error", secciones)]
        txt = self.txt_hoy
        txt.config(state="normal")
        txt.delete("1.0", "end")
        for titulo, cuerpo in secciones:
            txt.insert("end", titulo + "\n", "titulo")
            if cuerpo:
                txt.insert("end", cuerpo + "\n\n")
        txt.config(state="disabled")

    # -- pestaña Chat --
    def _crear_chat(self, marco):
        chips = tk.Frame(marco, bg=FONDO)
        chips.pack(fill="x", side="bottom", pady=(10, 0))
        for etiqueta, mensaje in (("clima", "clima bogota"), ("dólar", "dolar"),
                                  ("resumen", "resumen"), ("qué sabes de mí", "que sabes de mi")):
            Pildora(chips, etiqueta, lambda m=mensaje: self.enviar(m), FONDO_2, texto_color=SOL,
                    fuente=("Segoe UI", 9), padx=11, pady=4).pack(side="left", padx=(0, 6))
        fila = tk.Frame(marco, bg=FONDO)
        fila.pack(fill="x", side="bottom", pady=(10, 0))
        Pildora(fila, "Enviar", self.enviar, CEREZA).pack(side="right", padx=(8, 0))
        caja = Caja(fila, radio=99, pad=5)
        caja.pack(side="left", fill="x", expand=True)
        self.entrada = tk.Entry(caja.dentro, bg=FONDO_2, fg=BLANCO, insertbackground=BLANCO,
                                relief="flat", bd=0, highlightthickness=0, font=("Segoe UI", 11))
        self.entrada.pack(fill="x", padx=10, ipady=3)
        self.entrada.bind("<Return>", lambda e: self.enviar())
        self.lienzo_chat = tk.Canvas(marco, bg=FONDO, highlightthickness=0)
        self.lienzo_chat.pack(fill="both", expand=True)
        self.lienzo_chat.bind("<Configure>", lambda e: self._dibujar_chat())
        self._rueda(self.lienzo_chat)

    def _chat(self, quien, texto):
        self.mensajes.append((quien, texto))
        self._dibujar_chat()
        self.lienzo_chat.yview_moveto(1)

    def _dibujar_chat(self):
        # Redibuja todas las burbujas: así se reajustan si cambia el ancho.
        c = self.lienzo_chat
        c.delete("all")
        ancho, y = max(200, c.winfo_width()), 8
        px, py = BURBUJA_PAD
        for quien, texto in self.mensajes:
            der = quien == "tu"
            c.create_text(ancho - BURBUJA_MARGEN - 6 if der else BURBUJA_MARGEN + 6, y,
                          text="Tú" if der else "Casper", anchor="ne" if der else "nw",
                          fill=GRIS, font=("Segoe UI", 8, "bold"))
            y += 16
            t = c.create_text(0, 0, text=texto, width=ancho_max_texto(ancho), anchor="nw",
                              fill=BLANCO, font=("Segoe UI", 10))
            bx1, by1, bx2, by2 = c.bbox(t)
            x1, y1, x2, y2 = caja_burbuja(quien, ancho, bx2 - bx1, by2 - by1, y)
            c.coords(t, x1 + px, y1 + py)
            b = c.create_polygon(puntos_redondeados(x1, y1, x2, y2, 14),
                                 fill=TEAL if der else BURBUJA_CASPER, outline="")
            c.tag_lower(b, t)
            y = y2 + 14
        c.configure(scrollregion=(0, 0, ancho, y))

    def enviar(self, texto=None, hablar=False):
        texto = (texto if texto is not None else self.entrada.get()).strip()
        if not texto or self.ocupado:
            return
        self.entrada.delete(0, "end")
        self.tabs.select(1)
        self._chat("tu", texto)
        self.ocupado, self.estado = True, "pensando"
        self._turno = {"herramientas": [], "modelos": [], "desde": time.perf_counter()}
        self.en_fondo(lambda: responder(texto), lambda r: self._respuesta(texto, r, hablar))

    def _respuesta(self, pregunta, respuesta, hablar):
        # A veces, tras un error o una petición absurda (el modelo pone la
        # marca ⟨mirada⟩, que main ya quitó), Casper se queda mirando fijo
        # y ladea la cabeza antes de contestar. Raro a propósito (avatar.py).
        ahora = time.perf_counter()
        if self.avatar is not None and isinstance(respuesta, str) and avatar.mirada_toca(
                casper.ultimo_gesto["mirada"], avatar.es_error(respuesta), ahora,
                self._mirada["ultima"], random.random()):
            self._mirada.update(desde=ahora, ultima=ahora)

            def despues():
                self._mirada["desde"] = None
                self._mostrar_respuesta(pregunta, respuesta, hablar)
            self.root.after(int(avatar.MIRADA_TOTAL * 1000), despues)
            return
        self._mostrar_respuesta(pregunta, respuesta, hablar)

    def _mostrar_respuesta(self, pregunta, respuesta, hablar):
        self._turno["desde"] = None  # la forma del turno se queda un momento y vuelve a CORE
        self.root.after(4000, self._volver_a_core)
        if respuesta == "salir":  # en la cara, "salir" esconde la ventana
            respuesta = "Hasta luego. Sigo en la bandeja."
            self.root.after(800, self.root.withdraw)
        if respuesta:
            self._chat("casper", respuesta)
            # Igual que la CLI: cada turno queda en la memoria del cerebro.
            memoria.guardar_turno("usuario", pregunta)
            memoria.guardar_turno("casper", respuesta)
        self.cargar_memoria()  # "recuerda que..." u "olvida" cambian la lista
        if hablar and respuesta:
            self.estado = "hablando"
            self.en_fondo(lambda: casper.hablar(respuesta), lambda _: self._listo())
        else:
            self._listo()

    def _listo(self):
        self.ocupado, self.estado = False, "reposo"

    # -- voz --
    def voz(self):
        if self.ocupado:
            return
        self.ocupado, self.estado = True, "escuchando"
        self.en_fondo(casper.escuchar, self._escuchado)

    def _escuchado(self, resultado):
        texto, error = resultado if isinstance(resultado, tuple) else (None, resultado)
        self._listo()
        if error:
            self.tabs.select(1)
            self._chat("casper", error)
        else:
            self.enviar(texto, hablar=True)

    # -- pestaña Memoria --
    def _crear_memoria(self, marco):
        self.busqueda = tk.StringVar()
        self.busqueda.trace_add("write", lambda *a: self.cargar_memoria())
        tk.Label(marco, text="Buscar", bg=FONDO, fg=GRIS,
                 font=("Segoe UI", 9)).pack(anchor="w", padx=4, pady=(2, 4))
        caja = Caja(marco, radio=99, pad=5)
        caja.pack(fill="x", pady=(0, 10))
        tk.Entry(caja.dentro, textvariable=self.busqueda, bg=FONDO_2, fg=BLANCO,
                 insertbackground=BLANCO, relief="flat", bd=0, highlightthickness=0,
                 font=("Segoe UI", 11)).pack(fill="x", padx=10, ipady=3)
        # Lista con scroll: un Frame dentro de un Canvas con Scrollbar.
        cont = tk.Frame(marco, bg=FONDO)
        cont.pack(fill="both", expand=True)
        lienzo = self.lienzo_mem = tk.Canvas(cont, bg=FONDO, highlightthickness=0)
        barra = ttk.Scrollbar(cont, orient="vertical", command=lienzo.yview)
        lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y", padx=(6, 0))
        lienzo.pack(side="left", fill="both", expand=True)
        self.lista_mem = tk.Frame(lienzo, bg=FONDO)
        ventana = lienzo.create_window((0, 0), window=self.lista_mem, anchor="nw")
        self.lista_mem.bind("<Configure>",
                            lambda e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))
        self._rueda(lienzo)

    def cargar_memoria(self):
        for w in self.lista_mem.winfo_children():
            w.destroy()
        hechos = filtrar_hechos(memoria.listar_hechos(), self.busqueda.get())
        if not hechos:
            tk.Label(self.lista_mem, text="Nada por aquí. En el chat: recuerda que …",
                     bg=FONDO, fg=GRIS, font=("Segoe UI", 10)).pack(anchor="w", padx=4)
        for pos, texto in hechos:
            fila = Caja(self.lista_mem, radio=12, pad=6)
            fila.pack(fill="x", pady=3)
            Pildora(fila.dentro, "olvidar", lambda p=pos: self.olvidar(p),
                    _mezclar(FONDO_2, CEREZA, 0.15), texto_color=CEREZA, fondo=FONDO_2,
                    fuente=("Segoe UI", 9), padx=10, pady=3).pack(side="right", padx=(6, 2))
            tk.Label(fila.dentro, text=texto, bg=FONDO_2, fg=BLANCO, anchor="w", justify="left",
                     wraplength=290, font=("Segoe UI", 10)).pack(side="left", padx=6, pady=2)

    def olvidar(self, posicion):
        memoria.borrar_hecho(posicion)
        self.cargar_memoria()

    # -- pie --
    def toggle_cerebro(self):
        nuevo = alternar_proveedor()
        try:
            guardar_proveedor(nuevo)
        except OSError:
            pass  # sin disco no se recuerda, pero el cambio en caliente sí vale
        self.lbl_cerebro.config(text=etiqueta_proveedor(nuevo))

    # -- acciones del tray (llegan desde el hilo de pystray, van por la cola) --
    def alternar_ventana(self):
        if self.root.state() == "withdrawn":
            self.mostrar()
        else:
            self.root.withdraw()

    def mostrar(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def informe(self):
        self.mostrar()
        self.tabs.select(0)
        self.cargar_hoy()


def iniciar():
    import pystray
    cara = Cara()
    # Los recordatorios guardados vuelven a programarse, igual que en la CLI.
    casper._reprogramar_recordatorios()

    def accion(metodo):
        return lambda icon, item: cara.cola.put(metodo)

    def salir(icon, item):
        icon.stop()
        cara.cola.put(cara.root.quit)  # sale del mainloop; se destruye abajo

    icono = pystray.Icon("casper", crear_icono(), "Casper", pystray.Menu(
        # default=True: el clic izquierdo sobre el icono abre/cierra la ventana.
        pystray.MenuItem("Abrir", accion(cara.alternar_ventana), default=True),
        pystray.MenuItem("Informe", accion(cara.informe)),
        pystray.MenuItem("Salir", salir),
    ))
    icono.run_detached()
    cara.root.mainloop()
    icono.stop()
    cara.root.destroy()


if __name__ == "__main__":
    iniciar()
