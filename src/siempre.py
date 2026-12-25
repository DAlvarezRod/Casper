# Fase 11: Casper siempre a mano.
# - Atajo global (Ctrl+Alt+C por defecto, configurable): RegisterHotKey de
#   Windows por ctypes, sin dependencias nuevas. Un hilo propio con su bucle
#   de mensajes recibe WM_HOTKEY y llama a al_pulsar (la cara lo encola).
# - Arranque con Windows: un valor en HKCU\...\Run, APAGADO por defecto; solo
#   lo enciende el interruptor de Configuración. Arranca minimizado a la bandeja.
import ctypes
import os
import re
import sys
import threading
from ctypes import wintypes

MODIFICADORES = {"ctrl": 0x2, "control": 0x2, "alt": 0x1, "shift": 0x4, "mayus": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000  # mantener pulsado no dispara en ráfaga
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
TECLAS = {"space": 0x20, "espacio": 0x20}

CLAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOMBRE_RUN = "Casper"
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def parsear_atajo(texto):
    # "Ctrl+Alt+C" -> (modificadores, código de tecla). None si no vale:
    # hace falta al menos un modificador y una tecla (letra, dígito, F1-F24, espacio).
    partes = [p.strip().lower() for p in (texto or "").split("+") if p.strip()]
    if len(partes) < 2:
        return None
    *mods, tecla = partes
    if any(m not in MODIFICADORES for m in mods):
        return None
    if len(tecla) == 1 and tecla.isascii() and tecla.isalnum():
        vk = ord(tecla.upper())
    elif re.fullmatch(r"f([1-9]|1\d|2[0-4])", tecla):
        vk = 0x6F + int(tecla[1:])  # VK_F1 = 0x70
    elif tecla in TECLAS:
        vk = TECLAS[tecla]
    else:
        return None
    modificadores = 0
    for m in mods:
        modificadores |= MODIFICADORES[m]
    return modificadores, vk


_atajo: dict = {"hilo": None, "user32": None}


def registrar_atajo(texto, al_pulsar, user32=None):
    # Devuelve None si quedó registrado, o el motivo honesto si no.
    quitar_atajo()
    combo = parsear_atajo(texto)
    if combo is None:
        return f"«{texto}» no es un atajo válido (ejemplo: Ctrl+Alt+C)."
    if user32 is None:
        try:
            user32 = ctypes.windll.user32
        except AttributeError:
            return "El atajo global solo funciona en Windows."
    listo, estado = threading.Event(), {}

    def bucle():
        # RegisterHotKey ata el atajo a ESTE hilo: el bucle de mensajes vive aquí.
        estado["hilo"] = threading.get_native_id()
        estado["ok"] = bool(user32.RegisterHotKey(None, 1, combo[0] | MOD_NOREPEAT, combo[1]))
        listo.set()
        if not estado["ok"]:
            return
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    al_pulsar()
        finally:
            user32.UnregisterHotKey(None, 1)

    threading.Thread(target=bucle, daemon=True, name="casper-atajo").start()
    listo.wait(2)
    if not estado.get("ok"):
        return f"Windows no dejó registrar {texto}: seguramente otra app ya lo usa. Prueba otro."
    _atajo.update(hilo=estado["hilo"], user32=user32)
    return None


def quitar_atajo():
    if _atajo["hilo"] is not None:
        _atajo["user32"].PostThreadMessageW(_atajo["hilo"], WM_QUIT, 0, 0)
        _atajo.update(hilo=None, user32=None)


# --- Señales desde fuera (el panel de la tablet) ---
# Dos eventos con nombre de Windows, visibles solo en esta sesión. No llevan
# datos ni texto: solo pueden frenar lo que corre o cerrar Casper.
SENALES = {"detener": r"Local\Casper.Detener", "salir": r"Local\Casper.Salir"}
INFINITO = 0xFFFFFFFF


def escuchar_senales(acciones, kernel32=None):
    # acciones: {"detener": función, "salir": función}; las llama un hilo propio
    # (la cara las encola). Devuelve None, o el motivo si Windows no dejó.
    if kernel32 is None:
        try:
            kernel32 = ctypes.WinDLL("kernel32")
        except AttributeError:
            return "Las señales del panel solo funcionan en Windows."
        kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.WaitForMultipleObjects.argtypes = [
            wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE), wintypes.BOOL, wintypes.DWORD]
        kernel32.WaitForMultipleObjects.restype = wintypes.DWORD
    nombres = list(acciones)
    # Reinicio automático y apagadas al nacer: cada señal cuenta una vez.
    eventos = [kernel32.CreateEventW(None, False, False, SENALES[n]) for n in nombres]
    if not all(eventos):
        return "Windows no dejó crear las señales del panel."
    lista = (wintypes.HANDLE * len(eventos))(*eventos)

    def bucle():
        while True:
            i = kernel32.WaitForMultipleObjects(len(eventos), lista, False, INFINITO)
            if i >= len(nombres):
                return  # la espera falló: sin señales, pero Casper sigue
            acciones[nombres[i]]()

    threading.Thread(target=bucle, daemon=True, name="casper-senales").start()
    return None


# --- Arranque con Windows ---

def comando_arranque(python=sys.executable):
    # pythonw: sin consola negra al iniciar sesión. cara.py se va solo a la raíz del repo.
    sin_consola = os.path.join(os.path.dirname(python), "pythonw.exe")
    exe = sin_consola if os.path.exists(sin_consola) else python
    return f'"{exe}" "{os.path.join(RAIZ, "src", "cara.py")}" --bandeja'


def poner_autoarranque(activo, reg=None):
    # Devuelve None si se hizo, o el motivo si Windows no dejó.
    if reg is None:
        try:
            import winreg as reg
        except ImportError:
            return "El arranque automático solo funciona en Windows."
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, CLAVE_RUN, 0, reg.KEY_SET_VALUE) as clave:
            if activo:
                reg.SetValueEx(clave, NOMBRE_RUN, 0, reg.REG_SZ, comando_arranque())
            else:
                try:
                    reg.DeleteValue(clave, NOMBRE_RUN)
                except FileNotFoundError:
                    pass  # ya estaba apagado
    except OSError as e:
        return f"Windows no dejó cambiar el arranque automático ({e})."
    return None
