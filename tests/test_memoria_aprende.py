"""Fase 16: memoria que aprende (episodios por día y preferencias aprendidas).

Nunca contra la API real: el resumen y el bucle usan un post_json simulado,
y la base de datos es la temporal que pone conftest.py.
"""
import json
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pytest

import cara
import cerebro
import main
import memoria
from web import WebError

HOY = date.today()
AYER = (HOY - timedelta(days=1)).isoformat()
ANTEAYER = (HOY - timedelta(days=2)).isoformat()


def _turnos(fecha, *pares):
    # Turnos con fecha: así se fabrican conversaciones de días pasados.
    conn = memoria._conectar()
    try:
        for rol, texto in pares:
            conn.execute("INSERT INTO historial (rol, texto, creado) VALUES (?, ?, ?)",
                         (rol, texto, f"{fecha} 18:00:00"))
        conn.commit()
    finally:
        conn.close()


def _gemini(texto):
    return {"candidates": [{"content": {"parts": [{"text": texto}]}}]}


RESUMEN_AYER = ("RESUMEN: David y Casper trabajaron en el parser del compilador de la clase.\n"
                "TEMAS: parser, compilador\n"
                "CIERRE: dejamos el parser a medio escribir\n"
                "PREFERENCIAS:\n- Le gustan las respuestas con un toque sabelotodo")


def _red(monkeypatch, respuestas_gemini, respuestas_nvidia=()):
    # Gemini y Nemotron simulados; devuelve [(destino, cuerpo)] de lo enviado.
    enviadas, g, n = [], list(respuestas_gemini), list(respuestas_nvidia)

    def _post(url, cuerpo, headers=None, timeout=None):
        destino = "nvidia" if "nvidia.com" in url else "gemini"
        enviadas.append((destino, cuerpo))
        r = (n if destino == "nvidia" else g).pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    monkeypatch.setattr(cerebro, "post_json", _post)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi-prueba")
    return enviadas


# --- Episodios: resumen al arrancar ---

def test_turnos_de_ayer_se_resumen_en_un_episodio_al_arrancar(monkeypatch):
    _turnos(ANTEAYER, ("usuario", "hola"), ("casper", "Hola, David."))
    _turnos(AYER, ("usuario", "ayudame con el parser"), ("casper", "Empecemos por los tokens."),
            ("usuario", "lo dejamos para mañana"), ("casper", "Hasta mañana."))
    _turnos(HOY.isoformat(), ("usuario", "buenos dias"), ("casper", "Buenos días."))
    enviadas = _red(monkeypatch, [_gemini("RESUMEN: Un saludo breve.\nTEMAS: saludo\nCIERRE: \n"
                                          "PREFERENCIAS: ninguna"), _gemini(RESUMEN_AYER)])
    assert main.consolidar_memoria() == [ANTEAYER, AYER]
    # Una llamada por día (no por turno), solo a Gemini, y hoy no se toca.
    assert [d for d, _ in enviadas] == ["gemini", "gemini"]
    pedido_ayer = json.dumps(enviadas[1][1], ensure_ascii=False)
    assert "ayudame con el parser" in pedido_ayer and "buenos dias" not in pedido_ayer
    episodios = {e[1]: e for e in memoria.listar_episodios()}
    assert set(episodios) == {ANTEAYER, AYER}
    assert "parser" in episodios[AYER][2] and episodios[AYER][3] == "parser, compilador"
    assert episodios[AYER][4] == "dejamos el parser a medio escribir"
    assert [t for _, t in memoria.listar_preferencias()] == [
        "Le gustan las respuestas con un toque sabelotodo"]
    # Un segundo arranque el mismo día no vuelve a llamar al cerebro.
    assert main.consolidar_memoria() == [] and len(enviadas) == 2


def test_sin_red_el_dia_queda_pendiente_y_nunca_se_resume_en_nemotron(monkeypatch):
    _turnos(AYER, ("usuario", "mi saldo es 99"), ("casper", "Anotado."))
    sin_red = WebError("No hay conexión a internet o el servicio no responde.")
    enviadas = _red(monkeypatch, [sin_red], [_gemini("no debería")])
    with pytest.raises(WebError):
        main.consolidar_memoria()
    assert not any(d == "nvidia" for d, _ in enviadas)
    assert memoria.listar_episodios() == [] and AYER in memoria.dias_pendientes(HOY)


def test_resumen_forzado_incluye_hoy_y_lo_retoma_si_hubo_mas_turnos(monkeypatch):
    hoy = HOY.isoformat()
    _turnos(hoy, ("usuario", "hablemos de grafos"), ("casper", "Claro."))
    _red(monkeypatch, [_gemini("RESUMEN: Grafos.\nTEMAS: grafos"),
                       _gemini("RESUMEN: Grafos y luego árboles.\nTEMAS: grafos, arboles")])
    assert main.process_message("resume la memoria").startswith("Resumido: " + hoy)
    assert main.process_message("resume la memoria") == "No hay conversaciones sin resumir."
    _turnos(hoy, ("usuario", "y ahora arboles"), ("casper", "Vamos."))
    main.process_message("resume la memoria")
    assert [e[2] for e in memoria.listar_episodios()] == ["Grafos y luego árboles."]


def test_un_resumen_sin_formato_no_se_guarda():
    assert memoria.leer_resumen("Lo siento, no puedo.") is None
    datos = memoria.leer_resumen("**RESUMEN:** Hablamos de X.\nY de Z.\nTEMAS: x, z.\n"
                                 "PREFERENCIAS: ninguna")
    assert datos == {"resumen": "Hablamos de X. Y de Z.", "temas": ["x", "z"],
                     "cierre": "", "preferencias": []}


# --- Episodios: recuperación acotada ---

def _episodio(dias_atras, resumen, temas=()):
    fecha = (HOY - timedelta(days=dias_atras)).isoformat()
    memoria.guardar_episodio(fecha, resumen, list(temas), "", dias_atras)
    return fecha


def test_recupera_por_relevancia_y_por_recencia_con_el_contexto_acotado():
    viejo = _episodio(40, "Diseñamos la base de datos del proyecto de redes.", ["redes"])
    for i in range(10, 2, -1):
        _episodio(i, f"Día {i}: repaso de cálculo. " + "relleno " * 30, ["calculo"])
    recientes = [_episodio(i, f"Día {i}: hablamos de música.", ["musica"]) for i in (2, 1)]
    lineas = memoria.episodios_para("como iba el proyecto de redes", HOY)
    texto = "\n".join(lineas)
    assert viejo in texto                         # relevante, aunque tenga 40 días
    assert all(f in texto for f in recientes)     # y los más recientes
    assert len(lineas) <= memoria.MAX_EPISODIOS_CONTEXTO
    assert sum(len(x) for x in lineas) <= memoria.MAX_CARACTERES_EPISODIOS
    fechas = [x.split("(")[1][:10] for x in lineas]
    assert fechas == sorted(fechas)  # en orden cronológico


def test_que_hablamos_ayer_cita_la_fecha_o_dice_que_no_hay_episodio():
    assert memoria.fechas_pedidas("que hablamos ayer", HOY) == [AYER]
    sin = memoria.episodios_para("que hablamos ayer", HOY)
    assert len(sin) == 1 and AYER in sin[0] and "NO HAY EPISODIO" in sin[0]
    _episodio(1, "Terminamos el informe de física.", ["fisica"])
    con = memoria.episodios_para("que hablamos ayer", HOY)
    assert len(con) == 1 and AYER in con[0] and "informe de física" in con[0]


def test_fechas_pedidas_en_espanol():
    lunes = date(2026, 12, 7)
    assert memoria.fechas_pedidas("y anteayer", lunes) == ["2026-12-05"]
    assert memoria.fechas_pedidas("hace tres dias", lunes) == ["2026-12-04"]
    assert memoria.fechas_pedidas("el viernes", lunes) == ["2026-12-04"]
    assert memoria.fechas_pedidas("el lunes", lunes) == ["2026-11-30"]  # el anterior, no hoy
    assert memoria.fechas_pedidas("el 9 de diciembre", lunes) == ["2025-12-09"]
    assert memoria.fechas_pedidas("ayer estuve cansado", lunes) == ["2026-12-06"]
    assert memoria.fechas_pedidas("explicame la integral", lunes) == []


# --- «¿Qué has aprendido de mí?» y «olvida <n>» ---

def test_que_has_aprendido_lista_las_tres_y_olvida_borra_en_cada_una():
    memoria.guardar_hecho("nací en 2007")
    memoria.guardar_preferencia("Le gustan las respuestas breves", "episodio")
    _episodio(1, "Repasamos cálculo.", ["calculo"])
    _turnos(AYER, ("usuario", "repasemos calculo"), ("casper", "Vamos."))
    r = main.process_message("que has aprendido de mi")
    assert r.splitlines() == [
        "Esto es lo que sé de ti:", "1. nací en 2007",
        "Preferencias que aprendí de ti:", "2. Le gustan las respuestas breves",
        "Lo que hablamos estos días:", f"3. {AYER}: Repasamos cálculo.",
        "«olvida <n>» borra cualquiera de ellos."]
    assert main.process_message("que sabes de mi") == r
    # El episodio se olvida entero: también sus turnos (si no, volvería al resumir).
    assert main.process_message("olvida 3").startswith(f"Olvidado el día {AYER}")
    assert memoria.listar_episodios() == [] and memoria.dias_pendientes(HOY) == {}
    assert main.process_message("olvida 2") == "Olvidada la preferencia: Le gustan las respuestas breves"
    assert main.process_message("olvida 1") == "Olvidado: nací en 2007"
    assert memoria.aprendido() == []
    assert main.process_message("olvida 1").startswith("Uso: olvida")


def test_solo_con_hechos_la_lista_es_la_de_siempre():
    memoria.guardar_hecho("nací en 2007")
    assert main.process_message("que has aprendido de mi") == "Esto es lo que sé de ti:\n1. nací en 2007"


def test_los_comandos_de_memoria_no_van_al_modelo():
    for m in ("que has aprendido de mi", "que has aprendido sobre mi", "resume la memoria",
              "resumir memoria", "olvida 2"):
        assert main._es_solo_despachador(m), m


# --- Sin episodios ni preferencias: el contexto de siempre ---

def test_sin_episodios_ni_preferencias_el_prompt_es_el_de_hoy(monkeypatch):
    usuario = {"nombre": "David Prueba"}
    assert cerebro._prompt_sistema(usuario, ["x"], [], []) == cerebro._prompt_sistema(usuario, ["x"])
    contexto = main._contexto("hola")
    assert contexto["preferencias"] == [] and contexto["episodios"] == []
    enviadas = _red(monkeypatch, [_gemini("Hola.")])
    monkeypatch.setenv("CASPER_LLM", "gemini")
    assert main.process_message("hola que tal") == "Hola."
    sistema = enviadas[0][1]["system_instruction"]["parts"][0]["text"]
    assert "Preferencias que aprendiste" not in sistema and "Episodios de días" not in sistema


def test_el_prompt_describe_su_memoria_sin_exagerar():
    prompt = cerebro._prompt_sistema({"nombre": "David Prueba"})
    assert "un resumen por día" in prompt and "No tienes archivada cada réplica" in prompt
    assert "no tienes episodio" in prompt


# --- Los hechos mandan ---

def test_un_hecho_manual_manda_sobre_una_preferencia_contradictoria(monkeypatch):
    memoria.guardar_hecho("prefiero respuestas cortas")
    # Repetir el hecho como "aprendido" no se guarda: ya lo dijo David.
    assert memoria.guardar_preferencia("Prefiero respuestas cortas.", "episodio") is None
    memoria.guardar_preferencia("Le gustan las explicaciones largas", "episodio")
    prompt = cerebro._prompt_sistema({"nombre": "David Prueba"}, ["prefiero respuestas cortas"],
                                     ["Le gustan las explicaciones largas"])
    hecho, pref = prompt.index("prefiero respuestas cortas"), prompt.index("explicaciones largas")
    assert hecho < pref and "manda el hecho" in prompt[hecho:pref]
    # Y el resumen del día recibe los hechos como los que mandan.
    _turnos(AYER, ("usuario", "explicamelo largo"), ("casper", "Va."))
    enviadas = _red(monkeypatch, [_gemini("RESUMEN: Algo.\nTEMAS: algo")])
    main.consolidar_memoria()
    pedido = json.dumps(enviadas[0][1], ensure_ascii=False)
    assert "Hechos de David (mandan): prefiero respuestas cortas" in pedido
    assert "los hechos mandan" in pedido


# --- Preferencia de tono dicha en conversación ---

def test_una_preferencia_de_tono_dicha_en_conversacion_se_guarda_y_se_dice(monkeypatch):
    enviadas = _red(monkeypatch, [_gemini("Por fin alguien reconoce mi genio."),
                                  _gemini("Elemental, David.")])
    monkeypatch.setenv("CASPER_LLM", "gemini")
    r = main.process_message("jaja me encanta, creete un poco sabelotodo")
    assert r.startswith("Por fin alguien") and "(Lo anoto como preferencia 1:" in r
    assert "«olvida 1» la borra" in r
    # Este mismo turno ya la recibe, y sobrevive a reiniciar (vive en la base).
    assert "creete un poco sabelotodo" in enviadas[0][1]["system_instruction"]["parts"][0]["text"]
    assert [t for _, t in memoria.listar_preferencias()] == [
        "Tono que pidió David: «jaja me encanta, creete un poco sabelotodo»"]
    main.process_message("cuanto es dos mas dos")
    assert "creete un poco sabelotodo" in enviadas[1][1]["system_instruction"]["parts"][0]["text"]


@pytest.mark.parametrize("mensaje", ["no se mas que eso", "explicame la integral",
                                     "responde el correo de ana", "hola"])
def test_lo_que_no_es_una_preferencia_de_tono_no_se_anota(mensaje):
    assert main._anotar_preferencia(mensaje) == "" and memoria.listar_preferencias() == []


# --- Privacidad: nada de esto viaja a Nemotron ---

def test_episodios_y_preferencias_nunca_viajan_a_nemotron(monkeypatch):
    memoria.guardar_hecho("vivo en la calle 45")
    memoria.guardar_preferencia("Le gusta el tono sabelotodo", "conversación")
    _episodio(1, "Hablamos de la deuda del banco por 1234.", ["banco"])
    enviadas = _red(monkeypatch, [], [{"choices": [{"message": {"content": "Es O(n log n)."}}]}])
    r = main.process_message("analiza a fondo este algoritmo de ordenamiento")
    assert r == "Es O(n log n)." and [d for d, _ in enviadas] == ["nvidia"]
    a_nvidia = json.dumps(enviadas[0][1], ensure_ascii=False)
    for privado in ("calle 45", "sabelotodo", "1234", "Episodios de días", "Preferencias que"):
        assert privado not in a_nvidia


# --- Saludo de la pantalla de inicio ---

def test_el_saludo_recuerda_la_ultima_sesion_solo_si_hay_episodio():
    hoy = date(2026, 12, 11)  # viernes
    assert cara.recuerdo_de_sesion(None, hoy) == ""
    assert cara.recuerdo_de_sesion(("2026-12-10", "r", "parser", "Dejamos el parser a medio escribir."),
                                   hoy) == "Ayer dejamos el parser a medio escribir."
    assert cara.recuerdo_de_sesion(("2026-12-08", "r", "redes, grafos, x", ""), hoy) == \
        "El martes hablamos de redes y grafos."
    assert cara.recuerdo_de_sesion(("2026-12-01", "r", "redes", ""), hoy) == \
        "El 1 de diciembre hablamos de redes."
    assert cara.recuerdo_de_sesion(("2026-11-01", "r", "redes", "dejamos algo"), hoy) == ""  # muy viejo
    assert cara.recuerdo_de_sesion(("2026-12-10", "r", "", ""), hoy) == ""  # nada real que decir
