# Registro de conectores (Fase 13). Para añadir una app: crea su módulo a
# partir de plantilla.py y añádela a CONECTORES (ver docs/nueva-app.md).
#
# Lo que sale de aquí entra al mismo registro que las 24 herramientas de
# siempre: definiciones() a cerebro.DEFINICIONES_HERRAMIENTAS y ejecutores()
# a main.EJECUTORES_LLM. El bucle agente las ve como las demás.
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


def _ejecutor(conector, h, proponer):
    if not h["escritura"]:
        return lambda **kw: _seguro(h["funcion"], kw)

    def proponer_escritura(**kw):
        # La Regla de Umka vive AQUÍ, no en el bucle: aunque el modelo (o
        # quien sea) llame a esta herramienta, nada sale de la máquina.
        # Solo se deja pendiente y David decide con "si" / "no".
        if not conector.conectado():
            return f"ERROR: {CuentaNoConectada(conector)}"
        texto = h["propuesta"](**kw)
        return proponer(texto, lambda: _seguro(h["funcion"], kw))

    return proponer_escritura


def ejecutores(proponer):
    # proponer(texto, funcion) -> pregunta para David; es main.pedir_confirmacion.
    return {h["nombre"]: _ejecutor(c, h, proponer)
            for c in CONECTORES for h in c.herramientas()}


def estado():
    return "\n".join(f"- {c.titulo} ({c.nombre}): {'conectado' if c.conectado() else 'sin conectar'}"
                     for c in CONECTORES)
