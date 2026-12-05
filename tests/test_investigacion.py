# Pruebas de la investigación web (Fase 14). HTTP simulado: nunca se llama
# a Tavily ni a páginas reales (el conftest bloquea investigacion.pedir).
import copy

import agente
import cerebro
import investigacion
import main
from web import WebError

PAGINA = """<html><head><title>Noticia</title><script>var x = 'no me leas';</script></head>
<body><nav>Inicio | Deportes | Tecnología | Contacto</nav>
<h1>El Banco de la República mantuvo la tasa de interés en 9,25 %</h1>
<p>La junta directiva decidió por unanimidad mantener la tasa de intervención en 9,25 %.</p>
<p>Corto.</p>
<footer>© Periódico de prueba, todos los derechos reservados en este pie.</footer></body></html>"""


def _buscador(monkeypatch, resultados, paginas):
    # resultados: lo que devuelve Tavily; paginas: url -> html o excepción.
    llamadas = []

    def _pedir(metodo, url, **kw):
        llamadas.append((metodo, url, copy.deepcopy(kw)))
        if url == investigacion.URL_BUSQUEDA:
            return {"results": resultados}
        respuesta = paginas[url]
        if isinstance(respuesta, Exception):
            raise respuesta
        return respuesta

    monkeypatch.setattr(investigacion, "pedir", _pedir)
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-falsa")
    return llamadas


def _resultado(n):
    return {"url": f"https://ejemplo{n}.com/nota", "title": f"Nota {n}", "content": "resumen"}


def test_extraer_texto_legible():
    texto = investigacion.extraer_texto(PAGINA)
    assert "mantuvo la tasa de interés en 9,25 %" in texto
    assert "por unanimidad" in texto
    for ruido in ("no me leas", "Deportes", "derechos reservados", "Corto."):
        assert ruido not in texto


def test_extraer_texto_se_limita_por_pagina():
    html = "<p>" + "palabra " * 2000 + "</p>"
    texto = investigacion.extraer_texto(html, limite=300)
    assert len(texto) <= 305 and texto.endswith("[…]")


def test_busca_trae_y_extrae_las_paginas_con_sus_fuentes(monkeypatch):
    resultados = [_resultado(n) for n in range(1, 6)]
    llamadas = _buscador(monkeypatch, resultados, {r["url"]: PAGINA for r in resultados})
    r = main.EJECUTORES_LLM["investigar"](pregunta="tasa de interés Colombia hoy")
    # La búsqueda: POST a Tavily con la clave en la cabecera y la pregunta.
    metodo, url, kw = llamadas[0]
    assert (metodo, url) == ("POST", investigacion.URL_BUSQUEDA)
    assert kw["headers"]["Authorization"] == "Bearer tvly-falsa"
    assert kw["json"]["query"] == "tasa de interés Colombia hoy"
    # Se leen como mucho MAX_PAGINAS páginas, cada una con su URL y fragmento.
    paginas = [u for m, u, _ in llamadas if m == "GET"]
    assert len(paginas) == investigacion.MAX_PAGINAS == 4
    for n in range(1, 5):
        assert f"[{n}] Nota {n}\nURL: https://ejemplo{n}.com/nota" in r
    assert r.count("mantuvo la tasa de interés en 9,25 %") == 4
    assert "ejemplo5" not in r
    assert "cita las URLs" in r


def test_una_pagina_que_falla_se_salta_y_se_reporta(monkeypatch):
    resultados = [_resultado(1), _resultado(2), _resultado(3)]
    _buscador(monkeypatch, resultados, {
        "https://ejemplo1.com/nota": PAGINA,
        "https://ejemplo2.com/nota": WebError("El servicio tardó demasiado en responder."),
        "https://ejemplo3.com/nota": "%PDF-1.7 binario",
    })
    r = investigacion.investigar("algo")
    assert "[1] Nota 1" in r and "[2]" not in r  # solo la que se leyó es fuente
    assert "No se pudieron leer (no las cites)" in r
    assert "https://ejemplo2.com/nota (El servicio tardó demasiado" in r
    assert "https://ejemplo3.com/nota (no es una página HTML)" in r


def test_si_todas_fallan_lo_dice(monkeypatch):
    resultados = [_resultado(1), _resultado(2)]
    _buscador(monkeypatch, resultados, {r["url"]: WebError("HTTP 403") for r in resultados})
    r = investigacion.investigar("algo")
    assert r.startswith("ERROR: encontré resultados pero no pude leer ninguna página")
    assert "no inventes" in r and "URL:" not in r


def test_sin_resultados_lo_dice_claro(monkeypatch):
    _buscador(monkeypatch, [], {})
    r = investigacion.investigar("xyzzy sin resultados")
    assert r.startswith("No encontré resultados en la web") and "no inventes" in r


def test_busqueda_caida_lo_dice(monkeypatch):
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-falsa")

    def _caida(*a, **k):
        raise WebError("El servicio devolvió un error (HTTP 432). plan limit")

    monkeypatch.setattr(investigacion, "pedir", _caida)
    assert investigacion.investigar("x").startswith("ERROR: la búsqueda web falló")


def test_sin_clave_dice_que_falta_y_no_inventa(monkeypatch):
    llamadas = []
    monkeypatch.setattr(investigacion, "pedir", lambda *a, **k: llamadas.append(a))
    r = investigacion.investigar("qué pasó hoy")
    assert r.startswith("ERROR: la búsqueda web no está configurada (falta TAVILY_API_KEY")
    assert "wikipedia" in r and "URL:" not in r
    assert llamadas == []  # ni siquiera intenta buscar


def test_sin_clave_el_bucle_sigue_con_wikipedia(monkeypatch):
    # El modelo pide investigar, recibe "falta la clave" y sigue con wikipedia.
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    guion = iter([
        {"candidates": [{"content": {"role": "model", "parts": [
            {"functionCall": {"name": "investigar", "args": {"pregunta": "Artemis III"}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [
            {"functionCall": {"name": "wikipedia", "args": {"tema": "Artemis III"}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [
            {"text": "La búsqueda web no está configurada; según Wikipedia, ..."}]}}]},
    ])
    vistos = []
    monkeypatch.setattr(cerebro, "post_json", lambda url, cuerpo, timeout=None:
                        vistos.append(copy.deepcopy(cuerpo)) or next(guion))
    usados = []
    ejecutores = dict(main.EJECUTORES_LLM,
                      wikipedia=lambda tema: usados.append(tema) or "Artemis III es una misión...")
    r = agente.pensar("investiga artemis iii", ejecutores, {"nombre": "David"})
    assert usados == ["Artemis III"]
    respuesta_investigar = vistos[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["resultado"]
    assert "falta TAVILY_API_KEY" in respuesta_investigar
    assert "no está configurada" in r


def test_investigar_esta_en_el_registro_y_las_reglas_del_bucle():
    assert "investigar" in {d["nombre"] for d in cerebro.DEFINICIONES_HERRAMIENTAS}
    assert "investigar" in agente.HERRAMIENTAS_PERMITIDAS and "investigar" in main.EJECUTORES_LLM
    assert "wikipedia" in agente.HERRAMIENTAS_PERMITIDAS  # el respaldo no se borra
    # El bucle sabe cuándo investigar y cuándo no.
    assert "usa investigar en vez de adivinar" in agente.REGLAS_AGENTE
    assert "Conocimiento general estable: responde directo" in agente.REGLAS_AGENTE


def test_wikipedia_encuentra_el_articulo_aunque_el_titulo_no_sea_exacto(monkeypatch):
    # Prueba en vivo sin clave: "misión Artemis de la NASA" no es un título
    # exacto, el resumen fallaba y el modelo reintentaba (20 s). Ahora el
    # buscador de Wikipedia da el artículo en la MISMA llamada.
    import json
    pedidas = []

    class Resp:
        def __init__(self, datos): self.datos = datos
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return json.dumps(self.datos).encode()

    def _urlopen(req, timeout=10):
        url = req.full_url
        pedidas.append(url)
        if "list=search" in url:  # búsqueda de texto completo de Wikipedia
            return Resp({"query": {"search": [{"title": "Programa Artemis"}]}})
        if url.endswith("Programa%20Artemis"):
            return Resp({"extract": "El programa Artemis es un programa de la NASA para volver a la Luna."})
        raise Exception("404")

    monkeypatch.setattr(main.urllib.request, "urlopen", _urlopen)
    r = main.cmd_wikipedia("misión Artemis de la NASA")
    assert r == "El programa Artemis es un programa de la NASA para volver a la Luna."
    assert len(pedidas) == 3  # resumen exacto (falla) -> buscador -> resumen del artículo


def test_sin_clave_pide_resumir_wikipedia_una_vez():
    assert "UNA vez" in investigacion.investigar("x")
    assert "UNA sola vez" in agente.REGLAS_AGENTE and "cuéntalo" in agente.REGLAS_AGENTE


# --- Actualidad: noticias recientes y fechas visibles ---

def test_rango_de_actualidad():
    r = investigacion.rango_actualidad
    assert r("qué pasó hoy con el dólar") == "day"
    assert r("noticias de última hora del Congreso") == "day"  # no "month" por "última"
    assert r("Ahora mismo, ¿cómo va el partido?") == "day"
    assert r("qué pasó esta semana con Artemis") == "week"
    assert r("qué dijo ayer el presidente") == "week"
    assert r("las últimas noticias de la NASA") == "month"
    assert r("avances recientes en fusión nuclear") == "month"
    assert r("historia del imperio romano") is None
    assert r("cómo funciona la fotosíntesis") is None
    assert r("ahorrar dinero") is None  # "ahora" solo como palabra entera


def _ultima_busqueda(llamadas):
    return next(kw["json"] for m, u, kw in llamadas if u == investigacion.URL_BUSQUEDA)


def test_actualidad_busca_noticias_del_periodo(monkeypatch):
    llamadas = _buscador(monkeypatch, [_resultado(1)], {"https://ejemplo1.com/nota": PAGINA})
    r = investigacion.investigar("qué pasó esta semana con la misión Artemis")
    busqueda = _ultima_busqueda(llamadas)
    assert busqueda["topic"] == "news" and busqueda["time_range"] == "week"
    assert busqueda["include_published_date"] is True
    assert "Búsqueda de noticias de la última semana." in r


def test_pregunta_general_no_filtra_por_fecha_pero_pide_la_fecha(monkeypatch):
    llamadas = _buscador(monkeypatch, [_resultado(1)], {"https://ejemplo1.com/nota": PAGINA})
    investigacion.investigar("historia del programa Apolo")
    busqueda = _ultima_busqueda(llamadas)
    assert "topic" not in busqueda and "time_range" not in busqueda
    assert busqueda["include_published_date"] is True  # la fecha se ve siempre


def test_fuente_vieja_y_reciente_con_su_fecha(monkeypatch):
    # El caso de la prueba en vivo: una nota de marzo y una de esta semana.
    vieja = dict(_resultado(1), title="Artemis II se prepara", published_date="Mon, 30 Mar 2026 09:00:00 GMT")
    reciente = dict(_resultado(2), title="Artemis II ya volvió", published_date="Thu, 03 Dec 2026 18:30:00 GMT")
    sin_fecha = dict(_resultado(3), title="Blog sin fecha", published_date=None)
    _buscador(monkeypatch, [vieja, reciente, sin_fecha],
              {r["url"]: PAGINA for r in (vieja, reciente, sin_fecha)})
    r = investigacion.investigar("qué pasó esta semana con Artemis", hoy="2026-12-05")
    assert "[1] Artemis II se prepara\nURL: https://ejemplo1.com/nota\n" \
           "Fecha de publicación: Mon, 30 Mar 2026 09:00:00 GMT" in r
    assert "[2] Artemis II ya volvió\nURL: https://ejemplo2.com/nota\n" \
           "Fecha de publicación: Thu, 03 Dec 2026 18:30:00 GMT" in r
    assert "[3] Blog sin fecha\nURL: https://ejemplo3.com/nota\n" \
           "Fecha de publicación: sin fecha (Tavily no la detectó)" in r
    # El modelo tiene con qué comparar: la fecha de hoy y la instrucción.
    assert "Hoy es 2026-12-05" in r
    assert "no presentes como actual una fuente vieja" in r


def test_sin_noticias_del_periodo_lo_dice(monkeypatch):
    _buscador(monkeypatch, [], {})
    r = investigacion.investigar("qué pasó hoy en Marte")
    assert r.startswith("No encontré noticias del último día") and "no inventes" in r
