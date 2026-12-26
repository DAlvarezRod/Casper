# Cara de Casper — CASPER // OBSIDIAN («Intelligence has a face»).
#
# Es una capa ENCIMA de Casper, no un segundo Casper: cada mensaje pasa por
# el mismo dispatcher de la CLI (main.process_message), la memoria es
# memoria.py y la voz es voz.py. Aquí solo vive lo visual.
#
# Arriba: lógica pura (saludo, parpadeo, burbujas, búsqueda de memoria,
# memoria relevante), testeable sin abrir ventanas (tests/test_cara.py).
# Abajo: la ventana tkinter, el modo compacto y el icono de pystray.
# Colores, fuentes y tiempos salen de diseno.py; el rostro, de avatar.py.
#
# Lo que tkinter no puede hacer de verdad (3D, reflejos dinámicos, alfa por
# widget, blur de fondo) se aproxima con capas de imagen (avatar.py) y se
# dice: el rostro es una lámina 2D animada, no un modelo 3D.
#
# Ejecutar desde la raíz del repo: .venv\Scripts\python.exe -m src.cara
import contextlib
import math
import os
import queue
import random
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
import traceback
from collections import deque
from datetime import date, datetime

# Los módulos de Casper se importan entre sí por nombre corto
# ("from voz import ..."), así que src/ tiene que estar en el path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
if __name__ == "__main__":
    # Fase 11: el arranque con Windows no fija la carpeta; las rutas de datos son relativas a la raíz.
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agente  # noqa: E402
import avatar  # noqa: E402
import cerebro  # noqa: E402
import diseno as d  # noqa: E402
import eventos  # noqa: E402
import juicio  # noqa: E402
import main as casper  # noqa: E402  (carga el .env al importarse)
import memoria  # noqa: E402
import ojos  # noqa: E402
import preferencias  # noqa: E402
import prueba_micro  # noqa: E402
import siempre  # noqa: E402
import silbido  # noqa: E402
import vivo  # noqa: E402
import voz  # noqa: E402


# Fallos de los bucles de la ventana, con su traceback: con pythonw no se ven en ningún otro sitio.
FALLOS = os.path.join(tempfile.gettempdir(), "casper_fallos.log")


# --- Lógica pura ---

def nombre_corto():
    # "David Esteban Álvarez Rodriguez" -> "David".
    return casper.USUARIO["nombre"].split()[0]


def saludo(hora, nombre):
    # Mismas franjas que el resumen de la CLI.
    return f"{casper.saludo_hora(hora)}, {nombre}"


def forma_con_vivo(automatica, hay_sesion):
    # Fase 23: mientras observa en vivo, la forma de reposo es ENCUBIERTO (la
    # de investigar); si el turno pide otra (INDUSTRIAL, SINTÉTICO), manda esa.
    return "encubierto" if hay_sesion and automatica == "core" else automatica


def ver_flotante(pantalla_en_vivo, ventana_al_frente, mini_abierto):
    # Ronda 2: el avatar flotante es la presencia visible de Casper mientras
    # mira la pantalla y David está en otra app. Con la ventana delante no
    # hace falta, y el MINI ya es esa presencia. Al parar la sesión, fuera.
    return pantalla_en_vivo and not ventana_al_frente and not mini_abierto


def texto_indicador(nombre, en_vivo, transcurrido):
    # «CAM ● 03:12» durante una sesión en vivo: David siempre sabe que mira y desde cuándo.
    return f"{nombre} ● {transcurrido}" if en_vivo else nombre


ARRANQUE_MICRO_MAX = 5.0  # s en LISTENING sin que el micro llegue a abrirse: algo se colgó


def escucha_colgada(estado, micro_abierto, desde, ahora):
    # Fase 11 (bug del 18 dic): LISTENING solo puede mostrarse con el micro abierto de verdad.
    return estado == "escuchando" and not micro_abierto and ahora - desde > ARRANQUE_MICRO_MAX


def recuerdo_de_sesion(episodio, hoy):
    # Fase 16: «Ayer dejamos el parser a medio escribir.» bajo el saludo,
    # solo si hay un episodio real detrás. episodio: memoria.ultimo_episodio(),
    # (fecha, resumen, temas, cierre) o None. Más de dos semanas: no se menciona.
    if not episodio:
        return ""
    fecha, _, temas, cierre = episodio
    f = date.fromisoformat(fecha)
    dias = (hoy - f).days
    if not 1 <= dias <= 14:
        return ""
    cuando = ("Ayer" if dias == 1 else f"El {memoria.DIAS[f.weekday()]}" if dias < 7
              else f"El {f.day} de {memoria.MESES[f.month - 1]}")
    if cierre:
        return f"{cuando} {cierre[0].lower()}{cierre[1:].rstrip('.')}."
    temas = [t for t in temas.split(", ") if t][:2]
    return f"{cuando} hablamos de {' y '.join(temas)}." if temas else ""


def responder(mensaje):
    # Única entrada al cerebro desde la cara: el mismo camino que la CLI.
    return casper.process_message(casper.normalize_text(mensaje))


def texto_aviso(texto):
    return f"⏰ Recordatorio: {texto}"


PARPADEO_CADA = 4.0   # segundos entre parpadeos
PARPADEO_DURA = 0.2   # segundos que dura un parpadeo (cerrar + abrir)


def suavizar(x):
    # Easing cúbico de entrada y salida: acelera y frena. x fuera de [0, 1] se recorta.
    x = min(1.0, max(0.0, x))
    return 4 * x ** 3 if x < 0.5 else 1 - (-2 * x + 2) ** 3 / 2


def apertura_ojos(t):
    # 1 = abiertos, 0 = cerrados; el parpadeo cierra y abre con un seno.
    x = t % PARPADEO_CADA
    return 1.0 if x >= PARPADEO_DURA else 1 - math.sin(math.pi * x / PARPADEO_DURA)


def ojos_abiertos(t):
    return apertura_ojos(t) > 0.5


def flotacion(t, amplitud=3.0, periodo=5.0):
    # Px que sube y baja el rostro: flota, no rebota.
    return amplitud * math.sin(2 * math.pi * t / periodo)


BURBUJA_PAD = (14, 10)  # relleno horizontal y vertical dentro del mensaje
BURBUJA_MARGEN = 16     # distancia al borde del chat
BURBUJA_MAX = 0.72      # fracción del ancho del chat que puede ocupar un mensaje


def ancho_max_texto(ancho_chat):
    return max(60, int(ancho_chat * BURBUJA_MAX) - 2 * BURBUJA_PAD[0])


def caja_burbuja(quien, ancho_chat, ancho_texto, alto_texto, y):
    # (x1, y1, x2, y2): los de David a la derecha, los de Casper a la izquierda.
    w = ancho_texto + 2 * BURBUJA_PAD[0]
    h = alto_texto + 2 * BURBUJA_PAD[1]
    x1 = ancho_chat - BURBUJA_MARGEN - w if quien == "tu" else BURBUJA_MARGEN
    return (x1, y, x1 + w, y + h)


def armar_hoy(resumen, tareas, recordatorios, notas):
    # Secciones de la vista Tareas: [(título, texto)].
    return [
        ("Resumen", resumen),
        ("Tareas", tareas),
        ("Recordatorios", recordatorios),
        ("Notas", notas),
    ]


def filtrar_hechos(hechos, consulta):
    # hechos: [(id, texto)] de memoria.listar_hechos().
    # Devuelve [(posición, texto)]: posición 1-based en la lista COMPLETA,
    # que es lo que espera memoria.borrar_hecho aunque haya filtro.
    q = casper.normalize_text(consulta)
    return [(i + 1, texto) for i, (_, texto) in enumerate(hechos)
            if q in casper.normalize_text(texto)]


_VACIAS = {"que", "de", "la", "el", "los", "las", "un", "una", "y", "en", "mi", "me", "por",
           "para", "con", "del", "al", "es", "lo", "se", "como", "cual", "tu", "te"}


def memoria_relevante(hechos, mensaje, maximo=5):
    # Hechos de la memoria que comparten alguna palabra con el mensaje (sin
    # acentos ni palabras vacías). Solo lo que hay: nada inventado.
    palabras = {p for p in casper.normalize_text(mensaje).split() if len(p) > 2 and p not in _VACIAS}
    if not palabras:
        return []
    return [texto for _, texto in hechos
            if palabras & set(casper.normalize_text(texto).split())][:maximo]


# Secciones de la barra lateral. Las que aún no existen en Casper se
# muestran apagadas y marcadas: nada de pantallas falsas.
SECCIONES = [
    ("inicio", "◉", "Inicio", True),
    ("conversaciones", "≡", "Conversaciones", True),
    ("memoria", "◇", "Memoria", True),
    ("tareas", "☐", "Tareas", True),
    ("proyectos", "▦", "Proyectos", False),
    ("automatizaciones", "↻", "Automatizaciones", False),
    ("sistema", "▣", "Sistema", True),
    ("configuracion", "⚙", "Configuración", True),
]

VOCES = [  # (etiqueta, voz de edge-tts o None = solo la de Windows)
    ("Álvaro · España (grave)", "es-ES-AlvaroNeural"),
    ("Jorge · México", "es-MX-JorgeNeural"),
    ("Gonzalo · Colombia", "es-CO-GonzaloNeural"),
    ("Tomás · Argentina", "es-AR-TomasNeural"),
    ("Solo voz de Windows (local)", None),
]


def _mezclar(c1, c2, f):
    # Interpola dos colores "#RRGGBB"; f=0 da c1, f=1 da c2.
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))


def crear_icono(tam=64):
    # El rostro CORE, sobre fondo transparente, para la bandeja.
    from PIL import Image
    cara_ = Image.open(os.path.join(avatar.CARPETA, "casper-core.png")).convert("RGB")
    cara_ = cara_.resize((tam, tam), Image.LANCZOS)
    img = cara_.convert("RGBA")
    img.putalpha(cara_.convert("L").point(lambda v: 255 if v > 18 else 0))
    return img


def activar_dpi():
    # Pendiente de la Fase 9: sin esto, a escala >100 % Windows estira la
    # ventana como un mapa de bits (borrosa y más grande). Con el proceso
    # DPI-aware se pinta a píxel real, y tk scaling se fija en 96 ppp
    # (Cara.__init__) para que todo mida lo mismo que al 100 %.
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


# --- GUI ---

def animar(widget, dur, paso, fin=None):
    # Llama paso(e) con e suavizado de 0 a 1 durante dur segundos (~60 fps).
    # Devuelve cortar(terminar=False): para la animación; con terminar=True
    # salta antes al estado final.
    t0, vivo = time.perf_counter(), [True]

    def cuadro():
        if not vivo[0]:
            return
        x = min(1.0, (time.perf_counter() - t0) / dur) if dur > 0 else 1.0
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


class Boton(tk.Label):
    # Botón brutalista: rectángulo recto con borde de 1 px, sin redondeos.
    # El borde y el texto se encienden al pasar por encima.
    def __init__(self, padre, texto, comando, fuente, fondo=d.CARBON, color=d.PLATA,
                 activo=d.BLANCO, borde=d.METAL, padx=12, pady=5):
        super().__init__(padre, text=texto, bg=fondo, fg=color, font=fuente, padx=padx, pady=pady,
                         cursor="hand2", highlightthickness=1, highlightbackground=borde,
                         highlightcolor=borde)
        self.color, self.activo = color, activo
        self.bind("<Enter>", lambda e: self.config(fg=self.activo, highlightbackground=d.ACERO))
        self.bind("<Leave>", lambda e: self.config(fg=self.color, highlightbackground=borde))
        self.bind("<Button-1>", lambda e: comando())


class Cara:
    _por_silbido = False  # Fase 11: la escucha en curso la despertó un silbido

    def __init__(self):
        self.prefs = preferencias.cargar()
        self.cola = queue.Queue()  # trabajo para el hilo de tkinter
        self._fallos_vistos = set()
        self.ocupado = False
        self.t0 = time.perf_counter()
        self.mensajes = []  # [(quien, texto)] del chat, para redibujar
        self.registro = deque(maxlen=200)  # acciones reales de la sesión (panel derecho)
        self.ultimo_mensaje = ""
        # Estado del avatar (avatar.siguiente_estado) y forma.
        self.estado, self._estado_desde = "reposo", time.perf_counter()
        self.forma = self._forma_previa = "core"
        self._forma_auto = "core"
        self._cambio_forma = time.perf_counter()
        self._turno = {"herramientas": [], "modelos": [], "desde": None}
        self._mirada = {"desde": None, "ultima": None}
        self._pulso = (0.0, 0.0)          # (instante, duración) de la palabra que suena
        self._niveles = deque([0.0] * 40, maxlen=40)  # micrófono, para las ondas
        self._actividad = time.perf_counter()  # para dormirse tras 5 min
        self._arranque = time.perf_counter()
        self._vista = None
        self.conversando = False   # ¿ya empezó el chat? (el avatar sube y se reduce)
        self.modo_voz = False
        self._sesion_voz = 0       # cada escucha tiene su número: lo que llega tarde no cuenta
        self._medidor = False      # Fase 11: medidor de micrófono encendido
        self.compacto = None       # la ventana flotante, si está abierta
        self._privado = None       # CASPER_LLM previo mientras «solo local» está activo
        self._fotos = {}           # PhotoImage vivos por lienzo
        self._avatares = {}        # avatar.Avatar por alto

        d.cargar_fuentes()  # antes de crear Tk: así las familias ya existen
        activar_dpi()
        self.root = root = tk.Tk()
        root.tk.call("tk", "scaling", 96 / 72)  # todo mide como al 100 % (ver activar_dpi)
        familias = set(tkfont.families(root))
        self.F = lambda rol, tam, peso="normal": d.fuente(rol, tam, peso, familias)
        root.title("CASPER // OBSIDIAN")
        root.geometry("1120x740")
        root.minsize(820, 560)
        root.configure(bg=d.NEGRO)
        # Cerrar la ventana solo la esconde: Casper sigue en el tray.
        root.protocol("WM_DELETE_WINDOW", root.withdraw)
        root.attributes("-topmost", self.prefs["siempre_encima"])
        root.attributes("-fullscreen", self.prefs["pantalla_completa"])
        root.bind("<F11>", lambda e: self.alternar_pantalla_completa())
        root.bind("<Escape>", lambda e: self._salir_modo_voz())

        self._crear_barra_superior()
        cuerpo = tk.Frame(root, bg=d.NEGRO)
        cuerpo.pack(fill="both", expand=True)
        self._crear_lateral(cuerpo)
        self.panel_derecho = tk.Frame(cuerpo, bg=d.CARBON, width=d.PANEL_DERECHO)
        self.panel_derecho.pack_propagate(False)
        self._crear_panel_derecho()
        self.centro = tk.Frame(cuerpo, bg=d.NEGRO)
        self.centro.pack(side="left", fill="both", expand=True)
        self.vistas = {}
        self._crear_inicio()
        self._crear_conversaciones()
        self._crear_memoria()
        self._crear_tareas()
        self._crear_sistema()
        self._crear_configuracion()
        self.mostrar_vista("inicio")

        # Avatares precargados: cambiar de tamaño no da tirones.
        for alto in sorted(set(d.ALTO_AVATAR.values())):
            self._avatar(alto)
        # Los recordatorios suenan en el hilo del temporizador: el aviso
        # entra por la cola para tocar tkinter desde su propio hilo.
        # Fase 28: además, toast si Casper no está delante (con el horario silencioso).
        casper._AVISO_RECORDATORIO = lambda t: eventos.notificar(
            texto_aviso(t), al_cara=lambda _: self._encolar_aviso(t))
        eventos.al_avisar = lambda t: self.cola.put(lambda: self.aviso(t, crudo=True))
        self._frente = False  # lo refresca _pintar_vivo: el hilo de eventos no toca tkinter
        eventos.es_frontal = lambda: self._frente
        vivo.al_avisar = self._encolar_aviso  # Fase 23: alertas y cuota de la sesión en vivo
        # Cada paso del bucle agente llega desde el hilo del turno: por la cola.
        agente.al_paso = lambda h, m: self.cola.put(lambda: self._paso(h, m))
        self._tick()
        self._tick_lento()
        # Fase 16: al primer arranque del día, los días anteriores se resumen
        # en episodios (red: en otro hilo). Luego el saludo puede recordarlos.
        self._pintar_recuerdo()
        self.en_fondo(casper.consolidar_memoria, lambda r: self._pintar_recuerdo())
        self._registrar_atajo()
        # Fase 11: el silbido. Hilo propio; solo abre el micro con el interruptor encendido.
        silbido.cargar()
        threading.Thread(target=silbido.escuchar, daemon=True, name="casper-silbido",
                         args=(self._silbido_pausado,
                               lambda r: self.cola.put(lambda: self._silbido(r)),
                               lambda e: self.cola.put(lambda: self._anotar(f"silbido: {e}")))
                         ).start()

    def _pintar_recuerdo(self):
        hoy = date.today()
        self.lbl_recuerdo.config(text=recuerdo_de_sesion(memoria.ultimo_episodio(hoy), hoy))

    # -- hilos: tkinter solo se toca desde su propio hilo --
    def en_fondo(self, trabajo, al_terminar):
        # trabajo() corre en otro hilo (red, LLM, micrófono); al_terminar
        # recibe su resultado en el hilo de tkinter, vía la cola. Nunca se
        # bloquea el hilo de la ventana durante una inferencia.
        def correr():
            try:
                r = trabajo()
            except Exception as e:
                r = f"Error: {e}"
            self.cola.put(lambda: al_terminar(r))
        threading.Thread(target=correr, daemon=True).start()

    def _anotar(self, texto):
        self.registro.append(f"{datetime.now():%H:%M:%S}  {texto}")
        self._pintar_panel()

    # -- estados del avatar --
    def _evento(self, evento):
        nuevo = avatar.siguiente_estado(self.estado, evento)
        if nuevo != self.estado:
            self.estado, self._estado_desde = nuevo, time.perf_counter()
            self._pintar_panel()
        if evento not in ("inactivo", "expira", "sin_red", "red"):
            self._actividad = time.perf_counter()

    # -- formas de Casper --
    def _forma_del_turno(self):
        t = self._turno
        return avatar.forma_para(t["herramientas"], t["modelos"], time.perf_counter() - t["desde"])

    def _paso(self, herramientas, modelos):
        nuevas = herramientas[len(self._turno["herramientas"]):]
        self._turno.update(herramientas=herramientas, modelos=modelos)
        for h in nuevas:
            self._evento(avatar.evento_de_herramienta(h))
            self._anotar(f"herramienta  {h}")
        if modelos:
            self._modelo_activo(modelos[-1])
        if self._turno["desde"] is not None:
            self._forma_auto = self._forma_del_turno()

    def _poner_forma(self, forma):
        if forma != self.forma:
            self._forma_previa, self.forma = self.forma, forma
            self._cambio_forma = time.perf_counter()
            self._anotar(f"forma  {avatar.NOMBRES[forma]}")
            self._aplicar_forma_a_la_interfaz()

    def _volver_a_core(self):
        if not self.ocupado:
            self._forma_auto = "core"

    # -- bucles --
    def _protegido(self, paso, si_falla=None):
        # Un fallo al dibujar no puede cortar el bucle: sin él nadie vacía la cola y
        # Casper sigue vivo pero sordo (ni atajo, ni bandeja, ni panel lo despiertan).
        try:
            return paso()
        except Exception as e:
            fallo = f"{paso.__name__}: {type(e).__name__}: {e}"
            if fallo not in self._fallos_vistos:  # a 30 fps, cada fallo se anota una vez
                self._fallos_vistos.add(fallo)
                with contextlib.suppress(Exception):  # pythonw no tiene consola: va a un archivo
                    with open(FALLOS, "a", encoding="utf-8") as f:
                        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{traceback.format_exc()}\n")
                    self._anotar(f"error interno: {fallo}")
            return si_falla

    def _tick(self):
        espera = self._protegido(self._paso_de_dibujo, 1000 // d.FPS_REDUCIDO)
        self.root.after(espera, self._tick)

    def _tick_lento(self):
        self._protegido(self._cada_segundo)
        self.root.after(1000, self._tick_lento)

    def _paso_de_dibujo(self):
        # Vacía la cola, dibuja y devuelve los ms hasta el siguiente cuadro.
        inicio_tick = time.perf_counter()
        while not self.cola.empty():
            try:
                self.cola.get_nowait()()
            except Exception as e:
                # Un fallo en un trabajo encolado no puede parar el bucle: la cara se
                # quedaría congelada en su último estado (p. ej. LISTENING).
                self._anotar(f"error interno: {e}")
        ahora = time.perf_counter()
        if self.ocupado and self._turno["desde"] is not None:
            # Un turno que se alarga sin herramientas también cambia de forma.
            self._forma_auto = self._forma_del_turno()
        self._poner_forma(avatar.forma_visible(forma_con_vivo(self._forma_auto, bool(vivo.activas()))))
        if self.estado in avatar.TRANSITORIOS and \
                ahora - self._estado_desde > avatar.TRANSITORIOS[self.estado]:
            self._evento("expira")
        if self.estado == "reposo" and ahora - self._actividad > avatar.INACTIVIDAD:
            self._evento("inactivo")
        self._dibujar_avatares(ahora - self.t0)
        if self.ocupado:
            self._dibujar_escribiendo(ahora - self.t0)
        if self.prefs["animaciones_reducidas"] or self.estado in ("dormido", "desconectado"):
            fps = d.FPS_REDUCIDO
        else:
            fps = d.FPS_REPOSO if self.estado == "reposo" and not self.ocupado else d.FPS
        if self.vista_vivo.winfo_ismapped():
            fps = max(fps, vivo.fps_objetivo())  # Ronda 3: la vista en vivo marca el ritmo
        # El intervalo descuenta lo que tardó este tick (~5 ms): si no, 30 fps
        # pedidos daban 26 reales.
        gastado = (time.perf_counter() - inicio_tick) * 1000
        return max(1, int(1000 / fps - gastado))

    def _cada_segundo(self):
        # Una vez por segundo: reloj, red, indicadores de privacidad.
        ahora = datetime.now()
        self.lbl_saludo.config(text=saludo(ahora.hour, nombre_corto()))
        self.lbl_reloj.config(text=f"{casper.cmd_fecha().upper()}  ·  {ahora:%H:%M}")
        en_pausa = casper._agente_en_pausa()
        if en_pausa and self.estado == "reposo":
            self._evento("sin_red")
        elif not en_pausa and self.estado == "desconectado":
            self._evento("red")
        self._vigilar_escucha()
        if self.var_silbido.get() != silbido.estado["activo"]:
            self.var_silbido.set(silbido.estado["activo"])  # cambiado por comando
        self._pintar_barra()
        self._pintar_vivo()

    def _pintar_vivo(self):
        # Fase 23, una vez por segundo: indicador del MINI y del flotante,
        # avatar flotante (aparece/desaparece) y panel.
        activas = vivo.activas()
        estado = "  ".join(texto_indicador(vivo.INDICADOR[f], True, vivo.transcurrido(f))
                           for f in activas)
        if self.compacto is not None:
            self.compacto_vivo.config(text=estado)
        self._frente = self._al_frente()
        if ver_flotante(vivo.activa("pantalla"), self._frente, self.compacto is not None):
            self.abrir_flotante()
            self.flotante_vivo.config(text=texto_indicador(
                "PANT", True, vivo.transcurrido("pantalla")))
        else:
            self.cerrar_flotante()
        if activas or self._habia_vivo:
            self._pintar_panel()
        self._habia_vivo = bool(activas)

    def _pintar_vista_vivo(self):
        # Ronda 2, en cada cuadro de la cara: la vista en vivo ocupa la mayor
        # parte de la sección de chat (el rostro y la barra siguen arriba; el
        # chat se reduce debajo). Solo se redibuja con un fotograma nuevo.
        contenido = vivo.contenido_vista(self.prefs["vista_vivo"])
        if contenido is None:
            if self.vista_vivo.winfo_ismapped():
                self.vista_vivo.pack_forget()  # al parar, el chat vuelve a su sitio
                self._vista_imagen = None
            return
        fuente, imagen, marcas = contenido
        if not self.vista_vivo.winfo_ismapped():
            self._ir_al_chat()
            self.vista_vivo.pack(fill="x", padx=12, pady=(0, 6), before=self.lienzo_chat)
        # Ronda 3: solo se pinta si cambió el fotograma o los landmarks (que se
        # interpolan entre pasadas del modelo).
        if imagen is self._vista_imagen and marcas is self._vista_marcas:
            return
        from PIL import ImageTk
        ancho = max(160, self.centro.winfo_width() - 24)
        alto = max(120, int(self.vistas["inicio"].winfo_height() * 0.55))
        nueva = imagen is not self._vista_imagen
        self._vista_imagen, self._vista_marcas = imagen, marcas
        cuadro = vivo.dibujar_hud(fuente, imagen, marcas, (ancho, alto))
        foto = self._foto_vivo
        if foto is not None and (foto.width(), foto.height()) == cuadro.size:
            foto.paste(cuadro)  # reutilizar el PhotoImage: sin crear ni reconfigurar nada
        else:
            self._foto_vivo = ImageTk.PhotoImage(cuadro)
            self.vista_vivo.config(image=self._foto_vivo)  # referencia viva: si no, tk la borra
        if nueva:
            # Solo cuentan los fotogramas nuevos en pantalla, no los repintados
            # que solo mueven landmarks: el fps de la vista nunca supera al real.
            vivo.marcar_vista(fuente)

    def alternar_vista_vivo(self):
        self.prefs = preferencias.guardar(vista_vivo=not self.prefs["vista_vivo"])
        self.var_previa.set(self.prefs["vista_vivo"])

    # -- avatar flotante en sesión de pantalla (reutiliza el rostro del MINI) --
    def _al_frente(self):
        # ¿La ventana principal es la que David tiene delante?
        if self.root.state() != "normal":
            return False
        try:
            import ctypes
            u = ctypes.windll.user32
            return u.GetForegroundWindow() == u.GetParent(self.root.winfo_id())
        except Exception:
            return True  # sin forma de saberlo, no se superpone nada

    def abrir_flotante(self):
        if self.flotante is not None:
            return
        clave = d.TRANSPARENTE  # Windows lo vuelve transparente (si tkinter lo permite)
        top = self.flotante = tk.Toplevel(self.root, bg=clave)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        try:
            top.attributes("-transparentcolor", clave)
        except tk.TclError:
            top.config(bg=d.NEGRO, highlightthickness=1, highlightbackground=d.METAL)
            clave = d.NEGRO  # sin transparencia: ventana pequeña OBSIDIAN
        top.geometry(f"130x150+{self.root.winfo_screenwidth() - 170}"
                     f"+{self.root.winfo_screenheight() - 240}")
        self.flotante_lienzo = tk.Canvas(top, bg=clave, highlightthickness=0, height=118,
                                         cursor="hand2")
        self.flotante_lienzo.pack(fill="x")
        self.flotante_vivo = tk.Label(top, bg=clave, fg=d.ROJO_VIVO, font=self.F("indicador", 10))
        self.flotante_vivo.pack()
        top.update_idletasks()
        try:
            # No robar el foco: David sigue escribiendo en su app.
            import ctypes
            u, hwnd = ctypes.windll.user32, ctypes.windll.user32.GetParent(top.winfo_id())
            u.SetWindowLongW(hwnd, -20, u.GetWindowLongW(hwnd, -20) | 0x08000000 | 0x80)
        except Exception:
            pass
        arrastre = {}

        def agarrar(e):
            arrastre.update(dx=e.x_root - top.winfo_x(), dy=e.y_root - top.winfo_y(),
                            x=e.x_root, y=e.y_root)

        def mover(e):
            top.geometry(f"+{e.x_root - arrastre['dx']}+{e.y_root - arrastre['dy']}")

        def soltar(e):
            if abs(e.x_root - arrastre["x"]) + abs(e.y_root - arrastre["y"]) < 5:
                self._menu_flotante(e)  # un clic (no un arrastre)
        self.flotante_lienzo.bind("<ButtonPress-1>", agarrar)
        self.flotante_lienzo.bind("<B1-Motion>", mover)
        self.flotante_lienzo.bind("<ButtonRelease-1>", soltar)

    def _menu_flotante(self, evento):
        menu = tk.Menu(self.root, tearoff=0, bg=d.GRAFITO, fg=d.BLANCO, activebackground=d.METAL,
                       activeforeground=d.BLANCO, font=self.F("indicador", 11), bd=0)
        menu.add_command(label="ABRIR CASPER", command=self.mostrar)
        menu.add_command(label="DEJAR DE MIRAR LA PANTALLA",
                         command=lambda: self._chat("casper", vivo.parar(["pantalla"])))
        menu.tk_popup(evento.x_root, evento.y_root)

    def cerrar_flotante(self):
        if self.flotante is not None:
            self.flotante.destroy()
            self.flotante = None
            self._fotos.pop(self.flotante_lienzo, None)

    def _menu_vivo(self):
        # Botón VIVO: el mismo camino que pedirlo por texto o voz.
        menu = tk.Menu(self.root, tearoff=0, bg=d.GRAFITO, fg=d.BLANCO, activebackground=d.METAL,
                       activeforeground=d.BLANCO, font=self.F("indicador", 11), bd=0)
        for etiqueta, mensaje in (("CÁMARA EN VIVO", "mirame en vivo"),
                                  ("PANTALLA EN VIVO", "mira mi pantalla en vivo"),
                                  ("LAS DOS", "mira mi camara y mi pantalla en vivo")):
            menu.add_command(label=etiqueta, command=lambda m=mensaje: self.enviar(m))
        menu.add_separator()
        menu.add_command(label=("OCULTAR" if self.prefs["vista_vivo"] else "MOSTRAR") + " VISTA EN VIVO",
                         command=self.alternar_vista_vivo)
        if vivo.activas():
            menu.add_command(label="DEJAR DE MIRAR", command=lambda: self.enviar("deja de mirar"))
        menu.tk_popup(self.root.winfo_pointerx(), self.root.winfo_pointery())

    # -- barra superior --
    def _crear_barra_superior(self):
        barra = self.barra = tk.Frame(self.root, bg=d.CARBON, height=d.BARRA_SUPERIOR)
        barra.pack(fill="x", side="top")
        barra.pack_propagate(False)
        tk.Label(barra, text=d.titulo_espaciado("Casper"), bg=d.CARBON, fg=d.BLANCO,
                 font=self.F("titulo", 13, "bold")).pack(side="left", padx=(18, 6))
        tk.Label(barra, text="// OBSIDIAN", bg=d.CARBON, fg=d.ACERO,
                 font=self.F("tecnica", 8)).pack(side="left", padx=(0, 18))
        self.lbl_operativo = tk.Label(barra, bg=d.CARBON, fg=d.PLATA, font=self.F("indicador", 11),
                                      cursor="hand2")
        self.lbl_operativo.pack(side="left")
        self.lbl_operativo.bind("<Button-1>", lambda e: self.parar_todo())  # Fase 20: freno
        self.marca_actividad = tk.Frame(barra, bg=d.CARBON, width=6, height=6)
        self.marca_actividad.pack(side="left", padx=8)
        # Controles de ventana (de derecha a izquierda).
        # OCULTAR hace de X: a pantalla completa no hay barra de título de Windows.
        for texto, cmd in (("OCULTAR", self.root.withdraw), ("MINI", self.abrir_compacto),
                           ("FIJAR", self.alternar_encima),
                           ("CONTEXTO", self.alternar_panel)):
            Boton(barra, texto, cmd, self.F("indicador", 10), padx=8, pady=1).pack(
                side="right", padx=(0, 8), pady=9)
        tk.Frame(barra, bg=d.METAL, width=1).pack(side="right", fill="y", pady=10, padx=8)
        # Privacidad: se encienden (rojo) SOLO mientras están en uso; clic = detener.
        self.indicadores = {}
        for clave, texto in (("nube", "NUBE"), ("pantalla", "PANT"), ("camara", "CAM"),
                             ("mic", "MIC")):
            lbl = tk.Label(barra, text=texto, bg=d.CARBON, fg=d.ACERO, cursor="hand2",
                           font=self.F("indicador", 10), padx=6)
            lbl.pack(side="right")
            lbl.bind("<Button-1>", lambda e, c=clave: self.detener(c))
            self.indicadores[clave] = lbl
        tk.Frame(barra, bg=d.METAL, width=1).pack(side="right", fill="y", pady=10, padx=8)
        self.lbl_conexion = tk.Label(barra, bg=d.CARBON, fg=d.PLATA, font=self.F("indicador", 10))
        self.lbl_conexion.pack(side="right", padx=(0, 6))
        self.lbl_modelo = tk.Label(barra, bg=d.CARBON, fg=d.PLATA, font=self.F("tecnica", 9))
        self.lbl_modelo.pack(side="right", padx=6)
        # Acento rojo de INDUSTRIAL: una línea fina bajo la barra.
        self.linea_forma = tk.Frame(self.root, bg=d.METAL, height=1)
        self.linea_forma.pack(fill="x", side="top")
        self._modelo = None
        self._modelo_activo(next(iter(agente.ultimo_turno["modelos"][-1:]), None))

    def _modelo_activo(self, modelo):
        # Indicador, no selector: Casper elige el modelo (agente.elegir_cerebro).
        self._modelo = modelo
        if modelo:
            local = not any(k in modelo.lower() for k in ("gemini", "nemotron"))
            texto, conexion = agente.nombre_modelo(modelo), "LOCAL" if local else "NUBE"
        else:
            texto, conexion = "elige según la tarea", "—"
        self.lbl_modelo.config(text=f"MODELO  {texto}")
        self.lbl_conexion.config(text=conexion)

    def _pintar_barra(self):
        en_pausa = casper._agente_en_pausa()
        partes = ["SIN RED · RESPONDE EL DESPACHADOR" if en_pausa else "EN LÍNEA",
                  avatar.NOMBRES[self.forma] + (" (MANUAL)" if avatar.forma_manual["forma"] else ""),
                  avatar.ETIQUETAS[self.estado]]
        self.lbl_operativo.config(text="  ·  ".join(partes),
                                  fg=d.ROJO_VIVO if self.estado in ("alerta", "error") else d.PLATA)
        en_uso = {"mic": voz.micro["abierto"],
                  "camara": ojos.en_uso["camara"], "pantalla": ojos.en_uso["pantalla"],
                  "nube": cerebro.en_nube["n"] > 0 or voz.hablando["motor"] == "neural"}
        bloqueado = {"mic": False, "camara": ojos.bloqueado["camara"],
                     "pantalla": ojos.bloqueado["pantalla"], "nube": self._privado is not None}
        nombres = {"mic": "MIC", "camara": "CAM", "pantalla": "PANT", "nube": "NUBE"}
        for clave, lbl in self.indicadores.items():
            en_vivo = clave in vivo.FUENTES and vivo.activa(clave)
            if bloqueado[clave] and not en_vivo:
                lbl.config(text=nombres[clave] + " ⊘", fg=d.PLATA)
            else:
                lbl.config(text=texto_indicador(nombres[clave], en_vivo, vivo.transcurrido(clave)
                                                if en_vivo else ""),
                           fg=d.ROJO_VIVO if en_uso[clave] or en_vivo else d.ACERO)
        activo = self.ocupado or self.estado == "escuchando"
        self.marca_actividad.config(bg=(d.ROJO_VIVO if self.forma == "industrial" else d.BLANCO)
                                    if activo and int(time.perf_counter() * 2) % 2 else d.CARBON)

    def parar_todo(self):
        # Kill switch (Fase 20). Con un turno en curso, el bucle se frena en
        # el siguiente paso y ese turno responde qué alcanzó a hacer; sin
        # turno, Casper lo cuenta ya (y cancela un sí/no pendiente).
        informe = juicio.parar()
        self._anotar("freno: David pidió parar")
        if not self.ocupado:
            self._chat("casper", informe)
            self._listo()
        self._pintar_barra()

    def detener(self, clave):
        # Los indicadores de privacidad se pueden detener desde la barra.
        if clave == "mic" and silbido.estado["activo"] and not self.ocupado:
            # Fase 11: MIC encendido por el silbido: el clic lo apaga (y queda apagado).
            silbido.encender(False)
            self.var_silbido.set(False)
            self._anotar("escucha del silbido apagada por David (MIC)")
        elif clave == "mic":
            voz.detener.set()
            self._anotar("micrófono detenido por David")
        elif clave in ("camara", "pantalla") and vivo.activa(clave):
            # Fase 23: con una sesión en vivo, el clic la para al instante, sin preguntar.
            self._chat("casper", vivo.parar([clave]))
            self._anotar(f"{clave} en vivo detenida por David")
        elif clave in ("camara", "pantalla"):
            ojos.bloqueado[clave] = not ojos.bloqueado[clave]
            self._anotar(f"{clave} {'bloqueada' if ojos.bloqueado[clave] else 'desbloqueada'}")
        elif clave == "nube":
            # «Solo local»: el cerebro pasa a Ollama y la voz a la de Windows
            # hasta que David lo vuelva a pulsar. Es un interruptor de
            # privacidad, no un selector de modelo.
            if self._privado is None:
                self._privado = os.environ.get("CASPER_LLM", "")
                os.environ["CASPER_LLM"] = "ollama"
                self._anotar("solo local: nada sale a la nube")
            else:
                if self._privado:
                    os.environ["CASPER_LLM"] = self._privado
                else:
                    os.environ.pop("CASPER_LLM", None)
                self._privado = None
                self._anotar("nube permitida de nuevo")
        self._pintar_barra()

    # -- barra lateral --
    def _crear_lateral(self, padre):
        lat = self.lateral = tk.Frame(padre, bg=d.CARBON, width=d.LATERAL_ABIERTO)
        lat.pack(side="left", fill="y")
        lat.pack_propagate(False)
        self._lateral_abierto = True
        self.btn_lateral = Boton(lat, "«", self.alternar_lateral, self.F("indicador", 12),
                                 padx=8, pady=0, borde=d.CARBON)
        self.btn_lateral.pack(anchor="e", padx=8, pady=(10, 14))
        self.items_lateral = {}
        for clave, icono, nombre, existe in SECCIONES:
            fila = tk.Frame(lat, bg=d.CARBON, cursor="hand2" if existe else "arrow")
            fila.pack(fill="x", pady=1)
            marca = tk.Frame(fila, bg=d.CARBON, width=2)
            marca.pack(side="left", fill="y")
            ico = tk.Label(fila, text=icono, bg=d.CARBON, fg=d.PLATA if existe else d.METAL,
                           font=self.F("indicador", 13), width=3)
            ico.pack(side="left", padx=(10, 0), pady=6)
            txt = tk.Label(fila, text=nombre if existe else f"{nombre}\naún no existe",
                           bg=d.CARBON, fg=d.PLATA if existe else d.ACERO, anchor="w",
                           justify="left", font=self.F("texto", 10 if existe else 8))
            txt.pack(side="left", fill="x")
            if existe:
                for w in (fila, ico, txt):
                    w.bind("<Button-1>", lambda e, c=clave: self.mostrar_vista(c))
            self.items_lateral[clave] = (marca, ico, txt, existe)

    def alternar_lateral(self):
        desde = self.lateral.winfo_width()
        hasta = d.LATERAL_CERRADO if self._lateral_abierto else d.LATERAL_ABIERTO
        self._lateral_abierto = not self._lateral_abierto
        self.btn_lateral.config(text="«" if self._lateral_abierto else "»")
        for marca, ico, txt, existe in self.items_lateral.values():
            (txt.pack(side="left", fill="x") if self._lateral_abierto else txt.pack_forget())
        animar(self.root, 0 if self.prefs["animaciones_reducidas"] else d.MEDIA,
               lambda e: self.lateral.config(width=round(desde + (hasta - desde) * e)))

    def mostrar_vista(self, clave):
        if clave == self._vista:
            return
        if self._vista:
            self.vistas[self._vista].pack_forget()
        self._vista = clave
        self.vistas[clave].pack(fill="both", expand=True)
        for c, (marca, ico, txt, existe) in self.items_lateral.items():
            activa = c == clave
            marca.config(bg=d.BLANCO if activa else d.CARBON)
            if existe:
                txt.config(fg=d.BLANCO if activa else d.PLATA)
                ico.config(fg=d.BLANCO if activa else d.PLATA)
        {"memoria": self.cargar_memoria, "tareas": self.cargar_hoy,
         "conversaciones": self.cargar_conversaciones, "sistema": self.cargar_sistema}.get(
            clave, lambda: None)()

    # -- vista Inicio: el avatar manda --
    def _crear_inicio(self):
        v = self.vistas["inicio"] = tk.Frame(self.centro, bg=d.NEGRO)
        self.lienzo_avatar = tk.Canvas(v, bg=d.NEGRO, highlightthickness=0,
                                       height=d.ALTO_AVATAR["inicio"] + 40)
        self.lienzo_avatar.pack(fill="x", pady=(26, 0))
        self.lienzo_avatar.bind("<Button-1>", lambda e: self._menu_formas(e))
        self.lbl_saludo = tk.Label(v, bg=d.NEGRO, fg=d.BLANCO, font=self.F("titulo", 24))
        self.lbl_saludo.pack()
        self.lbl_recuerdo = tk.Label(v, bg=d.NEGRO, fg=d.PLATA, font=self.F("texto", 11))
        self.lbl_recuerdo.pack()
        self.lbl_reloj = tk.Label(v, bg=d.NEGRO, fg=d.PLATA, font=self.F("indicador", 12))
        self.lbl_reloj.pack(pady=(2, 0))
        self.lbl_estado = tk.Label(v, bg=d.NEGRO, fg=d.ACERO, font=self.F("tecnica", 9),
                                   cursor="hand2")
        self.lbl_estado.pack(pady=(2, 14))
        self.lbl_estado.bind("<Button-1>", lambda e: self.parar_todo())  # Fase 20: freno
        # Fase 23 (ronda 2): la vista en vivo del chat, con el HUD de landmarks.
        # Se coloca entre el rostro y el chat solo durante la sesión; un clic la oculta.
        self.vista_vivo = tk.Label(v, bg=d.NEGRO, highlightthickness=1,
                                   highlightbackground=d.ROJO_VIVO, cursor="hand2")
        self.vista_vivo.bind("<Button-1>", lambda e: self.alternar_vista_vivo())
        self._foto_vivo, self._vista_imagen, self._habia_vivo = None, None, False
        self._vista_marcas = None
        self.flotante = None
        # Aviso de recordatorio: aparece aquí (y en el compacto) cuando suena.
        self.aviso_lbl = tk.Label(v, bg=d.GRAFITO, fg=d.BLANCO, font=self.F("texto", 10),
                                  padx=14, pady=8, cursor="hand2", anchor="w")
        self.aviso_lbl.bind("<Button-1>", lambda e: self.aviso_lbl.pack_forget())
        self.accesos = tk.Frame(v, bg=d.NEGRO)
        self.accesos.pack(pady=(0, 10))
        for etiqueta, mensaje in (("RESUMEN DEL DÍA", "resumen"), ("CLIMA", "clima bogota"),
                                  ("MIS TAREAS", "ver tareas"), ("QUÉ SABES DE MÍ", "que sabes de mi")):
            Boton(self.accesos, etiqueta, lambda m=mensaje: self.enviar(m),
                  self.F("indicador", 10), fondo=d.NEGRO).pack(side="left", padx=4)
        # Entrada (abajo) y conversación (en medio; aparece al empezar).
        fila = tk.Frame(v, bg=d.NEGRO)
        fila.pack(fill="x", side="bottom", padx=28, pady=(8, 20))
        for texto, cmd in (("ENVIAR", self.enviar), ("VIVO", self._menu_vivo),
                           ("PANT", lambda: self.enviar("que hay en mi pantalla")),
                           ("CAM", lambda: self.enviar("que ves en la camara")), ("MIC", self.voz)):
            Boton(fila, texto, cmd, self.F("indicador", 10), fondo=d.NEGRO,
                  color=d.BLANCO if texto in ("ENVIAR", "MIC") else
                  d.ROJO_VIVO if texto == "VIVO" else d.PLATA).pack(
                side="right", padx=(6, 0))
        marco = tk.Frame(fila, bg=d.GRAFITO, highlightthickness=1, highlightbackground=d.METAL,
                         highlightcolor=d.ACERO)
        marco.pack(side="left", fill="x", expand=True)
        self.entrada = tk.Entry(marco, bg=d.GRAFITO, fg=d.BLANCO, insertbackground=d.BLANCO,
                                relief="flat", bd=0, highlightthickness=0, font=self.F("texto", 11))
        self.entrada.pack(fill="x", padx=12, ipady=7)
        self.entrada.bind("<Return>", lambda e: self.enviar())
        self.entrada.bind("<Key>", lambda e: self._salir_modo_voz())
        self.lienzo_chat = tk.Canvas(v, bg=d.NEGRO, highlightthickness=0)
        self.lienzo_chat.bind("<Configure>", lambda e: self._dibujar_chat())
        self._rueda(self.lienzo_chat)

    def _alto_avatar(self):
        if self.modo_voz:
            return d.ALTO_AVATAR["voz"]
        return d.ALTO_AVATAR["chat" if self.conversando else "inicio"]

    def _ir_al_chat(self):
        # Al empezar a conversar, el avatar se reduce y sube con suavidad;
        # sigue presente encima de la conversación.
        self.mostrar_vista("inicio")
        if self.conversando:
            return
        self.conversando = True
        self.accesos.pack_forget()
        self.lbl_reloj.pack_forget()
        self.lienzo_chat.pack(fill="both", expand=True, padx=12)
        self._animar_alto_avatar()

    def _animar_alto_avatar(self):
        desde = self.lienzo_avatar.winfo_height()
        hasta = self._alto_avatar() + 40

        def paso(e):
            self.lienzo_avatar.config(height=round(desde + (hasta - desde) * e))
        animar(self.root, 0 if self.prefs["animaciones_reducidas"] else d.LENTA, paso)

    def _menu_formas(self, evento):
        # Clic en el avatar: elegir forma a mano (o volver a automática).
        menu = tk.Menu(self.root, tearoff=0, bg=d.GRAFITO, fg=d.BLANCO, activebackground=d.METAL,
                       activeforeground=d.BLANCO, font=self.F("indicador", 11), bd=0)
        for forma in avatar.FORMAS:
            menu.add_command(label=avatar.NOMBRES[forma],
                             command=lambda f=forma: self._elegir_forma(f))
        menu.add_separator()
        menu.add_command(label="AUTOMÁTICA", command=lambda: self._elegir_forma("auto"))
        menu.tk_popup(evento.x_root, evento.y_root)

    def _elegir_forma(self, forma):
        # Mismo camino que pedirlo por texto o voz («entra en modo ...»).
        self._chat("casper", casper._cambiar_forma(forma))

    def _avatar(self, alto):
        if alto not in self._avatares:
            self._avatares[alto] = avatar.Avatar(alto=alto, fondo=d.NEGRO)
        return self._avatares[alto]

    def _cuadro(self, alto, t):
        # Un fotograma del rostro con el estado, la forma y los gestos actuales.
        a = self._avatar(alto)
        ahora = time.perf_counter()
        reducido = self.prefs["animaciones_reducidas"]
        p = (ahora - self._arranque) / d.ARRANQUE
        if p < 1 and not reducido:
            return a.ensamblar(self.forma, p)
        f = suavizar((ahora - self._cambio_forma) / avatar.TRANSICION)
        inicio, dur = self._pulso
        pulso = max(0.0, 1 - (ahora - inicio) / max(0.15, dur)) if self.estado == "hablando" else 0.0
        if self._mirada["desde"] is not None:
            # Mirada fija: ojos encendidos y quietos, y la cabeza se ladea.
            return a.cuadro(self._forma_previa, self.forma, f, "sarcasmo", t, brillo=1.0,
                            angulo=avatar.inclinacion(ahora - self._mirada["desde"]))
        apertura = 1.0 if reducido else apertura_ojos(t)
        return a.cuadro(self._forma_previa, self.forma, f, self.estado, t,
                        apertura=apertura, pulso=pulso)

    def _pintar_rostro(self, lienzo, alto, t, ondas):
        from PIL import ImageTk
        w, h = lienzo.winfo_width(), lienzo.winfo_height()
        if w < 10 or h < 10:
            return
        alto = max(40, min(alto, h - (40 if ondas else 10)))
        base = min((v for v in self._avatares if v >= alto), default=max(self._avatares))
        img = self._cuadro(base, t)
        if base != alto:
            img = img.resize((round(img.width * alto / img.height), alto))
        dy = 0 if self.prefs["animaciones_reducidas"] else flotacion(t)
        self._fotos[lienzo] = ImageTk.PhotoImage(img)
        lienzo.delete("rostro")
        cy = (h - (34 if ondas else 0)) / 2 + dy
        lienzo.create_image(w / 2, cy, image=self._fotos[lienzo], tags="rostro")
        if ondas:
            # Ondas de audio reales (nivel del micrófono por bloque).
            # Sobre una copia: el hilo del micrófono añade niveles mientras se dibuja.
            niveles = tuple(self._niveles)
            n, ancho = len(niveles), 4
            x0, base_y = w / 2 - n * (ancho + 3) / 2, h - 14
            for i, nivel_ in enumerate(niveles):
                alto_barra = 2 + min(1.0, nivel_ / 4000) * 26
                x = x0 + i * (ancho + 3)
                lienzo.create_rectangle(x, base_y - alto_barra, x + ancho, base_y,
                                        fill=d.BLANCO if nivel_ > voz.UMBRAL_VOZ else d.ACERO,
                                        outline="", tags="rostro")

    def _dibujar_avatares(self, t):
        ondas = self.estado == "escuchando"
        if self.flotante is not None:
            self._pintar_rostro(self.flotante_lienzo, 104, t, False)
        if self.root.state() != "withdrawn":
            self._pintar_vista_vivo()
        if self.compacto is not None:
            self._pintar_rostro(self.compacto_lienzo, d.ALTO_AVATAR["compacto"], t, ondas)
        elif self.root.state() != "withdrawn" and self._vista == "inicio":
            # Solo se pinta lo que se ve: ventana oculta = CPU en reposo.
            self._pintar_rostro(self.lienzo_avatar, self._alto_avatar(), t, ondas)
        modo = "manual" if avatar.forma_manual["forma"] else "automática"
        self.lbl_estado.config(text=f"FORMA {avatar.NOMBRES[self.forma]} ({modo})  ·  "
                                    f"{avatar.ETIQUETAS[self.estado]}")

    def _aplicar_forma_a_la_interfaz(self):
        # INDUSTRIAL: acentos rojos pequeños. ENCUBIERTO: interfaz discreta,
        # menos luz y secundarios ocultos. Los demás: la base OBSIDIAN.
        self.linea_forma.config(bg=d.ROJO if self.forma == "industrial" else d.METAL)
        discreto = self.forma == "encubierto"
        for w in (self.lbl_reloj, self.lbl_estado):
            w.config(fg=d.ACERO if discreto else d.PLATA)
        self.lbl_saludo.config(fg=d.PLATA if discreto else d.BLANCO)
        if discreto and self.panel_derecho.winfo_ismapped():
            self.alternar_panel()

    # -- conversación --
    def _rueda(self, lienzo):
        # La rueda del ratón solo mueve este lienzo mientras el puntero está encima.
        lienzo.bind("<Enter>", lambda e: lienzo.bind_all(
            "<MouseWheel>", lambda ev: lienzo.yview_scroll(-ev.delta // 120, "units")))
        lienzo.bind("<Leave>", lambda e: lienzo.unbind_all("<MouseWheel>"))

    def _chat(self, quien, texto):
        if not self.conversando:
            self._ir_al_chat()
        self.mensajes.append((quien, texto))
        self._dibujar_chat()
        self.lienzo_chat.yview_moveto(1)
        if self.compacto is not None and quien == "casper":
            self.compacto_aviso.config(text=texto[:140] + ("…" if len(texto) > 140 else ""))

    def _dibujar_chat(self):
        # Redibuja todos los mensajes: así se reajustan si cambia el ancho.
        c = self.lienzo_chat
        c.delete("all")
        ancho, y = max(200, c.winfo_width()), 10
        px, py = BURBUJA_PAD
        for quien, texto in self.mensajes:
            der = quien == "tu"
            c.create_text(ancho - BURBUJA_MARGEN if der else BURBUJA_MARGEN, y,
                          text="TÚ" if der else "CASPER", anchor="ne" if der else "nw",
                          fill=d.ACERO, font=self.F("indicador", 9))
            y += 16
            t = c.create_text(0, 0, text=texto, width=ancho_max_texto(ancho), anchor="nw",
                              fill=d.BLANCO, font=self.F("texto", 10))
            bx1, by1, bx2, by2 = c.bbox(t)
            x1, y1, x2, y2 = caja_burbuja(quien, ancho, bx2 - bx1, by2 - by1, y)
            c.coords(t, x1 + px, y1 + py)
            b = c.create_rectangle(x1, y1, x2, y2, fill=d.METAL if der else d.GRAFITO, outline="")
            c.tag_lower(b, t)
            if not der:  # la firma de Casper: un filo blanco a la izquierda
                c.create_rectangle(x1, y1, x1 + 2, y2, fill=d.BLANCO, outline="")
            y = y2 + 16
        self._y_chat = y
        c.configure(scrollregion=(0, 0, ancho, y + 30))

    def _dibujar_escribiendo(self, t):
        # Indicador de escritura: tres cuadrados que se encienden en orden.
        c = self.lienzo_chat
        c.delete("escribiendo")
        if not self.conversando or self.estado == "escuchando":
            return
        y = getattr(self, "_y_chat", 10)
        for i in range(3):
            k = (math.sin(2 * math.pi * (t * 1.4 - i / 3)) + 1) / 2
            x = BURBUJA_MARGEN + i * 10
            c.create_rectangle(x, y, x + 5, y + 5, fill=_mezclar(d.METAL, d.BLANCO, k),
                               outline="", tags="escribiendo")

    def enviar(self, texto=None, hablar=False):
        texto = (texto if texto is not None else self.entrada.get()).strip()
        if self.ocupado and juicio.es_parar(casper.normalize_text(texto)):
            # Fase 20: con un turno en curso, «detente» no espera turno: frena.
            self.entrada.delete(0, "end")
            self._chat("tu", texto)
            self.parar_todo()
            return
        if not texto or self.ocupado:
            return
        self.entrada.delete(0, "end")
        self._ir_al_chat()
        self._chat("tu", texto)
        self.ultimo_mensaje = texto
        self.ocupado = True
        self._evento("turno")
        self._turno = {"herramientas": [], "modelos": [], "desde": time.perf_counter()}
        self._anotar(f"turno  «{texto[:40]}»")
        self.en_fondo(lambda: responder(texto), lambda r: self._respuesta(texto, r, hablar))

    def _respuesta(self, pregunta, respuesta, hablar):
        # A veces, tras un error o una petición absurda (el modelo pone la
        # marca ⟨mirada⟩, que main ya quitó), Casper se queda mirando fijo
        # y ladea la cabeza antes de contestar. Raro a propósito (avatar.py).
        ahora = time.perf_counter()
        if isinstance(respuesta, str) and avatar.mirada_toca(
                casper.ultimo_gesto["mirada"], avatar.es_error(respuesta), ahora,
                self._mirada["ultima"], random.random()):
            self._mirada.update(desde=ahora, ultima=ahora)
            self._evento("mirada")

            def despues():
                self._mirada["desde"] = None
                self._mostrar_respuesta(pregunta, respuesta, hablar)
            self.root.after(int(avatar.MIRADA_TOTAL * 1000), despues)
            return
        self._mostrar_respuesta(pregunta, respuesta, hablar)

    def _mostrar_respuesta(self, pregunta, respuesta, hablar):
        self._turno["desde"] = None  # la forma del turno se queda un momento y vuelve a CORE
        self.root.after(4000, self._volver_a_core)
        if agente.ultimo_turno["modelos"]:
            self._modelo_activo(agente.ultimo_turno["modelos"][-1])
        if respuesta == "salir":  # en la cara, "salir" esconde la ventana
            respuesta = "Hasta luego. Sigo en la bandeja."
            self.root.after(800, self.root.withdraw)
        if respuesta:
            self._chat("casper", respuesta)
            # Igual que la CLI: cada turno queda en la memoria del cerebro.
            memoria.guardar_turno("usuario", pregunta)
            memoria.guardar_turno("casper", respuesta)
        self._pintar_panel()
        self.lienzo_chat.delete("escribiendo")
        # El estado sale de lo que pasó de verdad en el turno.
        if casper._confirmacion_pendiente.get("funcion"):
            evento = "confirmacion"
        elif isinstance(respuesta, str) and avatar.es_error(respuesta):
            evento = "error"
        elif respuesta == casper.RESPUESTA_DESCONOCIDA:
            evento = "desconocido"
        elif self._turno["herramientas"]:
            evento = "respuesta_ok"
        else:
            evento = "listo"
        if hablar and respuesta:
            self._evento("hablar")
            self.en_fondo(lambda: casper.hablar(respuesta, al_palabra=self._palabra),
                          lambda _: self._listo(evento))
        else:
            self._listo(evento)

    def _palabra(self, duracion):
        # Llega desde el hilo de la voz en el instante de cada palabra.
        self._pulso = (time.perf_counter(), duracion)

    def _listo(self, evento="listo"):
        self.ocupado = False
        self._evento(evento)

    # -- voz --
    def voz(self, por_silbido=False):
        if self.ocupado:
            return
        self._por_silbido = por_silbido
        self.modo_voz = True
        self._ir_al_chat()
        self.lienzo_chat.pack_forget()  # modo voz: fuera lo innecesario, el rostro crece
        self._animar_alto_avatar()
        self.ocupado = True
        self._evento("escuchar")
        self._niveles.extend([0.0] * 40)
        self._sesion_voz += 1
        sesion = self._sesion_voz

        def al_transcribir():
            # El micro ya se cerró: LISTENING pasa a THINKING mientras Google transcribe.
            self.cola.put(lambda: sesion == self._sesion_voz and self._evento("turno"))
        self.en_fondo(lambda: casper.escuchar(al_nivel=self._niveles.append,
                                              al_transcribir=al_transcribir),
                      lambda r: self._escuchado(r, sesion))

    def _escuchado(self, resultado, sesion=None):
        if sesion is not None and sesion != self._sesion_voz:
            return  # el vigilante ya cerró esta escucha; el hilo colgado llegó tarde
        texto, error = resultado if isinstance(resultado, tuple) else (None, resultado)
        self._listo()
        if error and self._por_silbido and error in (voz.SIN_VOZ, voz.NO_ENTENDI):
            # Fase 11: silbido sin orden detrás (o un falso positivo): a dormir, sin ruido.
            self._por_silbido = False
            self._salir_modo_voz()
            self._evento("inactivo")
            self._anotar("silbido sin orden: vuelvo a dormir")
            juicio.auditar("silbido", "evento", "sin orden", error)
            return
        self._por_silbido = False
        if error:
            self._salir_modo_voz()
            self._chat("casper", error)
        elif juicio.es_parar(casper.normalize_text(texto)):
            # «Detente» dicho en voz cierra la sesión de voz; no es un turno más.
            self._salir_modo_voz()
            self.parar_todo()
        else:
            self.enviar(texto, hablar=True)

    def _vigilar_escucha(self):
        if escucha_colgada(self.estado, voz.micro["abierto"], self._estado_desde,
                           time.perf_counter()):
            voz.detener.set()
            self._sesion_voz += 1
            self._anotar("escucha colgada: el micrófono no abrió")
            self._escuchado((None, "El micrófono no respondió: dejé de escuchar. Pulsa MIC "
                                   "para intentarlo otra vez."), self._sesion_voz)

    def _salir_modo_voz(self):
        if not self.modo_voz:
            return
        self.modo_voz = False
        if self.conversando:
            self.lienzo_chat.pack(fill="both", expand=True, padx=12)
        self._animar_alto_avatar()

    # -- Fase 11: silbido --
    def _silbido_pausado(self):
        # Llamado desde el hilo del silbido: nada de tkinter, solo leer estado.
        # Pausa en sesión de voz, turno, medidor o prueba, y mientras Casper habla
        # (no se despierta con su propia voz).
        return self.ocupado or self.modo_voz or self._medidor or voz.hablando["motor"] is not None

    def _silbido(self, r):
        # El hilo ya cerró su micro. Cada disparo queda en la auditoría con sus
        # números: así un falso positivo se recalibra con evidencia.
        juicio.auditar("silbido", "evento", "disparo", silbido.resumen(r))
        if self.ocupado or self.modo_voz:
            return  # empezó otra cosa mientras llegaba por la cola
        self._anotar(f"silbido: {silbido.resumen(r)}")
        self.invocar()
        self.voz(por_silbido=True)

    def _guardar_silbido(self):
        silbido.encender(self.var_silbido.get())
        self._anotar(f"escucha del silbido {'encendida' if self.var_silbido.get() else 'apagada'}")

    def _guardar_sensibilidad(self, valor):
        n = silbido.fijar_sensibilidad(float(valor))
        self.lbl_silbido.config(text=f"Sensibilidad {n}: el silbido debe superar el fondo en "
                                     f"{silbido.snr_min_db(n):.0f} dB (5 = calibrada).")

    # -- avisos de recordatorio --
    def _encolar_aviso(self, texto):
        self.cola.put(lambda: self.aviso(texto))

    def aviso(self, texto, crudo=False):
        texto = texto if crudo else texto_aviso(texto)  # crudo: avisos de reglas (Fase 28)
        self.aviso_lbl.config(text=texto + "     ✕")
        self.aviso_lbl.pack(fill="x", padx=28, pady=(0, 10), after=self.lbl_estado)
        self._chat("casper", texto)
        if self.compacto is None:
            self.mostrar()

    # -- vistas secundarias (solo datos reales) --
    def _vista_texto(self, clave, titulo):
        v = self.vistas[clave] = tk.Frame(self.centro, bg=d.NEGRO)
        tk.Label(v, text=d.titulo_espaciado(titulo), bg=d.NEGRO, fg=d.BLANCO,
                 font=self.F("titulo", 14)).pack(anchor="w", padx=28, pady=(24, 12))
        txt = tk.Text(v, bg=d.CARBON, fg=d.BLANCO, relief="flat", bd=0, highlightthickness=0,
                      wrap="word", font=self.F("texto", 10), padx=16, pady=12, spacing1=2)
        txt.tag_config("titulo", foreground=d.PLATA, font=self.F("indicador", 12),
                       spacing1=8, spacing3=4)
        txt.pack(fill="both", expand=True, padx=28, pady=(0, 24))
        return v, txt

    def _escribir(self, txt, secciones):
        if isinstance(secciones, str):  # el hilo devolvió un error
            secciones = [("Error", secciones)]
        txt.config(state="normal")
        txt.delete("1.0", "end")
        for titulo, cuerpo in secciones:
            txt.insert("end", titulo.upper() + "\n", "titulo")
            if cuerpo:
                txt.insert("end", cuerpo + "\n\n")
        txt.config(state="disabled")

    def _crear_tareas(self):
        _, self.txt_hoy = self._vista_texto("tareas", "Tareas")

    def cargar_hoy(self):
        self._escribir(self.txt_hoy, [("Cargando…", "")])
        self.en_fondo(lambda: armar_hoy(casper.cmd_resumen(), casper.cmd_ver_tareas(),
                                        casper.cmd_ver_recordatorios(), casper.cmd_ver_notas()),
                      lambda s: self._escribir(self.txt_hoy, s))

    def _crear_conversaciones(self):
        _, self.txt_conv = self._vista_texto("conversaciones", "Conversaciones")

    def cargar_conversaciones(self):
        turnos = memoria.obtener_historial(60)
        cuerpo = "\n\n".join(f"{'TÚ' if rol == 'usuario' else 'CASPER'}:  {texto}"
                             for rol, texto in turnos) or "Aún no hay conversaciones guardadas."
        self._escribir(self.txt_conv, [("Últimos turnos guardados", cuerpo)])

    def _crear_sistema(self):
        _, self.txt_sistema = self._vista_texto("sistema", "Sistema")

    def cargar_sistema(self):
        def leer():
            import conectores
            return [("Equipo", casper.cmd_estado()), ("Batería", casper.cmd_bateria()),
                    ("Cerebro", "Casper elige el modelo según la tarea (visión y datos "
                     "personales: Gemini; razonamiento duro: Nemotron o Pro; lo diario: "
                     "Flash-Lite; sin red: Ollama).\nÚltimo turno: " + (", ".join(
                         agente.nombre_modelo(m) for m in agente.ultimo_turno["modelos"])
                         or "aún ninguno")),
                    ("Cuentas conectadas", conectores.estado())]
        self._escribir(self.txt_sistema, [("Cargando…", "")])
        self.en_fondo(leer, lambda s: self._escribir(self.txt_sistema, s))

    def _crear_memoria(self):
        v = self.vistas["memoria"] = tk.Frame(self.centro, bg=d.NEGRO)
        tk.Label(v, text=d.titulo_espaciado("Memoria"), bg=d.NEGRO, fg=d.BLANCO,
                 font=self.F("titulo", 14)).pack(anchor="w", padx=28, pady=(24, 12))
        self.busqueda = tk.StringVar()
        self.busqueda.trace_add("write", lambda *a: self.cargar_memoria())
        marco = tk.Frame(v, bg=d.GRAFITO, highlightthickness=1, highlightbackground=d.METAL)
        marco.pack(fill="x", padx=28, pady=(0, 12))
        tk.Entry(marco, textvariable=self.busqueda, bg=d.GRAFITO, fg=d.BLANCO,
                 insertbackground=d.BLANCO, relief="flat", bd=0, highlightthickness=0,
                 font=self.F("texto", 11)).pack(fill="x", padx=12, ipady=6)
        lienzo = tk.Canvas(v, bg=d.NEGRO, highlightthickness=0)
        lienzo.pack(fill="both", expand=True, padx=28, pady=(0, 20))
        self.lista_mem = tk.Frame(lienzo, bg=d.NEGRO)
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
                     bg=d.NEGRO, fg=d.ACERO, font=self.F("texto", 10)).pack(anchor="w")
        for pos, texto in hechos:
            fila = tk.Frame(self.lista_mem, bg=d.CARBON)
            fila.pack(fill="x", pady=2)
            Boton(fila, "OLVIDAR", lambda p=pos: self.olvidar(p), self.F("indicador", 9),
                  color=d.ROJO_VIVO, padx=8, pady=1).pack(side="right", padx=8, pady=6)
            tk.Label(fila, text=texto, bg=d.CARBON, fg=d.BLANCO, anchor="w", justify="left",
                     wraplength=560, font=self.F("texto", 10)).pack(side="left", padx=12, pady=6)

    def olvidar(self, posicion):
        memoria.borrar_hecho(posicion)
        self.cargar_memoria()

    def _crear_configuracion(self):
        vista = self.vistas["configuracion"] = tk.Frame(self.centro, bg=d.NEGRO)
        tk.Label(vista, text=d.titulo_espaciado("Configuración"), bg=d.NEGRO, fg=d.BLANCO,
                 font=self.F("titulo", 14)).pack(anchor="w", padx=28, pady=(24, 16))
        # Dos columnas (Fase 11): la prueba de micrófono no cabe debajo en 740 px.
        v = tk.Frame(vista, bg=d.NEGRO)
        v.pack(side="left", fill="y", anchor="n")
        der = tk.Frame(vista, bg=d.NEGRO)
        der.pack(side="left", fill="both", expand=True, anchor="n")

        def titulo(texto, padre=v):
            tk.Label(padre, text=texto, bg=d.NEGRO, fg=d.PLATA,
                     font=self.F("indicador", 12)).pack(anchor="w", padx=28, pady=(10, 4))

        titulo("VOZ")
        if self.prefs["voz_local"]:
            actual = VOCES[-1][0]
        else:
            actual = next((e for e, v_ in VOCES if v_ == self.prefs["voz"]), VOCES[0][0])
        self.voz_elegida = tk.StringVar(value=actual)
        for etiqueta, _ in VOCES:
            tk.Radiobutton(v, text=etiqueta, value=etiqueta, variable=self.voz_elegida,
                           command=self._guardar_voz, bg=d.NEGRO, fg=d.BLANCO,
                           selectcolor=d.GRAFITO, activebackground=d.NEGRO,
                           activeforeground=d.BLANCO, font=self.F("texto", 10), anchor="w",
                           highlightthickness=0, bd=0).pack(anchor="w", padx=40)
        tk.Label(v, text="Las voces neuronales envían el texto que Casper dice a Microsoft "
                         "para sintetizarlo (se enciende NUBE). La de Windows no sale del equipo.",
                 bg=d.NEGRO, fg=d.ACERO, font=self.F("texto", 9), wraplength=620,
                 justify="left").pack(anchor="w", padx=40, pady=(4, 6))
        Boton(v, "PROBAR VOZ", self._probar_voz, self.F("indicador", 10),
              fondo=d.NEGRO).pack(anchor="w", padx=40)
        titulo("INTERFAZ")
        self.var_reducir = tk.BooleanVar(value=self.prefs["animaciones_reducidas"])
        self.var_encima = tk.BooleanVar(value=self.prefs["siempre_encima"])
        self.var_completa = tk.BooleanVar(value=self.prefs["pantalla_completa"])
        self.var_previa = tk.BooleanVar(value=self.prefs["vista_vivo"])
        for texto, var in (("Reducir animaciones", self.var_reducir),
                           ("Siempre encima", self.var_encima),
                           ("Pantalla completa (F11)", self.var_completa),
                           ("Vista en vivo en el chat (con landmarks; solo local)", self.var_previa)):
            tk.Checkbutton(v, text=texto, variable=var, command=self._guardar_interfaz,
                           bg=d.NEGRO, fg=d.BLANCO, selectcolor=d.GRAFITO,
                           activebackground=d.NEGRO, activeforeground=d.BLANCO,
                           font=self.F("texto", 10), highlightthickness=0, bd=0).pack(
                anchor="w", padx=40)

        def nota(padre, **kw):
            lbl = tk.Label(padre, bg=d.NEGRO, fg=d.ACERO, font=self.F("texto", 9),
                           wraplength=440, justify="left", **kw)
            lbl.pack(anchor="w", padx=40, pady=(2, 4))
            return lbl

        # Fase 11: invocación fácil.
        titulo("INVOCACIÓN")
        fila = tk.Frame(v, bg=d.NEGRO)
        fila.pack(anchor="w", padx=40)
        self.var_atajo = tk.StringVar(value=self.prefs["atajo"])
        tk.Entry(fila, textvariable=self.var_atajo, width=16, bg=d.GRAFITO, fg=d.BLANCO,
                 insertbackground=d.BLANCO, relief="flat", font=self.F("tecnica", 10)).pack(
            side="left", ipady=3)
        Boton(fila, "GUARDAR ATAJO", self._guardar_atajo, self.F("indicador", 10),
              fondo=d.NEGRO).pack(side="left", padx=8)
        self.lbl_atajo = nota(v, text="Atajo global: trae a Casper al frente desde cualquier app.")
        self.var_autoarranque = tk.BooleanVar(value=self.prefs["autoarranque"])
        tk.Checkbutton(v, text="Arrancar con Windows (minimizado en la bandeja)",
                       variable=self.var_autoarranque, command=self._guardar_autoarranque,
                       bg=d.NEGRO, fg=d.BLANCO, selectcolor=d.GRAFITO, activebackground=d.NEGRO,
                       activeforeground=d.BLANCO, font=self.F("texto", 10),
                       highlightthickness=0, bd=0).pack(anchor="w", padx=40)
        # Fase 11: despertar con el silbido.
        self.var_silbido = tk.BooleanVar(value=self.prefs["silbido"])
        tk.Checkbutton(v, text="Escuchar silbido (despierta a Casper)", variable=self.var_silbido,
                       command=self._guardar_silbido, bg=d.NEGRO, fg=d.BLANCO,
                       selectcolor=d.GRAFITO, activebackground=d.NEGRO, activeforeground=d.BLANCO,
                       font=self.F("texto", 10), highlightthickness=0, bd=0).pack(anchor="w", padx=40)
        escala = tk.Scale(v, from_=silbido.SENSIBILIDAD_RANGO[0], to=silbido.SENSIBILIDAD_RANGO[1],
                          orient="horizontal", length=220, resolution=1, bg=d.NEGRO, fg=d.BLANCO,
                          troughcolor=d.GRAFITO, highlightthickness=0, bd=0,
                          font=self.F("tecnica", 9))
        escala.set(self.prefs["silbido_sensibilidad"])
        escala.config(command=self._guardar_sensibilidad)  # después del set: no reescribe al abrir
        escala.pack(anchor="w", padx=40)
        self.lbl_silbido = nota(v, text="Sensibilidad: 5 = calibrada con tu prueba real; más alta "
                                        "oye silbidos más débiles (y más falsos positivos).")
        nota(v, text="Escucha 100 % local: nada se graba ni se sube; MIC encendido mientras "
                     "escucha. Se pausa mientras hablas con Casper, mientras él habla o si otra "
                     "app usa el micro (una llamada). IMPORTANTE: desactiva las mejoras de audio "
                     "del micrófono en Windows (Configuración > Sistema > Sonido > tu micrófono > "
                     "Mejoras de audio: Desactivado); con ellas el silbido se borra (RMS 1).")

        # Fase 11: prueba de micrófono (antes del detector de silbido).
        titulo("MICRÓFONO", der)
        nota(der, text="Mide si tu silbido se distingue del ruido. Solo se guardan números en "
                       "casper.db: nada de audio a disco ni a la red. MIC se enciende mientras "
                       "el micrófono está abierto; pulsarlo para la prueba.")
        fila = tk.Frame(der, bg=d.NEGRO)
        fila.pack(anchor="w", padx=40, pady=4)
        for texto, cmd in (("MEDIDOR", self.alternar_medidor),
                           ("CAPTURA GUIADA", self.captura_guiada), ("COPIAR", self._copiar_prueba)):
            Boton(fila, texto, cmd, self.F("indicador", 10), fondo=d.NEGRO).pack(side="left",
                                                                                  padx=(0, 8))
        self.lbl_medidor = tk.Label(der, text="RMS —  ·  PICO — Hz", bg=d.NEGRO, fg=d.BLANCO,
                                    font=self.F("tecnica", 11))
        self.lbl_medidor.pack(anchor="w", padx=40, pady=(6, 0))
        self.lbl_guia = nota(der, text="")
        self.txt_prueba = tk.Text(der, height=12, bg=d.CARBON, fg=d.BLANCO, relief="flat",
                                  wrap="word", font=self.F("tecnica", 9), padx=10, pady=8,
                                  highlightthickness=0)
        self.txt_prueba.pack(fill="both", expand=True, padx=(40, 28), pady=(4, 24))
        ultima = prueba_micro.ultima()
        self._poner_prueba(prueba_micro.informe(ultima) if ultima else
                           "Aún no hay ninguna prueba. Pulsa CAPTURA GUIADA.")

    # -- Fase 11: atajo, arranque y prueba de micrófono --
    def _registrar_atajo(self):
        error = siempre.registrar_atajo(self.prefs["atajo"], lambda: self.cola.put(self.invocar))
        self.lbl_atajo.config(text=error or f"Atajo global activo: {self.prefs['atajo']}.",
                              fg=d.ROJO_VIVO if error else d.ACERO)
        if error:
            self._anotar(f"atajo: {error}")

    def _guardar_atajo(self):
        texto = self.var_atajo.get().strip()
        if siempre.parsear_atajo(texto) is None:
            self.lbl_atajo.config(text=f"«{texto}» no es un atajo válido (ejemplo: Ctrl+Alt+C).",
                                  fg=d.ROJO_VIVO)
            return
        self.prefs = preferencias.guardar(atajo=texto)
        self._registrar_atajo()

    def _guardar_autoarranque(self):
        error = siempre.poner_autoarranque(self.var_autoarranque.get())
        if error:
            self.var_autoarranque.set(not self.var_autoarranque.get())
            self.lbl_atajo.config(text=error, fg=d.ROJO_VIVO)
        self.prefs = preferencias.guardar(autoarranque=self.var_autoarranque.get())

    def _poner_prueba(self, texto):
        self.txt_prueba.delete("1.0", "end")
        self.txt_prueba.insert("1.0", texto)

    def _copiar_prueba(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.txt_prueba.get("1.0", "end").strip())
        self.lbl_guia.config(text="Copiado: pégalo en el chat con Vannevar.")

    def alternar_medidor(self):
        if self._medidor:
            voz.detener.set()  # el hilo del medidor cierra el micro y llama a fin
            return
        if self.ocupado:
            return
        self.ocupado = self._medidor = True

        def medida(rms, hz):
            self.cola.put(lambda: self.lbl_medidor.config(text=f"RMS {rms:.0f}  ·  PICO {hz} Hz"))

        def fin(error):
            self.ocupado = self._medidor = False
            self.lbl_guia.config(text=error or "Medidor apagado (el micrófono está cerrado).")
        self.lbl_guia.config(text="Medidor encendido: pulsa MEDIDOR otra vez para apagarlo.")
        self.en_fondo(lambda: prueba_micro.medir(medida), fin)

    def captura_guiada(self):
        if self.ocupado:
            return
        self.ocupado = True

        def guia(texto):
            self.cola.put(lambda: self.lbl_guia.config(text=texto))

        def fin(r):
            self.ocupado = False
            if isinstance(r, dict):
                self._poner_prueba(prueba_micro.informe(r))
                self.lbl_guia.config(text="Listo: guardado en casper.db. Pulsa COPIAR para "
                                          "pegarlo en el chat con Vannevar.")
            else:
                self.lbl_guia.config(text=r)
        self.en_fondo(lambda: prueba_micro.captura_guiada(guia), fin)

    def _guardar_voz(self):
        voz_ = dict(VOCES)[self.voz_elegida.get()]
        cambios = {"voz_local": voz_ is None}
        if voz_:
            cambios["voz"] = voz_
        self.prefs = preferencias.guardar(**cambios)

    def _probar_voz(self):
        if self.ocupado:
            return
        self.ocupado = True
        self._evento("hablar")
        self.en_fondo(lambda: casper.hablar("Sistemas en línea, David. Cuando quieras.",
                                            al_palabra=self._palabra), lambda _: self._listo())

    def _guardar_interfaz(self):
        self.prefs = preferencias.guardar(animaciones_reducidas=self.var_reducir.get(),
                                          siempre_encima=self.var_encima.get(),
                                          pantalla_completa=self.var_completa.get(),
                                          vista_vivo=self.var_previa.get())
        self.root.attributes("-topmost", self.prefs["siempre_encima"])
        self.root.attributes("-fullscreen", self.prefs["pantalla_completa"])

    def alternar_encima(self):
        self.var_encima.set(not self.var_encima.get())
        self._guardar_interfaz()

    def alternar_pantalla_completa(self):
        self.var_completa.set(not self.var_completa.get())
        self._guardar_interfaz()

    # -- panel derecho: contexto real del turno --
    def _crear_panel_derecho(self):
        p = self.panel_derecho
        tk.Label(p, text=d.titulo_espaciado("Contexto"), bg=d.CARBON, fg=d.BLANCO,
                 font=self.F("titulo", 11)).pack(anchor="w", padx=16, pady=(16, 8))
        self.txt_panel = tk.Text(p, bg=d.CARBON, fg=d.BLANCO, relief="flat", bd=0,
                                 highlightthickness=0, wrap="word", font=self.F("tecnica", 9),
                                 padx=16, pady=4)
        self.txt_panel.tag_config("titulo", foreground=d.PLATA, font=self.F("indicador", 11),
                                  spacing1=10, spacing3=4)
        self.txt_panel.pack(fill="both", expand=True)

    def alternar_panel(self):
        if self.panel_derecho.winfo_ismapped():
            self.panel_derecho.pack_forget()
        else:
            self.panel_derecho.pack(side="right", fill="y", before=self.centro)
            self.root.update_idletasks()
            self._pintar_panel()

    def _pintar_panel(self):
        if not self.panel_derecho.winfo_ismapped():
            return
        modelos = self._turno["modelos"] or agente.ultimo_turno["modelos"]
        relevantes = memoria_relevante(memoria.listar_hechos(), self.ultimo_mensaje)
        usados = ", ".join(dict.fromkeys(agente.nombre_modelo(m) for m in modelos)) or "—"
        modo = "manual" if avatar.forma_manual["forma"] else "automática"
        secciones = [
            ("Contexto activo", f"forma   {avatar.NOMBRES[self.forma]} ({modo})\n"
                                f"estado  {avatar.ETIQUETAS[self.estado]}\n"
                                f"modelo  {usados}"),
            ("En vivo", vivo.estado_panel() or "no estoy mirando nada"),
            ("Herramientas del turno", "\n".join(self._turno["herramientas"]) or "ninguna"),
            ("Memoria relevante", "\n".join(f"· {h}" for h in relevantes) or "nada relacionado"),
            ("Registro de acciones", "\n".join(reversed(self.registro)) or "sin acciones aún"),
        ]
        self._escribir(self.txt_panel, secciones)

    # -- modo compacto: el rostro flotando, siempre a mano --
    def abrir_compacto(self):
        if self.compacto is not None:
            return
        top = self.compacto = tk.Toplevel(self.root, bg=d.NEGRO, highlightthickness=1,
                                          highlightbackground=d.METAL)
        top.overrideredirect(True)  # sin marco: se mueve arrastrando el rostro
        top.attributes("-topmost", True)
        x = self.root.winfo_screenwidth() - 300
        top.geometry(f"260x300+{x}+80")
        self.compacto_lienzo = tk.Canvas(top, bg=d.NEGRO, highlightthickness=0, height=170)
        self.compacto_lienzo.pack(fill="x")
        # Fase 23: también en el MINI, David ve que Casper está mirando y desde cuándo.
        self.compacto_vivo = tk.Label(top, bg=d.NEGRO, fg=d.ROJO_VIVO, font=self.F("indicador", 10))
        self.compacto_vivo.pack(fill="x", padx=12)
        self.compacto_aviso = tk.Label(top, bg=d.NEGRO, fg=d.PLATA, font=self.F("texto", 9),
                                       wraplength=236, justify="left", anchor="w")
        self.compacto_aviso.pack(fill="x", padx=12)
        fila = tk.Frame(top, bg=d.NEGRO)
        fila.pack(fill="x", side="bottom", padx=10, pady=10)
        Boton(fila, "⤢", self.cerrar_compacto, self.F("indicador", 11), fondo=d.NEGRO,
              padx=8, pady=1).pack(side="right", padx=(6, 0))
        Boton(fila, "MIC", self.voz, self.F("indicador", 10), fondo=d.NEGRO,
              color=d.BLANCO, padx=8, pady=1).pack(side="right", padx=(6, 0))
        marco = tk.Frame(fila, bg=d.GRAFITO, highlightthickness=1, highlightbackground=d.METAL)
        marco.pack(side="left", fill="x", expand=True)
        entrada = tk.Entry(marco, bg=d.GRAFITO, fg=d.BLANCO, insertbackground=d.BLANCO,
                           relief="flat", bd=0, font=self.F("texto", 10))
        entrada.pack(fill="x", padx=8, ipady=4)

        def enviar_compacto(e=None):
            texto = entrada.get()
            entrada.delete(0, "end")
            self.enviar(texto)
        entrada.bind("<Return>", enviar_compacto)

        def agarrar(e):
            self._arrastre = (e.x_root - top.winfo_x(), e.y_root - top.winfo_y())

        def mover(e):
            dx, dy = self._arrastre
            top.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")
        self.compacto_lienzo.bind("<ButtonPress-1>", agarrar)
        self.compacto_lienzo.bind("<B1-Motion>", mover)
        self.compacto_lienzo.bind("<Double-Button-1>", lambda e: self.cerrar_compacto())
        self.root.withdraw()

    def cerrar_compacto(self):
        if self.compacto is None:
            return
        self.compacto.destroy()
        self.compacto = None
        self.mostrar()

    # -- acciones del tray (llegan desde el hilo de pystray, van por la cola) --
    def alternar_ventana(self):
        if self.compacto is not None:
            self.cerrar_compacto()
        elif self.root.state() == "withdrawn":
            self.mostrar()
        else:
            self.root.withdraw()

    def mostrar(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def invocar(self):
        # Fase 11: atajo global o clic en la bandeja: la cara al frente, lista para escribir.
        self.cerrar_compacto()
        self.mostrar()
        self.mostrar_vista("inicio")
        # Un instante encima de todo: Windows a veces deja la ventana detrás de la app activa.
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", self.prefs["siempre_encima"]))
        self.entrada.focus_force()

    def informe(self):
        self.cerrar_compacto()
        self.mostrar()
        self.mostrar_vista("tareas")


def iniciar(bandeja=False):
    import pystray
    cara = Cara()
    if bandeja:  # Fase 11: arranque con Windows, minimizado a la bandeja
        cara.root.withdraw()
    # Los recordatorios guardados vuelven a programarse, igual que en la CLI.
    casper._reprogramar_recordatorios()
    eventos.iniciar()  # Fase 28: el vigilante de reglas

    def accion(metodo):
        return lambda icon, item: cara.cola.put(metodo)

    def salir(icon, item):
        icon.stop()
        cara.cola.put(cara.root.quit)  # sale del mainloop; se destruye abajo

    icono = pystray.Icon("casper", crear_icono(), "Casper", pystray.Menu(
        # default=True: el clic izquierdo trae la cara al frente con la entrada enfocada.
        pystray.MenuItem("Abrir", accion(cara.invocar), default=True),
        pystray.MenuItem("Mostrar/ocultar", accion(cara.alternar_ventana)),
        pystray.MenuItem("Compacto", accion(cara.abrir_compacto)),
        pystray.MenuItem("Tareas de hoy", accion(cara.informe)),
        pystray.MenuItem("Salir", salir),
    ))
    icono.run_detached()
    # El panel de la tablet: «detener» frena como «detente»; «salir», como el del menú.
    siempre.escuchar_senales({
        "detener": lambda: cara.cola.put(cara.parar_todo),
        "salir": lambda: cara.cola.put(cara.root.quit),
    })
    cara.root.mainloop()
    vivo.parar()  # Fase 23: al cerrar, la cámara nunca queda abierta
    voz.detener.set()  # Fase 11: ni el micrófono (medidor o prueba en curso)
    silbido.parar.set()  # ni la escucha del silbido
    siempre.quitar_atajo()
    icono.stop()
    cara.root.destroy()


if __name__ == "__main__":
    iniciar(bandeja="--bandeja" in sys.argv)
