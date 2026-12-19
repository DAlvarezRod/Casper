# Registro de conectores (Fase 13). Para añadir una app: crea su módulo a
# partir de plantilla.py y añádela a CONECTORES (ver docs/nueva-app.md).
#
# Lo que sale de aquí entra al mismo registro que las 24 herramientas de
# siempre: definiciones() a cerebro.DEFINICIONES_HERRAMIENTAS y ejecutores()
# a main.EJECUTORES_LLM (detrás de juicio.proteger, como todas).
from web import WebError

from .base import CuentaNoConectada, ErrorConector
from .calendario import Calendario
from .drive import Drive
from .github import GitHub
from .gmail import Gmail
from .spotify import Spotify

CONECTORES = [Gmail(), Calendario(), Drive(), Spotify(), GitHub()]


def buscar(nombre):
    return next((c for c in CONECTORES if c.nombre == nombre), None)


def definiciones():
    # Solo lo que ve el modelo: nombre, descripción y parámetros.
    return [{k: h[k] for k in ("nombre", "descripcion", "parametros")}
            for c in CONECTORES for h in c.herramientas()]


def herramientas_de_escritura():
    return {h["nombre"] for c in CONECTORES for h in c.herramientas() if h["escritura"]}


def _seguro(funcion, argumentos):
    # Un servicio caído o una cuenta sin conectar se explican, no explotan.
    try:
        return funcion(**argumentos)
    except (ErrorConector, WebError) as e:
        return f"ERROR: {e}"


def _ejecutor(h):
    return lambda **kw: _seguro(h["funcion"], kw)


def ejecutores():
    # Funciones crudas: main las pasa por juicio.proteger(). La Regla de Umka
    # (nada sale sin el «si» de David) vive en juicio.py desde la Fase 20.
    return {h["nombre"]: _ejecutor(h) for c in CONECTORES for h in c.herramientas()}


def _propuesta(conector, h):
    def texto(**kw):
        # Sin cuenta conectada no se propone nada: no queda nada pendiente.
        if not conector.conectado():
            return f"ERROR: {CuentaNoConectada(conector)}"
        return h["propuesta"](**kw)
    return texto


def propuestas():
    # Lo que completa «¿Seguro que quieres ...?» para cada herramienta de escritura.
    return {h["nombre"]: _propuesta(c, h)
            for c in CONECTORES for h in c.herramientas() if h["escritura"]}


def estado():
    return "\n".join(f"- {c.titulo} ({c.nombre}): {'conectado' if c.conectado() else 'sin conectar'}"
                     for c in CONECTORES)
