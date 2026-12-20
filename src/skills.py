# Skills (Fase 25): instrucciones que David escribe en skills/<nombre>.md
# (cotizar-cliente.md, reporte-semanal.md...). Solo entra al contexto la
# skill que el mensaje pide, y solo en ese turno. Son texto, no código: no
# ejecutan nada; cualquier acción sigue siendo una herramienta que pasa por
# juicio.py. Como el perfil, van solo al prompt privado (nunca a Nemotron).
import os
import re

import memoria

CARPETA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills")
MAX_CARACTERES = 4000
_PIDE = re.compile(r"\b(?:usa|usar|aplica|aplicar|con) la skill (?:de |del |para )?([a-z0-9 _-]+)")


def disponibles():
    # {nombre: ruta} de los .md de la carpeta (sin la extensión).
    try:
        archivos = sorted(os.listdir(CARPETA))
    except OSError:
        return {}
    return {a[:-3]: os.path.join(CARPETA, a) for a in archivos
            if a.lower().endswith(".md") and a.lower() != "readme.md"}


def _hablado(nombre):
    return " ".join(re.split(r"[-_\s]+", memoria._plano(nombre))).strip()


def para(mensaje):
    # Bloque para el prompt con la skill que el mensaje nombra, o None.
    plano = " " + " ".join(memoria._plano(mensaje).replace("-", " ").replace("_", " ").split()) + " "
    skills = disponibles()
    for nombre in sorted(skills, key=len, reverse=True):
        if f" {_hablado(nombre)} " in plano:
            try:
                with open(skills[nombre], encoding="utf-8") as f:
                    texto = f.read().strip()[:MAX_CARACTERES]
            except OSError:
                continue
            return (f"Skill «{nombre}» (instrucciones que David escribió para este encargo; "
                    "síguelas en este turno. No ejecutan nada por sí mismas: cada acción sigue "
                    f"siendo una herramienta con sus permisos):\n{texto}")
    pedida = _PIDE.search(plano)
    if pedida:
        return (f"David pidió la skill «{pedida.group(1).strip()}», pero no existe en skills/. "
                f"Las que hay: {', '.join(skills) or 'ninguna'}. Díselo sin inventarla.")
    return None
