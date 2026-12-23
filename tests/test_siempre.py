# Pruebas de la Fase 11: atajo global y arranque con Windows, con dobles de
# user32 y del registro (en CI no se registra ningún atajo ni se toca HKCU).
import os
import threading

import siempre


def test_parsear_atajo():
    assert siempre.parsear_atajo("Ctrl+Alt+C") == (0x2 | 0x1, ord("C"))
    assert siempre.parsear_atajo(" ctrl + shift + f12 ") == (0x2 | 0x4, 0x7B)
    assert siempre.parsear_atajo("Win+Espacio") == (0x8, 0x20)
    assert siempre.parsear_atajo("control+ctrl+1") == (0x2, ord("1"))
    for malo in ("C", "Ctrl+", "Ctrl+Alt", "Hyper+C", "Ctrl+ñ", "Ctrl+F25", "", None):
        assert siempre.parsear_atajo(malo) is None, malo


class FakeUser32:
    # Entrega un WM_HOTKEY y luego cierra el bucle, como haría WM_QUIT.
    def __init__(self, registra=True):
        self.registra, self.llamadas, self.mensajes = registra, [], [siempre.WM_HOTKEY]

    def RegisterHotKey(self, hwnd, ident, mods, vk):
        self.llamadas.append(("registrar", mods, vk))
        return 1 if self.registra else 0

    def GetMessageW(self, ref, hwnd, a, b):
        if not self.mensajes:
            return 0
        ref._obj.message = self.mensajes.pop(0)
        return 1

    def UnregisterHotKey(self, hwnd, ident):
        self.llamadas.append(("quitar",))

    def PostThreadMessageW(self, hilo, msg, w, l):
        self.llamadas.append(("post", msg))


def test_atajo_registrado_llama_y_se_suelta():
    user32, pulsado = FakeUser32(), threading.Event()
    assert siempre.registrar_atajo("Ctrl+Alt+C", pulsado.set, user32=user32) is None
    assert pulsado.wait(2)
    assert user32.llamadas[0] == ("registrar", 0x3 | siempre.MOD_NOREPEAT, ord("C"))
    siempre.quitar_atajo()
    assert ("post", siempre.WM_QUIT) in user32.llamadas and siempre._atajo["hilo"] is None


def test_atajo_ocupado_o_invalido_lo_dice():
    error = siempre.registrar_atajo("Ctrl+Alt+C", lambda: None, user32=FakeUser32(registra=False))
    assert "otra app" in error and siempre._atajo["hilo"] is None
    user32 = FakeUser32()
    assert "no es un atajo válido" in siempre.registrar_atajo("Hyper+C", lambda: None, user32=user32)
    assert user32.llamadas == []


class FakeReg:
    HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = "HKCU", 2, 1

    def __init__(self, roto=False):
        self.valores, self.roto = {}, roto

    def OpenKey(self, raiz, ruta, reservado, acceso):
        if self.roto:
            raise PermissionError("acceso denegado")
        assert (raiz, ruta) == ("HKCU", siempre.CLAVE_RUN)
        reg = self

        class Clave:
            def __enter__(self):
                return reg

            def __exit__(self, *a):
                return False
        return Clave()

    def SetValueEx(self, clave, nombre, reservado, tipo, valor):
        self.valores[nombre] = valor

    def DeleteValue(self, clave, nombre):
        if nombre not in self.valores:
            raise FileNotFoundError(nombre)
        del self.valores[nombre]


def test_autoarranque_se_enciende_y_apaga_solo_a_peticion():
    assert __import__("preferencias").DEFECTO["autoarranque"] is False  # apagado por defecto
    reg = FakeReg()
    assert siempre.poner_autoarranque(False, reg=reg) is None  # apagar sin valor previo no falla
    assert siempre.poner_autoarranque(True, reg=reg) is None
    comando = reg.valores["Casper"]
    assert comando.endswith("--bandeja") and os.path.join("src", "cara.py") in comando
    assert siempre.poner_autoarranque(False, reg=reg) is None and reg.valores == {}
    assert "no dejó" in siempre.poner_autoarranque(True, reg=FakeReg(roto=True))


def test_comando_arranque_prefiere_pythonw(tmp_path):
    python = tmp_path / "python.exe"
    python.write_text("")
    assert f'"{python}"' in siempre.comando_arranque(str(python))
    (tmp_path / "pythonw.exe").write_text("")
    assert f'"{tmp_path / "pythonw.exe"}"' in siempre.comando_arranque(str(python))
