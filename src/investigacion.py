# Investigación web de Casper (Fase 14): la herramienta "investigar".
#
# Antes, si Wikipedia no tenía algo, el modelo adivinaba. Ahora:
#   buscar (Tavily) -> traer las mejores páginas -> extraer su texto legible
#   -> devolver fragmentos clave CON sus URLs.
# La herramienta no redacta la respuesta: devuelve hechos y fuentes, y el
# modelo compone la respuesta citándolas. Nunca se inventan fuentes: una
# página que falla se salta y se dice cuál; si no hay nada, se dice claro.
#
# Búsqueda: Tavily (plan gratis "Researcher": 1.000 créditos al mes, sin
# tarjeta; verificado en tavily.com/pricing el 5 dic 2026). Clave en .env
# como TAVILY_API_KEY. Sin clave, la herramienta lo dice y el bucle sigue
# con Wikipedia, como antes. Pasos en docs/conectar-cuentas.md.
import os
import re
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser

from web import WebError, pedir

URL_BUSQUEDA = "https://api.tavily.com/search"
MAX_PAGINAS = 4          # páginas que se leen (de las 3-5 mejores)
MAX_POR_PAGINA = 1500    # caracteres por página: no inundar el contexto del modelo
TIMEOUT_PAGINA = 10      # segundos por página

# Etiquetas cuyo texto no es contenido: menús, scripts, formularios...
_RUIDO = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside",
          "form", "button", "iframe", "template", "select"}
# Al abrir o cerrar estas etiquetas termina un bloque de texto.
_BLOQUES = {"p", "div", "li", "h1", "h2", "h3", "h4", "section", "article", "br",
            "tr", "td", "blockquote", "pre"}


class _Extractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.dentro_de_ruido = 0
        self.bloques, self.actual = [], []

    def handle_starttag(self, tag, attrs):
        if tag in _RUIDO:
            self.dentro_de_ruido += 1
        elif tag in _BLOQUES:
            self.cerrar_bloque()

    def handle_endtag(self, tag):
        if tag in _RUIDO and self.dentro_de_ruido:
            self.dentro_de_ruido -= 1
        elif tag in _BLOQUES:
            self.cerrar_bloque()

    def handle_data(self, data):
        if not self.dentro_de_ruido:
            self.actual.append(data)

    def cerrar_bloque(self):
        texto = re.sub(r"\s+", " ", "".join(self.actual)).strip()
        self.actual = []
        # Los bloques cortos suelen ser menús, botones o pies: fuera.
        if len(texto) >= 40:
            self.bloques.append(texto)


def extraer_texto(html, limite=MAX_POR_PAGINA):
    # HTML -> texto legible (párrafos, títulos, listas), recortado a 'limite'.
    extractor = _Extractor()
    extractor.feed(html)
    extractor.close()
    extractor.cerrar_bloque()
    texto = "\n".join(extractor.bloques)
    return texto[:limite].rstrip() + (" […]" if len(texto) > limite else "")


def _leer_pagina(resultado):
    # (resultado, texto, error): una página que falla no tumba la investigación.
    url = resultado["url"]
    try:
        html = pedir("GET", url, crudo=True, timeout=TIMEOUT_PAGINA,
                     headers={"User-Agent": "Mozilla/5.0 (Casper, asistente personal)"})
    except WebError as e:
        return resultado, None, str(e)[:120]
    if not html or "<" not in html[:2000]:
        return resultado, None, "no es una página HTML"
    texto = extraer_texto(html)
    if not texto:
        return resultado, None, "sin texto legible"
    return resultado, texto, None


def investigar(pregunta):
    clave = os.environ.get("TAVILY_API_KEY")
    if not clave:
        return ("ERROR: la búsqueda web no está configurada (falta TAVILY_API_KEY en el .env; "
                "pasos en docs/conectar-cuentas.md). Usa la herramienta wikipedia UNA vez "
                "con el nombre corto del tema, resume lo que devuelva y dile a David que "
                "la búsqueda web no está configurada.")
    try:
        datos = pedir("POST", URL_BUSQUEDA, headers={"Authorization": f"Bearer {clave}"},
                      json={"query": pregunta, "max_results": 5, "search_depth": "basic"})
    except WebError as e:
        return f"ERROR: la búsqueda web falló: {str(e)[:200]}"
    resultados = [r for r in (datos or {}).get("results", []) if r.get("url")][:MAX_PAGINAS]
    if not resultados:
        return (f"No encontré resultados en la web para «{pregunta}». No hay fuentes: "
                "no inventes ninguna.")
    # Las páginas se leen en paralelo: 4 páginas lentas no suman 40 s.
    with ThreadPoolExecutor(max_workers=len(resultados)) as hilos:
        leidas = list(hilos.map(_leer_pagina, resultados))
    buenas = [(r, t) for r, t, error in leidas if t]
    fallidas = [(r["url"], error) for r, _, error in leidas if error]
    if not buenas:
        return ("ERROR: encontré resultados pero no pude leer ninguna página: "
                + "; ".join(f"{u} ({e})" for u, e in fallidas)
                + ". No hay fuentes leídas: no inventes contenido.")
    partes = [f"Fuentes leídas para «{pregunta}» (cita las URLs en tu respuesta):"]
    for i, (r, texto) in enumerate(buenas, 1):
        partes.append(f"\n[{i}] {r.get('title') or r['url']}\nURL: {r['url']}\n{texto}")
    if fallidas:
        partes.append("\nNo se pudieron leer (no las cites): "
                      + "; ".join(f"{u} ({e})" for u, e in fallidas))
    return "\n".join(partes)
