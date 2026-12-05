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
import math
import os
import queue
import sys
import threading
from datetime import datetime

# Los módulos de Casper se importan entre sí por nombre corto
# ("from voz import ..."), así que src/ tiene que estar en el path.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main as casper  # noqa: E402  (carga el .env al importarse)
import memoria  # noqa: E402

BLANCO = "#FFFFFF"
CEREZA = "#FF2E4D"
TEAL = "#0B6E6E"
SOL = "#FFC53D"
FONDO = "#14161A"
FONDO_2 = "#1E2127"
GRIS = "#9AA0A6"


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
    "reposo":     {"periodo": 4.0, "amplitud": 0.04, "adorno": None},
    "escuchando": {"periodo": 0.8, "amplitud": 0.08, "adorno": None},
    "pensando":   {"periodo": 4.0, "amplitud": 0.03, "adorno": "anillo"},
    "hablando":   {"periodo": 2.0, "amplitud": 0.05, "adorno": "ondas"},
}
PARPADEO_CADA = 4.0   # segundos entre parpadeos
PARPADEO_DURA = 0.15  # segundos con los ojos cerrados


def radio_orbe(estado, t, base=60):
    p = ESTADOS_ORBE[estado]
    return base * (1 + p["amplitud"] * math.sin(2 * math.pi * t / p["periodo"]))


def ojos_abiertos(t):
    return (t % PARPADEO_CADA) >= PARPADEO_DURA


def armar_hoy(resumen, tareas, recordatorios, notas):
    # Secciones de la pestaña Hoy: [(título, texto)].
    return [
        ("Resumen", resumen),
        ("Tareas", tareas),
        ("Recordatorios", recordatorios),
        ("Notas", notas),
    ]


def proveedor_actual(env=os.environ):
    # Mismo valor por defecto que cerebro.responder.
    return env.get("CASPER_LLM", "ollama").lower()


def alternar_proveedor(env=os.environ):
    # cerebro lee CASPER_LLM en cada llamada: cambiarla aquí cambia el
    # cerebro en caliente. La clave de Gemini nunca pasa por aquí: sigue en .env.
    nuevo = "ollama" if proveedor_actual(env) == "gemini" else "gemini"
    env["CASPER_LLM"] = nuevo
    return nuevo


def etiqueta_proveedor(proveedor):
    if proveedor == "gemini":
        return "Gemini 3.5 Flash-Lite · nube"
    return "Ollama · local, sin clave"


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

class Cara:
    def __init__(self):
        import tkinter as tk
        from tkinter import ttk
        self.tk = tk
        self.cola = queue.Queue()  # trabajo para el hilo de tkinter
        self.estado = "reposo"
        self.ocupado = False
        self.t0 = datetime.now().timestamp()

        self.root = root = tk.Tk()
        root.title("Casper")
        root.geometry("440x680")
        root.configure(bg=FONDO)
        # Cerrar la ventana solo la esconde: Casper sigue en el tray.
        root.protocol("WM_DELETE_WINDOW", root.withdraw)

        estilo = ttk.Style(root)
        estilo.theme_use("clam")
        estilo.configure("TNotebook", background=FONDO, borderwidth=0)
        estilo.configure("TNotebook.Tab", background=FONDO_2, foreground=GRIS,
                         padding=(16, 6), borderwidth=0, font=("Segoe UI", 10))
        estilo.map("TNotebook.Tab", background=[("selected", TEAL)],
                   foreground=[("selected", BLANCO)])
        estilo.configure("TFrame", background=FONDO)

        self.canvas = tk.Canvas(root, width=440, height=190, bg=FONDO, highlightthickness=0)
        self.canvas.pack()
        self.lbl_saludo = tk.Label(root, bg=FONDO, fg=BLANCO, font=("Segoe UI", 16, "bold"))
        self.lbl_saludo.pack()
        tk.Button(root, text="🎤  Hablar", command=self.voz, bg=CEREZA, fg=BLANCO,
                  activebackground=SOL, relief="flat", font=("Segoe UI", 10, "bold"),
                  padx=12).pack(pady=8)

        # El pie se empaqueta antes que las pestañas para que no lo tapen.
        pie = tk.Frame(root, bg=FONDO_2)
        pie.pack(fill="x", side="bottom")
        self.lbl_cerebro = tk.Label(pie, bg=FONDO_2, fg=GRIS, font=("Segoe UI", 9),
                                    text=etiqueta_proveedor(proveedor_actual()))
        self.lbl_cerebro.pack(side="left", padx=10, pady=6)
        tk.Button(pie, text="Cambiar cerebro", command=self.toggle_cerebro, bg=TEAL,
                  fg=BLANCO, relief="flat", font=("Segoe UI", 9)).pack(side="right", padx=10, pady=4)

        self.tabs = ttk.Notebook(root)
        self.tabs.pack(fill="both", expand=True, padx=10, pady=(0, 8))
        self._crear_hoy(ttk.Frame(self.tabs))
        self._crear_chat(ttk.Frame(self.tabs))
        self._crear_memoria(ttk.Frame(self.tabs))

        self.cargar_hoy()
        self.cargar_memoria()
        # Los recordatorios suenan en el hilo del temporizador: el aviso
        # entra por la cola para tocar tkinter desde su propio hilo.
        casper._AVISO_RECORDATORIO = self._encolar_aviso
        self._tick()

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
        self._dibujar_orbe(datetime.now().timestamp() - self.t0)
        self.root.after(33, self._tick)

    # -- orbe --
    def _dibujar_orbe(self, t):
        c, cx, cy = self.canvas, 220, 95
        c.delete("all")
        p = ESTADOS_ORBE[self.estado]
        r = radio_orbe(self.estado, t)
        if p["adorno"] == "ondas":
            for k in range(3):
                fase = (t / 1.5 + k / 3) % 1
                rr = r + fase * 35
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr,
                              outline=_mezclar(SOL, FONDO, fase), width=2)
        pasos = 18
        for i in range(pasos):
            ri = r * (1 - i / pasos * 0.85)
            dy = -r * 0.25 * i / pasos  # el brillo amarillo sube un poco
            c.create_oval(cx - ri, cy + dy - ri, cx + ri, cy + dy + ri,
                          fill=_mezclar(CEREZA, SOL, i / pasos), outline="")
        if p["adorno"] == "anillo":
            ra = r + 14
            c.create_arc(cx - ra, cy - ra, cx + ra, cy + ra, start=(t * 240) % 360,
                         extent=100, style="arc", outline=TEAL, width=4)
            c.create_arc(cx - ra, cy - ra, cx + ra, cy + ra, start=(t * 240 + 180) % 360,
                         extent=60, style="arc", outline=BLANCO, width=2)
        ojo_w, ojo_h = r * 0.11, (r * 0.17 if ojos_abiertos(t) else 1)
        for ox in (-r * 0.28, r * 0.28):
            c.create_oval(cx + ox - ojo_w, cy - r * 0.1 - ojo_h,
                          cx + ox + ojo_w, cy - r * 0.1 + ojo_h, fill=FONDO, outline="")

    def _texto(self, marco):
        txt = self.tk.Text(marco, bg=FONDO_2, fg=BLANCO, insertbackground=BLANCO,
                           relief="flat", wrap="word", font=("Segoe UI", 10), padx=10, pady=8)
        txt.tag_config("titulo", foreground=SOL, font=("Segoe UI", 11, "bold"))
        txt.tag_config("tu", foreground=SOL, font=("Segoe UI", 10, "bold"))
        txt.tag_config("casper", foreground=CEREZA, font=("Segoe UI", 10, "bold"))
        return txt

    # -- pestaña Hoy --
    def _crear_hoy(self, marco):
        self.tabs.add(marco, text="Hoy")
        # Banner de recordatorio: oculto hasta que suene uno; clic lo cierra.
        self.banner = self.tk.Label(marco, bg=SOL, fg=FONDO, anchor="w", justify="left",
                                    wraplength=380, font=("Segoe UI", 10, "bold"),
                                    padx=10, pady=6, cursor="hand2")
        self.banner.bind("<Button-1>", lambda e: self.banner.pack_forget())
        self.txt_hoy = self._texto(marco)
        self.txt_hoy.pack(fill="both", expand=True, pady=6)

    # -- avisos de recordatorio --
    def _encolar_aviso(self, texto):
        self.cola.put(lambda: self.aviso(texto))

    def aviso(self, texto):
        self.banner.config(text=texto_aviso(texto) + "   ✕")
        self.banner.pack(fill="x", pady=(6, 0), before=self.txt_hoy)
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
        tk = self.tk
        self.tabs.add(marco, text="Chat")
        chips = tk.Frame(marco, bg=FONDO)
        chips.pack(fill="x", side="bottom", pady=6)
        for etiqueta, mensaje in (("clima", "clima bogota"), ("dólar", "dolar"),
                                  ("resumen", "resumen"), ("qué sabes de mí", "que sabes de mi")):
            tk.Button(chips, text=etiqueta, command=lambda m=mensaje: self.enviar(m),
                      bg=FONDO_2, fg=SOL, relief="flat", padx=8,
                      font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        fila = tk.Frame(marco, bg=FONDO)
        fila.pack(fill="x", side="bottom")
        self.entrada = tk.Entry(fila, bg=FONDO_2, fg=BLANCO, insertbackground=BLANCO,
                                relief="flat", font=("Segoe UI", 11))
        self.entrada.pack(side="left", fill="x", expand=True, ipady=5)
        self.entrada.bind("<Return>", lambda e: self.enviar())
        tk.Button(fila, text="Enviar", command=self.enviar, bg=CEREZA, fg=BLANCO,
                  relief="flat", padx=10).pack(side="right", padx=(6, 0))
        self.txt_chat = self._texto(marco)
        self.txt_chat.config(state="disabled")
        self.txt_chat.pack(fill="both", expand=True, pady=6)

    def _chat(self, quien, texto):
        self.txt_chat.config(state="normal")
        self.txt_chat.insert("end", "Tú: " if quien == "tu" else "Casper: ", quien)
        self.txt_chat.insert("end", texto + "\n\n")
        self.txt_chat.config(state="disabled")
        self.txt_chat.see("end")

    def enviar(self, texto=None, hablar=False):
        texto = (texto if texto is not None else self.entrada.get()).strip()
        if not texto or self.ocupado:
            return
        self.entrada.delete(0, "end")
        self.tabs.select(1)
        self._chat("tu", texto)
        self.ocupado, self.estado = True, "pensando"
        self.en_fondo(lambda: responder(texto), lambda r: self._respuesta(texto, r, hablar))

    def _respuesta(self, pregunta, respuesta, hablar):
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
        tk = self.tk
        self.tabs.add(marco, text="Memoria")
        self.busqueda = tk.StringVar()
        self.busqueda.trace_add("write", lambda *a: self.cargar_memoria())
        tk.Label(marco, text="Buscar", bg=FONDO, fg=GRIS,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))
        tk.Entry(marco, textvariable=self.busqueda, bg=FONDO_2, fg=BLANCO,
                 insertbackground=BLANCO, relief="flat",
                 font=("Segoe UI", 11)).pack(fill="x", pady=(0, 6), ipady=5)
        # Lista con scroll: un Frame dentro de un Canvas con Scrollbar.
        cont = tk.Frame(marco, bg=FONDO)
        cont.pack(fill="both", expand=True)
        lienzo = self.lienzo_mem = tk.Canvas(cont, bg=FONDO, highlightthickness=0)
        barra = tk.Scrollbar(cont, orient="vertical", command=lienzo.yview)
        lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lienzo.pack(side="left", fill="both", expand=True)
        self.lista_mem = tk.Frame(lienzo, bg=FONDO)
        ventana = lienzo.create_window((0, 0), window=self.lista_mem, anchor="nw")
        self.lista_mem.bind("<Configure>",
                            lambda e: lienzo.configure(scrollregion=lienzo.bbox("all")))
        lienzo.bind("<Configure>", lambda e: lienzo.itemconfigure(ventana, width=e.width))
        # La rueda del ratón solo mueve esta lista mientras el puntero está encima.
        lienzo.bind("<Enter>", lambda e: lienzo.bind_all(
            "<MouseWheel>", lambda ev: lienzo.yview_scroll(-ev.delta // 120, "units")))
        lienzo.bind("<Leave>", lambda e: lienzo.unbind_all("<MouseWheel>"))

    def cargar_memoria(self):
        tk = self.tk
        for w in self.lista_mem.winfo_children():
            w.destroy()
        hechos = filtrar_hechos(memoria.listar_hechos(), self.busqueda.get())
        if not hechos:
            tk.Label(self.lista_mem, text="Nada por aquí. En el chat: recuerda que …",
                     bg=FONDO, fg=GRIS, font=("Segoe UI", 10)).pack(anchor="w")
        for pos, texto in hechos:
            fila = tk.Frame(self.lista_mem, bg=FONDO_2)
            fila.pack(fill="x", pady=2)
            tk.Button(fila, text="olvidar", bg=FONDO_2, fg=CEREZA, relief="flat",
                      command=lambda p=pos: self.olvidar(p)).pack(side="right", padx=4)
            tk.Label(fila, text=texto, bg=FONDO_2, fg=BLANCO, anchor="w", justify="left",
                     wraplength=320, font=("Segoe UI", 10)).pack(side="left", padx=8, pady=4)

    def olvidar(self, posicion):
        memoria.borrar_hecho(posicion)
        self.cargar_memoria()

    # -- pie --
    def toggle_cerebro(self):
        self.lbl_cerebro.config(text=etiqueta_proveedor(alternar_proveedor()))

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
