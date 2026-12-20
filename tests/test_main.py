"""Pruebas para Casper. Se ejecutan con: python -m pytest

Cada prueba comprueba que una parte pequeña del programa hace lo que
debería. Si alguna falla, pytest dice exactamente cuál y por qué.
"""
import os
import re
import sys

# Agrega la carpeta src al path para poder importar main.py
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import main
import pytest
import requests
import web


def test_strip_accents():
    assert main.strip_accents("Quién") == "Quien"
    assert main.strip_accents("canción") == "cancion"
    # Sin acentos no cambia nada
    assert main.strip_accents("hola") == "hola"


def test_normalize_text():
    assert main.normalize_text("¿Quién eres?") == "quien eres"
    assert main.normalize_text("  HOLA!!!  ") == "hola"
    assert main.normalize_text("Salir") == "salir"


def test_process_message_exact():
    assert main.process_message("hola") == "Hola. ¿En que puedo ayudarte?"
    assert main.process_message("quien eres") == "Soy Casper, tu asistente personal"
    assert main.process_message("salir") == "salir"


def test_process_message_prefix():
    # "que dia es hoy" no es un comando exacto,
    # pero empieza con "que dia es" y debe funcionar igual.
    assert main.process_message("que dia es hoy").startswith("Hoy es")
    assert main.process_message("que hora es por favor").startswith("Son las")


def test_process_message_unknown(monkeypatch):
    # "dime un chiste" ahora SÍ es un comando; usamos otra frase desconocida.
    # Sin cerebro disponible, la respuesta es la de siempre.
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    assert main.process_message("dime un poema") == main.RESPUESTA_DESCONOCIDA


def test_cmd_hora_format():
    # La hora debe tener el formato "Son las HH:MM"
    assert re.fullmatch(r"Son las \d{2}:\d{2}", main.cmd_hora())


def test_cmd_abrir_known_site(monkeypatch):
    # monkeypatch reemplaza webbrowser.open por una función falsa,
    # así la prueba no abre un navegador de verdad.
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.cmd_abrir("youtube") == "Abriendo youtube..."
    assert opened == ["https://www.youtube.com"]


def test_cmd_abrir_unknown_site_uses_google(monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.cmd_abrir("stack overflow") == "Abriendo stack overflow..."
    assert opened == ["https://www.google.com/search?q=stack+overflow"]


def test_cmd_abrir_without_argument():
    assert main.cmd_abrir("") == "¿Qué sitio quieres que abra?"


def test_process_message_with_argument(monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.process_message("abrir github") == "Abriendo github..."
    assert opened == ["https://github.com"]


def test_cmd_fecha_en_espanol():
    # El dia debe salir en español sin importar el idioma del sistema.
    from datetime import datetime
    esperado = main.DIAS_ES[datetime.now().weekday()]
    respuesta = main.cmd_fecha()
    assert esperado in respuesta
    assert respuesta.startswith("Hoy es ")


def test_fuzzy_match_typos():
    # Typos comunes deben resolverse al comando correcto.
    assert main.process_message("holaa") == "Hola. ¿En que puedo ayudarte?"
    assert main.process_message("ola") == "Hola. ¿En que puedo ayudarte?"
    assert main.process_message("que ora es").startswith("Son las")


def test_fuzzy_match_rejects_gibberish():
    # Texto sin parecido a ningun comando sigue siendo desconocido.
    assert main.process_message("xyz") == main.RESPUESTA_DESCONOCIDA
    assert main.process_message("qwerty") == main.RESPUESTA_DESCONOCIDA


def test_fuzzy_match_arg_command(monkeypatch):
    # Typos en la primera palabra de un comando con argumento tambien funcionan.
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.process_message("avrir youtube") == "Abriendo youtube..."
    assert opened == ["https://www.youtube.com"]


# --- Fase 2: control del sistema ---

def _reset_confirmacion():
    main._confirmacion_pendiente["nombre"] = None
    main._confirmacion_pendiente["funcion"] = None


def test_cmd_estado(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(main.psutil, "cpu_percent", lambda interval=1: 42.0)
    monkeypatch.setattr(main.psutil, "virtual_memory",
                        lambda: SimpleNamespace(percent=55.0, used=4 * 1024**3, total=8 * 1024**3))
    monkeypatch.setattr(main.psutil, "disk_usage", lambda unidad: SimpleNamespace(percent=70.0))
    respuesta = main.cmd_estado()
    assert "42.0" in respuesta and "55.0" in respuesta and "70.0" in respuesta


def test_cmd_captura(monkeypatch):
    from types import SimpleNamespace
    guardadas = []
    fake_imagen = SimpleNamespace(save=lambda nombre: guardadas.append(nombre))
    monkeypatch.setattr(main.ImageGrab, "grab", lambda: fake_imagen)
    respuesta = main.cmd_captura()
    assert len(guardadas) == 1 and guardadas[0].endswith(".png")
    assert guardadas[0] in respuesta


def test_cmd_abrir_app(monkeypatch):
    lanzadas = []
    monkeypatch.setattr(main.os, "name", "nt")
    monkeypatch.setattr(main.subprocess, "Popen", lambda exe: lanzadas.append(exe))
    assert main.cmd_abrir_app("notepad") == "Abriendo notepad..."
    assert lanzadas == ["notepad.exe"]
    assert "No conozco" in main.cmd_abrir_app("photoshop")
    assert "Qué aplicación" in main.cmd_abrir_app("")


class _Altavoces:
    # Endpoint de volumen de Windows simulado (la interfaz de pycaw).
    def __init__(self, nivel=0.46, silencio=0, ignora=False):
        self.nivel, self.silencio, self.ignora = nivel, silencio, ignora

    def GetMasterVolumeLevelScalar(self):
        return self.nivel

    def SetMasterVolumeLevelScalar(self, v, _ctx):
        if not self.ignora:
            self.nivel = v

    def GetMute(self):
        return self.silencio

    def SetMute(self, m, _ctx):
        if not self.ignora:
            self.silencio = m


def _altavoces(monkeypatch, **kw):
    a = _Altavoces(**kw)
    monkeypatch.setattr(main, "_altavoces", lambda: a)
    return a


def test_volumen_a_un_porcentaje_exacto_y_verificado(monkeypatch):
    a = _altavoces(monkeypatch, nivel=0.34, silencio=1)
    assert main.cmd_volumen("100") == "Volumen del sistema: 100% (antes 34%, comprobado)."
    assert a.nivel == 1.0 and a.silencio == 0  # subir en silencio no se oiría: se quita
    assert main.cmd_volumen("40%") == "Volumen del sistema: 40% (antes 100%, comprobado)."
    assert main.process_message("volumen 75") == "Volumen del sistema: 75% (antes 40%, comprobado)."


def test_volumen_subir_bajar_y_limites(monkeypatch):
    a = _altavoces(monkeypatch, nivel=0.95)
    assert "100%" in main.cmd_volumen("subir")  # no pasa de 100
    a.nivel = 0.05
    assert "0%" in main.cmd_volumen("bajar")
    assert "Uso" in main.cmd_volumen("turbo")


def test_volumen_nunca_afirma_un_cambio_que_no_ocurrio(monkeypatch):
    # El fallo del 8 dic: dijo «le subí el volumen» y no cambió nada.
    _altavoces(monkeypatch, nivel=0.34, ignora=True)
    r = main.cmd_volumen("100")
    assert r.startswith("ERROR") and "quedó en 34%" in r


def test_volumen_sin_acceso_al_audio_lo_dice(monkeypatch):
    r = main.cmd_volumen("50")  # el conftest bloquea los altavoces reales
    assert r.startswith("ERROR: no pude controlar el volumen del sistema")


def test_silenciar_y_activar(monkeypatch):
    a = _altavoces(monkeypatch)
    assert main.cmd_volumen("silenciar") == "Sistema silenciado (comprobado)."
    assert a.silencio == 1
    assert "activado" in main.cmd_volumen("activar") and a.silencio == 0


def test_cmd_bloquear_windows(monkeypatch):
    from types import SimpleNamespace
    bloqueos = []
    fake_user32 = SimpleNamespace(LockWorkStation=lambda: bloqueos.append(True))
    monkeypatch.setattr(main.os, "name", "nt")
    monkeypatch.setattr(main.ctypes, "windll", SimpleNamespace(user32=fake_user32), raising=False)
    assert main.cmd_bloquear() == "Equipo bloqueado."
    assert bloqueos == [True]


def test_confirmacion_apagar_si(monkeypatch):
    _reset_confirmacion()
    monkeypatch.setattr(main.os, "name", "nt")
    ejecutados = []
    monkeypatch.setattr(main.os, "system", lambda cmd: ejecutados.append(cmd))
    assert "Seguro" in main.cmd_apagar()
    assert "5 segundos" in main.cmd_si()
    assert ejecutados == ["shutdown /s /t 5"]
    # Después de confirmar no queda nada pendiente
    assert main.cmd_si() == "No hay nada que confirmar."


def test_confirmacion_apagar_no():
    _reset_confirmacion()
    main.cmd_apagar()
    assert main.cmd_no() == "Cancelado."
    assert main.cmd_si() == "No hay nada que confirmar."


def test_dispatch_abrir_app_gana_a_abrir(monkeypatch):
    # "abrir app notepad" debe ir a cmd_abrir_app, no a cmd_abrir.
    lanzadas = []
    monkeypatch.setattr(main.os, "name", "nt")
    monkeypatch.setattr(main.subprocess, "Popen", lambda exe: lanzadas.append(exe))
    assert main.process_message("abrir app notepad") == "Abriendo notepad..."
    assert lanzadas == ["notepad.exe"]


def test_dispatch_abrir_sitio_sigue_funcionando(monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.process_message("abrir youtube") == "Abriendo youtube..."
    assert opened == ["https://www.youtube.com"]


def test_captura_recuerda_ruta(monkeypatch, tmp_path):
    from types import SimpleNamespace
    monkeypatch.chdir(tmp_path)
    main._ultima_captura["ruta"] = None
    fake_imagen = SimpleNamespace(save=lambda ruta: None)
    monkeypatch.setattr(main.ImageGrab, "grab", lambda: fake_imagen)
    respuesta = main.cmd_captura()
    ruta = main._ultima_captura["ruta"]
    assert ruta is not None and os.path.isabs(ruta)
    assert ruta in respuesta


def test_donde_captura():
    main._ultima_captura["ruta"] = None
    assert "ninguna captura" in main.cmd_donde_captura()
    main._ultima_captura["ruta"] = "/tmp/captura_x.png"
    assert "/tmp/captura_x.png" in main.cmd_donde_captura()
    # La frase exacta del usuario también debe funcionar (vía fuzzy matching)
    assert "/tmp/captura_x.png" in main.process_message("donde guardaste esa captura")


# --- Comandos nuevos: normalización que conserva caracteres ---

def test_normalize_preserva_caracteres_matematicos():
    # Los caracteres con significado para "calcular" no se eliminan.
    assert main.normalize_text("calcular 3.5 * (2 + 1)") == "calcular 3.5 * (2 + 1)"
    # Pero la decoración sí se sigue limpiando.
    assert main.normalize_text("¡¡hola!!!") == "hola"


def test_cmd_calcular():
    assert main.cmd_calcular("2 + 3 * 4") == "14"
    assert main.cmd_calcular("(10 - 4) / 2") == "3.0"
    assert main.cmd_calcular("2 ** 10") == "1024"
    assert main.cmd_calcular("3.5 * 2") == "7.0"
    assert main.cmd_calcular("3,5 * 2") == "7.0"  # coma decimal española
    assert main.cmd_calcular("") == "¿Qué quieres calcular? Ejemplo: calcular 15 * 3 + 2"
    assert main.cmd_calcular("1 / 0") == "No puedo dividir por cero."


def test_cmd_calcular_rechaza_codigo():
    # Un intento de inyección de código debe ser rechazado, no ejecutado.
    assert "Solo puedo calcular" in main.cmd_calcular("__import__('os').system('x')")
    assert "Solo puedo calcular" in main.cmd_calcular("open('/etc/passwd').read()")


def test_cmd_chiste():
    assert main.cmd_chiste() in main.CHISTES


def test_cmd_dado_moneda_azar():
    for _ in range(20):
        assert 1 <= int(main.cmd_dado().split(": ")[1]) <= 6
        assert main.cmd_moneda().split(": ")[1] in ("cara", "sello")
        assert 1 <= int(main.cmd_azar("1 10").split(": ")[1]) <= 10
    assert "Uso" in main.cmd_azar("10")
    assert "mayor" in main.cmd_azar("10 1")


def test_notas_flujo_completo(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert main.cmd_nota("") == "¿Qué quieres anotar? Ejemplo: nota comprar leche"
    assert main.cmd_nota("comprar leche") == "Nota 1 guardada."
    assert main.cmd_nota("llamar al banco") == "Nota 2 guardada."
    listado = main.cmd_ver_notas()
    assert "comprar leche" in listado and "llamar al banco" in listado
    assert "Nota borrada" in main.cmd_borrar_nota("1")
    assert "comprar leche" not in main.cmd_ver_notas()
    assert "Uso" in main.cmd_borrar_nota("99")
    assert "Uso" in main.cmd_borrar_nota("abc")


def test_notas_persisten_en_disco(monkeypatch, tmp_path):
    import json
    monkeypatch.chdir(tmp_path)
    main.cmd_nota("persistencia real")
    with open("notas.json", encoding="utf-8") as f:
        datos = json.load(f)
    assert datos[0]["texto"] == "persistencia real"


def test_tareas_flujo_completo(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert main.cmd_tarea("estudiar") == "Tarea 1 agregada."
    assert main.cmd_tarea("hacer ejercicio") == "Tarea 2 agregada."
    listado = main.cmd_ver_tareas()
    assert "[ ]" in listado and "estudiar" in listado
    assert "completada" in main.cmd_completar_tarea("1")
    assert "[x]" in main.cmd_ver_tareas()
    assert "Uso" in main.cmd_completar_tarea("99")


def test_cmd_bateria(monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setattr(main.psutil, "sensors_battery", lambda: None)
    assert "batería" in main.cmd_bateria()
    monkeypatch.setattr(main.psutil, "sensors_battery",
                        lambda: SimpleNamespace(percent=80, power_plugged=True))
    assert main.cmd_bateria() == "Batería: 80% (cargando)"


def test_cmd_temporizador_invalido():
    assert "Uso" in main.cmd_temporizador("")
    assert "Uso" in main.cmd_temporizador("abc")
    assert "Uso" in main.cmd_temporizador("-5")


def test_cmd_temporizador_valido(monkeypatch):
    creados = []
    class FakeTimer:
        def __init__(self, segundos, funcion):
            creados.append((segundos, funcion))
        def start(self):
            pass
    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    assert main.cmd_temporizador("5") == "Temporizador de 5 minutos iniciado."
    assert creados[0][0] == 300


def test_cmd_ayuda_lista_comandos():
    ayuda = main.cmd_ayuda()
    for palabra in ["calcular", "nota", "tarea", "abrir", "chiste", "temporizador"]:
        assert palabra in ayuda


def test_cmd_limpiar(monkeypatch):
    monkeypatch.setattr(main.os, "system", lambda cmd: None)
    assert main.cmd_limpiar() == ""


def test_dispatch_calcular_y_nota(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert main.process_message("calcular 6 * 7") == "42"
    assert main.process_message("nota probar dispatch") == "Nota 1 guardada."
    assert "probar dispatch" in main.process_message("ver notas")


# --- Normalización máxima: tokens, muletillas, números en palabras ---

def test_tokenizar():
    assert main.tokenizar(main.normalize_text("por favor dime qué hora es")) == ["dime", "hora"]
    assert main.tokenizar(main.normalize_text("quiero ver mis notas")) == ["ver", "nota"]
    # "si" y "no" nunca son muletillas: son comandos sensibles.
    assert main.tokenizar("si") == ["si"]
    assert main.tokenizar("no") == ["no"]


def test_normalize_letras_repetidas_y_numeros_pegados():
    assert main.normalize_text("holaaaa") == "hola"
    assert main.normalize_text("temporizador1") == "temporizador 1"
    # Pero los números con ceros repetidos no se tocan.
    assert main.normalize_text("1000") == "1000"


def test_prefijo_respeta_limite_de_palabra():
    # "simple" empieza con "si", pero NO debe disparar la confirmación.
    assert main.process_message("simple") == main.RESPUESTA_DESCONOCIDA
    assert main.process_message("sistema") == main.RESPUESTA_DESCONOCIDA


def test_tokens_ignoran_orden_y_muletillas(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # sin el notas.json real del repo
    assert main.process_message("por favor dime qué hora es").startswith("Son las")
    assert "notas" in main.process_message("quiero ver mis notas").lower()
    # "holaaaa" se normaliza a "hola" antes de buscar (flujo real de main()).
    assert main.process_message(main.normalize_text("holaaaa")) == "Hola. ¿En que puedo ayudarte?"


def test_tokens_con_sinonimos_y_numeros(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    main.cmd_nota("nota uno")
    main.cmd_nota("nota dos")
    # Sinónimo + número en palabras + orden alterado.
    assert "Nota borrada" in main.process_message("por favor elimina la primera nota")
    assert "nota dos" in main.cmd_ver_notas()
    assert "nota uno" not in main.cmd_ver_notas()


def test_abrir_limpia_muletillas(monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.process_message("abrir el whatsapp por favor") == "Abriendo whatsapp..."
    assert opened == ["https://web.whatsapp.com"]


def test_sinonimo_en_dispatch(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    main.cmd_nota("nota para eliminar")
    # "eliminar" no existe como comando, pero el sinónimo lo resuelve.
    assert "Nota borrada" in main.process_message("eliminar nota 1")
    assert main.cmd_ver_notas() == "No tienes notas guardadas."


def test_respuesta_desconocida_sugiere_ayuda():
    assert "ayuda" in main.RESPUESTA_DESCONOCIDA
    assert main.process_message("dime un poema") == main.RESPUESTA_DESCONOCIDA


def test_cmd_resumen(monkeypatch, tmp_path):
    from types import SimpleNamespace
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.psutil, "sensors_battery",
                        lambda: SimpleNamespace(percent=80, power_plugged=False))
    # Fase 8: el informe trae clima y dólar (falsos aquí, sin internet).
    monkeypatch.setattr(main, "cmd_clima",
                        lambda ciudad: "Bogotá, Colombia: 16°C, nublado, humedad 70%, viento 5 km/h")
    monkeypatch.setattr(main, "cmd_dolar", lambda: "1 USD = 4.000 COP")
    main.cmd_tarea("estudiar redes")
    main.cmd_nota("recordatorio")
    main.cmd_recordar("llamar al banco en 60 minutos")
    from datetime import datetime as _dt
    class _Tarde(_dt):  # las 3 de la tarde, para que el saludo sea predecible
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 5, 15, 0)
    monkeypatch.setattr(main, "datetime", _Tarde)
    resumen = main.cmd_resumen()
    assert resumen.startswith("Buenas tardes. Hoy es")
    assert "Buenos días" not in resumen
    assert "1 tarea(s) pendiente(s)" in resumen
    assert "1 nota(s)" in resumen
    assert "80%" in resumen
    assert "estudiar redes" in resumen
    assert "16°C" in resumen
    assert "1 USD = 4.000 COP" in resumen
    assert "1 recordatorio(s) pendiente(s)" in resumen


def test_cmd_resumen_sin_internet(monkeypatch, tmp_path):
    # Fase 8: sin internet el informe sale igual, solo sin clima ni dólar.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.psutil, "sensors_battery", lambda: None)
    def _boom(*a):
        raise Exception("sin internet")
    monkeypatch.setattr(main, "cmd_clima", _boom)
    monkeypatch.setattr(main, "cmd_dolar", _boom)
    resumen = main.cmd_resumen()
    assert "Hoy es" in resumen
    assert "Clima" not in resumen
    assert "Dólar" not in resumen


def test_modo_briefing_guarda_informe(monkeypatch, tmp_path, capsys):
    # Fase 8: "python src/main.py --briefing" genera el informe, lo
    # guarda en briefing.txt y sale sin abrir el bucle interactivo.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["main.py", "--briefing"])
    monkeypatch.setattr(main.psutil, "sensors_battery", lambda: None)
    monkeypatch.setattr(main, "cmd_clima", lambda ciudad: "Bogotá: 16°C, nublado")
    monkeypatch.setattr(main, "cmd_dolar", lambda: "1 USD = 4.000 COP")
    def _nunca_pedir_entrada(prompt):
        raise AssertionError("el modo --briefing no debe pedir entrada")
    monkeypatch.setattr("builtins.input", _nunca_pedir_entrada)
    main.main()
    guardado = (tmp_path / "briefing.txt").read_text(encoding="utf-8")
    assert "Hoy es" in guardado
    assert "16°C" in guardado
    assert "Hoy es" in capsys.readouterr().out


def test_informe_pendiente_se_muestra_una_vez(monkeypatch, tmp_path, capsys):
    # Fase 8: al arrancar, el informe de hoy se muestra una sola vez.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "briefing.txt").write_text("Buenos días. Hoy es lunes.", encoding="utf-8")
    main._mostrar_informe_pendiente()
    salida = capsys.readouterr().out
    assert "Tu informe de esta mañana" in salida
    assert "Buenos días. Hoy es lunes." in salida
    assert not (tmp_path / "briefing.txt").exists()
    main._mostrar_informe_pendiente()
    assert capsys.readouterr().out == ""


def test_informe_viejo_no_se_muestra(monkeypatch, tmp_path, capsys):
    # Fase 8: un informe de ayer está caducado: se borra sin mostrar.
    import time
    monkeypatch.chdir(tmp_path)
    ruta = tmp_path / "briefing.txt"
    ruta.write_text("Buenos días. Ayer.", encoding="utf-8")
    ayer = time.time() - 86400
    os.utime(ruta, (ayer, ayer))
    main._mostrar_informe_pendiente()
    assert capsys.readouterr().out == ""
    assert not ruta.exists()


def test_cmd_wikipedia_ok(monkeypatch):
    import json
    class FakeResp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self):
            return json.dumps({"extract": "Python es un lenguaje de programación."}).encode()
    monkeypatch.setattr(main.urllib.request, "urlopen", lambda req, timeout=10: FakeResp())
    assert main.cmd_wikipedia("python") == "Python es un lenguaje de programación."
    assert main.cmd_wikipedia("") == "¿Qué quieres buscar? Ejemplo: wikipedia agujeros negros"


def test_cmd_wikipedia_falla_con_gracia(monkeypatch):
    def _boom(req, timeout=10):
        raise Exception("sin internet")
    monkeypatch.setattr(main.urllib.request, "urlopen", _boom)
    assert "No encontré nada" in main.cmd_wikipedia("xyz123")


def test_sites_nuevos(monkeypatch):
    opened = []
    monkeypatch.setattr(main.webbrowser, "open", lambda url: opened.append(url))
    assert main.process_message("abrir gmail") == "Abriendo gmail..."
    assert opened == ["https://mail.google.com"]


def test_ayuda_menciona_nuevo():
    ayuda = main.cmd_ayuda()
    assert "resumen" in ayuda and "wikipedia" in ayuda


def test_typo_por_palabra():
    # "elmina" no existe, pero se corrige a "elimina" -> "borrar".
    tokens = main.tokenizar(main.normalize_text("porfavor elmina la segunda nota"))
    assert tokens == ["borrar", "2", "nota"]


def test_typo_por_palabra_en_dispatch(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    main.cmd_nota("nota uno")
    main.cmd_nota("nota dos")
    assert "Nota borrada: nota dos" in main.process_message("porfavor elmina la segunda nota")
    assert "nota dos" not in main.cmd_ver_notas()


def test_frases_reescritas():
    # "mis notas" se reduce a [nota]; sin FRASES caería en "agregar nota".
    assert main.process_message("mis notas") == main.cmd_ver_notas()
    assert main.process_message("mis tareas") == main.cmd_ver_tareas()


# --- Fase 3 (cierre): recordatorios ---

def test_cmd_recordar_minutos(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    timers = []
    class FakeTimer:
        def __init__(self, s, f): timers.append((s, f))
        def start(self): pass
    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    r = main.process_message("recuerdame llamar al banco en 30 minutos")
    assert "30 minuto(s)" in r and "llamar al banco" in r
    assert timers and abs(timers[0][0] - 1800) < 5
    import json
    with open("recordatorios.json", encoding="utf-8") as f:
        assert json.load(f)[0]["texto"] == "llamar al banco"


def test_cmd_recordar_horas(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    timers = []
    class FakeTimer:
        def __init__(self, s, f): timers.append(s)
        def start(self): pass
    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    assert "2 hora(s)" in main.process_message("recuerdame regar plantas en 2 horas")
    assert abs(timers[0] - 7200) < 5


def test_cmd_recordar_invalido(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert "Uso" in main.cmd_recordar("llamar sin tiempo")
    assert "Uso" in main.cmd_recordar("")
    assert "Qué quieres que te recuerde" in main.cmd_recordar("en 10 minutos")


def test_ver_y_cancelar_recordatorios(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert main.cmd_ver_recordatorios() == "No tienes recordatorios pendientes."
    timers = []
    class FakeTimer:
        def __init__(self, s, f): pass
        def start(self): pass
    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    main.process_message("recuerdame primero en 10 minutos")
    main.process_message("recuerdame segundo en 20 minutos")
    assert "primero" in main.cmd_ver_recordatorios()
    assert "cancelado" in main.cmd_cancelar_recordatorio("1").lower()
    assert "primero" not in main.cmd_ver_recordatorios()
    assert "Uso" in main.cmd_cancelar_recordatorio("99")


def test_disparar_recordatorio_limpia(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    recs = [{"id": 1, "texto": "aviso", "timestamp": 9999999999}]
    main._guardar_json(main.RECORDATORIOS_PATH, recs)
    main._disparar_recordatorio(1)
    assert "¡Recordatorio! aviso" in capsys.readouterr().out
    assert main._cargar_json(main.RECORDATORIOS_PATH, []) == []
    # Cancelado antes de sonar: no hace nada.
    main._disparar_recordatorio(1)
    assert capsys.readouterr().out == ""


def test_saludo_hora_por_franjas():
    assert main.saludo_hora(5) == main.saludo_hora(11) == "Buenos días"
    assert main.saludo_hora(12) == main.saludo_hora(18) == "Buenas tardes"
    assert main.saludo_hora(19) == main.saludo_hora(0) == main.saludo_hora(4) == "Buenas noches"


def test_disparar_recordatorio_llama_al_hook(monkeypatch, tmp_path, capsys):
    # La cara conecta _AVISO_RECORDATORIO; la CLI sigue imprimiendo igual.
    monkeypatch.chdir(tmp_path)
    avisos = []
    monkeypatch.setattr(main, "_AVISO_RECORDATORIO", avisos.append)
    main._guardar_json(main.RECORDATORIOS_PATH, [{"id": 1, "texto": "aviso", "timestamp": 9999999999}])
    main._disparar_recordatorio(1)
    assert avisos == ["aviso"]
    assert "¡Recordatorio! aviso" in capsys.readouterr().out
    assert main._cargar_json(main.RECORDATORIOS_PATH, []) == []  # se guarda antes del hook
    main._disparar_recordatorio(1)  # cancelado/ya sonado: el hook no se llama
    assert avisos == ["aviso"]


def test_sin_altavoces_el_recordatorio_suena_igual(monkeypatch, tmp_path, capsys):
    # Fase 10: el runner del CI no tiene sonido y winsound.Beep lanza
    # RuntimeError. Antes eso cortaba el disparo y el recordatorio se perdía.
    from types import SimpleNamespace

    def _beep_roto(frecuencia, duracion):
        raise RuntimeError("Failed to beep")
    monkeypatch.setattr(main, "winsound", SimpleNamespace(Beep=_beep_roto))
    monkeypatch.chdir(tmp_path)
    avisos = []
    monkeypatch.setattr(main, "_AVISO_RECORDATORIO", avisos.append)
    main._guardar_json(main.RECORDATORIOS_PATH, [{"id": 1, "texto": "aviso", "timestamp": 9999999999}])
    main._disparar_recordatorio(1)
    assert "¡Recordatorio! aviso" in capsys.readouterr().out
    assert main._cargar_json(main.RECORDATORIOS_PATH, []) == [] and avisos == ["aviso"]
    main._pitar()  # el temporizador usa el mismo pitido: tampoco revienta


def test_reprogramar_anuncia_vencidos(monkeypatch, tmp_path, capsys):
    import time
    monkeypatch.chdir(tmp_path)
    timers = []
    class FakeTimer:
        def __init__(self, s, f): timers.append(s)
        def start(self): pass
    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    main._guardar_json(main.RECORDATORIOS_PATH, [
        {"id": 1, "texto": "vencido", "timestamp": time.time() - 60},
        {"id": 2, "texto": "futuro", "timestamp": time.time() + 600},
    ])
    main._reprogramar_recordatorios()
    out = capsys.readouterr().out
    assert "Mientras estabas fuera" in out and "vencido" in out
    assert len(timers) == 1  # solo el futuro se reprogramó
    assert [r["id"] for r in main._cargar_json(main.RECORDATORIOS_PATH, [])] == [2]


# --- Fase 4: poderes web ---

class FakeResp:
    def __init__(self, data=None, status=200, bad_json=False):
        self._data = data
        self.status_code = status
        self._bad = bad_json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code}")

    def json(self):
        if self._bad:
            raise ValueError("no json")
        return self._data


def test_web_get_json_ok(monkeypatch):
    monkeypatch.setattr(web.requests, "get",
                        lambda *a, **k: FakeResp({"ok": True}))
    assert web.get_json("https://ejemplo.com/x") == {"ok": True}


def test_web_get_json_errores(monkeypatch):
    def _timeout(*a, **k):
        raise requests.exceptions.Timeout()
    monkeypatch.setattr(web.requests, "get", _timeout)
    with pytest.raises(web.WebError, match="tardó demasiado"):
        web.get_json("https://ejemplo.com/x")

    def _conn(*a, **k):
        raise requests.exceptions.ConnectionError()
    monkeypatch.setattr(web.requests, "get", _conn)
    with pytest.raises(web.WebError, match="No hay conexión"):
        web.get_json("https://ejemplo.com/x")

    monkeypatch.setattr(web.requests, "get",
                        lambda *a, **k: FakeResp(status=404))
    with pytest.raises(web.WebError, match="HTTP 404"):
        web.get_json("https://ejemplo.com/x")

    monkeypatch.setattr(web.requests, "get",
                        lambda *a, **k: FakeResp(bad_json=True))
    with pytest.raises(web.WebError, match="no era JSON"):
        web.get_json("https://ejemplo.com/x")


def _fake_clima(url, params=None, headers=None):
    if "geocoding" in url:
        return {"results": [{"name": "Bogotá", "country": "Colombia",
                             "latitude": 4.6, "longitude": -74.08}]}
    return {"current": {"temperature_2m": 14, "relative_humidity_2m": 80,
                        "weather_code": 3, "wind_speed_10m": 12}}


def test_cmd_clima(monkeypatch):
    monkeypatch.setattr(main, "get_json", _fake_clima)
    r = main.process_message("clima bogota")
    assert "Bogotá" in r and "14" in r and "nublado" in r and "80%" in r
    # "en" es muletilla: "clima en bogota" debe funcionar igual.
    assert "Bogotá" in main.process_message("clima en bogota")
    assert "¿De qué ciudad" in main.cmd_clima("")


def test_cmd_clima_ciudad_no_encontrada(monkeypatch):
    monkeypatch.setattr(main, "get_json", lambda *a, **k: {})
    assert "No encontré" in main.cmd_clima("atlantis")


def test_cmd_clima_sin_internet(monkeypatch):
    def _falla(*a, **k):
        raise web.WebError("sin internet")
    monkeypatch.setattr(main, "get_json", _falla)
    assert main.cmd_clima("bogota") == "sin internet"


def test_cmd_dolar(monkeypatch):
    monkeypatch.setattr(main, "_tasas", lambda base: {"COP": 3285.26})
    assert main.cmd_dolar() == "1 USD = $3.285 COP"


def test_cmd_convertir(monkeypatch):
    monkeypatch.setattr(main, "_tasas",
                        lambda base: {"COP": 3285.26, "USD": 1.0, "EUR": 0.9})
    assert "$328.526" in main.process_message("convertir 100 usd a cop")
    assert "50 USD = 45.00 EUR" in main.process_message("convertir 50 dolares a euros")
    assert "Uso" in main.cmd_convertir("usd a cop")
    assert "Uso" in main.cmd_convertir("")
    assert "3 letras" in main.cmd_convertir("100 us a cop")
    assert "No conozco la moneda 'XXX'" in main.cmd_convertir("100 usd a xxx")


def test_cmd_noticias_hackernews(monkeypatch):
    monkeypatch.delenv("NEWS_API_KEY", raising=False)
    def _fake(url, params=None, headers=None):
        if "topstories" in url:
            return [111, 222]
        return {"title": "Titular " + url.split("/")[-1].replace(".json", "")}
    monkeypatch.setattr(main, "get_json", _fake)
    r = main.process_message("noticias")
    assert "Hacker News" in r and "Titular 111" in r and "Titular 222" in r


def test_cmd_noticias_con_clave(monkeypatch):
    monkeypatch.setenv("NEWS_API_KEY", "clave-falsa")
    monkeypatch.setattr(main, "get_json",
                        lambda *a, **k: {"articles": [{"title": "A"}, {"title": "B"}]})
    r = main.cmd_noticias()
    assert "Titulares de hoy" in r and "- A" in r and "- B" in r


def test_cmd_noticias_sin_internet(monkeypatch):
    monkeypatch.delenv("NEWS_API_KEY", raising=False)
    def _falla(*a, **k):
        raise web.WebError("sin internet")
    monkeypatch.setattr(main, "get_json", _falla)
    assert main.cmd_noticias() == "sin internet"


# --- Fase 5: voz ---

def test_cmd_decir(monkeypatch):
    said = []
    monkeypatch.setattr(main, "hablar", lambda t: said.append(t) or True)
    assert main.cmd_decir("hola mundo") == "hola mundo"
    assert said == ["hola mundo"]
    assert "¿Qué quieres que diga" in main.cmd_decir("")


def test_cmd_voz_toggle():
    main._voz_activa["on"] = False
    assert "desactivada" in main.cmd_voz("")
    assert "activada" in main.cmd_voz("on")
    assert main._voz_activa["on"] is True
    assert "desactivada" in main.cmd_voz("off")
    assert main._voz_activa["on"] is False
    assert "Uso" in main.cmd_voz("quizas")


def test_cmd_escuchar_procesa(monkeypatch):
    monkeypatch.setattr(main, "escuchar", lambda segundos=5: ("que hora es", None))
    r = main.cmd_escuchar()
    assert "Escuché: 'que hora es'" in r and "Son las" in r


def test_cmd_escuchar_error(monkeypatch):
    monkeypatch.setattr(main, "escuchar",
                        lambda segundos=5: (None, "No te entendí, ¿puedes repetir?"))
    assert "No te entendí" in main.cmd_escuchar()


def test_cmd_escuchar_no_recursivo(monkeypatch):
    # Decir "escuchar" por voz no debe volver a escuchar para siempre.
    monkeypatch.setattr(main, "escuchar", lambda segundos=5: ("escuchar", None))
    assert "Ya estoy escuchando" in main.cmd_escuchar()


def test_dispatch_voz(monkeypatch):
    monkeypatch.setattr(main, "hablar", lambda t: True)
    assert main.process_message("decir hola") == "hola"
    assert "activada" in main.process_message("voz on")
    main.process_message("voz off")
    assert "escucha" in main.process_message("ayuda")


# --- Fase 6: cerebro (LLM como última etapa) ---

def test_fallback_llm_texto(monkeypatch):
    # "como estas" no es un comando: el cerebro responde conversando.
    monkeypatch.setattr(main, "responder_llm", lambda *a: "¡Muy bien! ¿Y tú?")
    assert main.process_message("como estas") == "¡Muy bien! ¿Y tú?"


def test_fallback_llm_herramienta(monkeypatch, tmp_path):
    # "deshazte de la primera nota": el cerebro llama a borrar_nota.
    monkeypatch.chdir(tmp_path)
    main.cmd_nota("primera")
    main.cmd_nota("segunda")

    def _cerebro(mensaje, ejecutores, usuario, contexto=None):
        return ejecutores["borrar_nota"](numero=1)

    monkeypatch.setattr(main, "responder_llm", _cerebro)
    # Fase 20: borrar es CONFIRMAR; nada se borra sin el «si» de David.
    assert main.process_message("deshazte de la primera nota").startswith(
        "¿Seguro que quieres borrar la nota 1: «primera»?")
    assert "primera" in main.cmd_ver_notas()
    assert main.process_message("si") == "Nota borrada: primera"
    assert "segunda" in main.cmd_ver_notas()


def test_fallback_llm_sin_cerebro(monkeypatch):
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    assert main.process_message("como estas") == main.RESPUESTA_DESCONOCIDA


def test_determinista_nunca_llama_al_cerebro(monkeypatch):
    # Los comandos que sí coinciden no gastan una llamada al modelo.
    def _cerebro(*a):
        raise AssertionError("el cerebro no debería ser llamado")
    monkeypatch.setattr(main, "responder_llm", _cerebro)
    assert main.process_message("hola") == "Hola. ¿En que puedo ayudarte?"
    assert main.process_message("dime un chiste") in main.CHISTES


def test_ejecutores_llm(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert main.EJECUTORES_LLM["calcular"](expresion="2 + 3") == "5"
    assert main.EJECUTORES_LLM["azar"](minimo=1, maximo=1) == "Número al azar: 1"
    assert "guardada" in main.EJECUTORES_LLM["nota"](texto="comprar leche")
    assert "borrar la nota 1" in main.EJECUTORES_LLM["borrar_nota"](numero=1)
    assert "borrada" in main.cmd_si()
    # recuerdame reconstruye la frase que cmd_recordar ya sabe parsear.
    timers = []
    class FakeTimer:
        def __init__(self, s, f): timers.append(s)
        def start(self): pass
    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    r = main.EJECUTORES_LLM["recuerdame"](texto="llamar", cantidad=30, unidad="minutos")
    assert "30 minuto(s)" in r and timers and abs(timers[0] - 1800) < 5


def test_tokens_no_fabrican_argumentos(monkeypatch, tmp_path):
    # "deshazte de la primera nota" no debe crear una nota "deshazte 1":
    # sin cerebro, la respuesta es "no sé", no una nota inventada.
    monkeypatch.chdir(tmp_path)
    main.cmd_nota("primera")
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    assert main.process_message("deshazte de la primera nota") == main.RESPUESTA_DESCONOCIDA
    assert len(main._cargar_json(main.NOTAS_PATH, [])) == 1


# --- Correcciones tras la prueba con Gemini (Nov 15) ---

def test_si_no_solo_coinciden_exactos(monkeypatch):
    # "no se aun" no es un "no": antes cancelaba por prefijo.
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    assert main.process_message("no se aun") == main.RESPUESTA_DESCONOCIDA
    assert main.process_message("si claro") == main.RESPUESTA_DESCONOCIDA
    # Exactos siguen funcionando.
    assert main.process_message("si") == "No hay nada que confirmar."
    assert main.process_message("no") == "Cancelado."


def test_si_claro_no_confirma_apagado(monkeypatch):
    main.pedir_confirmacion("apagar el equipo", lambda: "APAGANDO")
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    # "si claro" NO debe confirmar: solo "si" exacto confirma.
    assert main.process_message("si claro") == main.RESPUESTA_DESCONOCIDA
    assert main.process_message("si") == "APAGANDO"


def test_correccion_typo_solo_palabras_largas():
    # "di" (2 letras) no debe corregirse a "dia": antes "di SOLO MILLOS
    # LOCAS" respondía con la fecha.
    assert "dia" not in main.tokenizar("di solo millos locas")
    # Las largas sí se corrigen.
    assert "elimina" in main.tokenizar("porfavor elmina la segunda nota") or \
        "borrar" in main.tokenizar("porfavor elmina la segunda nota")


def test_di_no_devuelve_la_fecha(monkeypatch):
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    r = main.process_message("di solo millos locas")
    assert not r.startswith("Hoy es")


# --- Fase 7: memoria ---

def test_cmd_recuerda_hecho(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.memoria, "DB_PATH", str(tmp_path / "casper.db"))
    # main() normaliza antes de procesar, así que el hecho se guarda sin
    # tildes ("naci") — el cerebro lo entiende igual.
    r = main.process_message(main.normalize_text("recuerda que nací en 2007"))
    assert r == "Lo recordaré: naci en 2007"
    assert "naci en 2007" in main.process_message("que sabes de mi")
    assert "Uso" in main.process_message("recuerda llamarme en 10 minutos")
    assert "Olvidado" in main.process_message("olvida 1")
    assert "No me has pedido" in main.process_message("que sabes de mi")


def test_recuerdame_sigue_funcionando(monkeypatch, tmp_path):
    # "recuerda" como memoria no debe romper los recordatorios.
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.memoria, "DB_PATH", str(tmp_path / "casper.db"))
    timers = []

    class FakeTimer:
        def __init__(self, s, f):
            timers.append(s)

        def start(self):
            pass

    monkeypatch.setattr(main.threading, "Timer", FakeTimer)
    assert "30 minuto(s)" in main.process_message("recuerdame llamar en 30 minutos")


def test_memoria_en_el_cerebro(monkeypatch, tmp_path):
    # El caso que falló: "nací en 2007" -> "cuantos años tengo".
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.memoria, "DB_PATH", str(tmp_path / "casper.db"))
    vistos = {}

    def _cerebro(mensaje, ejecutores, usuario, contexto=None):
        vistos["contexto"] = contexto
        if "2007" in str(contexto.get("historial")):
            return "Tienes 19 años."
        return "No lo sé."

    monkeypatch.setattr(main, "responder_llm", _cerebro)
    main.memoria.guardar_turno("usuario", "nací en 2007")
    main.memoria.guardar_turno("casper", "Entendido.")
    assert main.process_message("cuantos años tengo") == "Tienes 19 años."
    assert vistos["contexto"]["historial"][0] == ("usuario", "nací en 2007")


def test_main_guarda_turnos(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(main.memoria, "DB_PATH", str(tmp_path / "casper.db"))
    monkeypatch.setattr(main, "responder_llm", lambda *a: None)
    entradas = iter(["hola", "salir"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(entradas))
    main.main()
    h = main.memoria.obtener_historial(10)
    assert ("usuario", "hola") in h
    assert ("casper", "Hola. ¿En que puedo ayudarte?") in h
