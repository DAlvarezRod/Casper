# Perfil de David (Fase 25): PERFIL.md en la raíz del repo, escrito por él.
# Son sus datos reales (números, contexto), así que va SIEMPRE al prompt
# privado (Gemini/Ollama), nunca al público que ve Nemotron, y nunca a git.
# Casper solo AÑADE líneas («agrega a mi perfil: ...»); editar o borrar lo
# que ya hay lo hace David en el archivo.
import os
import re

import memoria

RUTA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "PERFIL.md")
MAX_CARACTERES = 4000  # tope en el prompt: un perfil enorme no infla cada turno
_avisado = {"hecho": False}


def leer():
    # (texto para el prompt o "", aviso o None).
    try:
        with open(RUTA, encoding="utf-8") as f:
            texto = f.read().strip()
    except OSError:
        return "", ("No encontré PERFIL.md en la carpeta de Casper: sigo sin tu perfil. "
                    "Créalo (o dime «agrega a mi perfil: ...») para que decida con tus datos reales.")
    if len(texto) <= MAX_CARACTERES:
        return texto, None
    recortado = texto[:MAX_CARACTERES].rsplit("\n", 1)[0] + "\n[… perfil recortado por tamaño]"
    return recortado, (f"Tu PERFIL.md tiene {len(texto)} caracteres y el tope es {MAX_CARACTERES}: "
                       "solo uso el principio. Recórtalo o pasa lo menos importante al final.")


def aviso_unico():
    # El aviso (sin perfil, o perfil recortado) se dice una sola vez por sesión.
    if _avisado["hecho"]:
        return None
    aviso = leer()[1]
    if aviso:
        _avisado["hecho"] = True
    return aviso


def _seccion_para(texto, lineas):
    # Índice de la cabecera «## ...» que mejor calza con el texto, o None.
    palabras = memoria._raices(texto)
    mejor, puntos = None, 0
    for i, linea in enumerate(lineas):
        if re.match(r"#{2,6}\s", linea):
            p = len(palabras & memoria._raices(linea))
            if p > puntos:
                mejor, puntos = i, p
    return mejor


def agregar(texto):
    # Añade «- texto» al final de la sección que calce (o de «## Notas», que se
    # crea si falta) sin tocar ninguna otra línea. Devuelve el título de la sección.
    texto = " ".join((texto or "").split()).strip(" :-")
    if not texto:
        raise ValueError("no hay nada que agregar")
    try:
        with open(RUTA, encoding="utf-8", newline="") as f:
            original = f.read()
    except FileNotFoundError:
        original = "# Perfil de David\n"
    eol = "\r\n" if "\r\n" in original else "\n"
    lineas = original.splitlines(keepends=True)
    if lineas and not lineas[-1].endswith(("\n", "\r")):
        lineas[-1] += eol
    i = _seccion_para(texto, lineas)
    if i is None:
        i = next((j for j, l in enumerate(lineas)
                  if re.match(r"#{2,6}\s+notas\s*$", memoria._plano(l.strip()))), None)
    if i is None:
        lineas += [eol, f"## Notas{eol}"]
        i = len(lineas) - 1
    nivel = len(re.match(r"#+", lineas[i]).group())
    fin = next((j for j in range(i + 1, len(lineas))
                if re.match(r"#{1,%d}\s" % nivel, lineas[j])), len(lineas))
    while fin > i + 1 and not lineas[fin - 1].strip():
        fin -= 1  # antes de las líneas en blanco que separan secciones
    lineas.insert(fin, f"- {texto}{eol}")
    with open(RUTA, "w", encoding="utf-8", newline="") as f:
        f.write("".join(lineas))
    return lineas[i].strip().lstrip("#").strip()
