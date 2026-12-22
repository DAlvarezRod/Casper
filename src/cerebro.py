# Cerebro de Casper (Fase 6): un modelo de lenguaje como última etapa
# del dispatcher. Cuando ningún comando coincide, el modelo decide:
# responde con texto (conversación, conocimiento) o llama a una de las
# herramientas de Casper (los comandos, expuestos como funciones).
#
# Proveedores (Casper elige solo: agente.elegir_cerebro; CASPER_LLM en el .env
# fuerza uno, como vía de emergencia):
# - ollama: modelo local y gratis, sin clave. Requiere Ollama instalado
#   y un modelo descargado (ver README). Nada sale de tu computador.
# - gemini: API de Google, gratis con GEMINI_API_KEY (ver .env.example).
#
# Si el cerebro no está disponible (sin Ollama, sin clave, sin internet),
# responder() devuelve None y Casper contesta con lo que ya sabía.
# Un cerebro caído jamás debe romper al asistente.
import os
import sys

import conectores
from web import WebError, post_json


def _herramienta(nombre, descripcion, propiedades=None, requeridos=None):
    return {
        "nombre": nombre,
        "descripcion": descripcion,
        "parametros": {
            "type": "object",
            "properties": propiedades or {},
            "required": requeridos or [],
        },
    }


def _texto(descripcion):
    return {"type": "string", "description": descripcion}


def _entero(descripcion):
    return {"type": "integer", "description": descripcion}


def _numero(descripcion):
    return {"type": "number", "description": descripcion}


# Los comandos de Casper, descritos para el modelo. El modelo solo ve
# nombres y descripciones: nunca ve el código ni las claves.
# A propósito NO están: apagar, reiniciar, bloquear, decir, voz, escuchar
# ni salir. Las acciones destructivas y el control de voz los inicia
# solo el humano, nunca el modelo.
DEFINICIONES_HERRAMIENTAS = [
    _herramienta("hora", "Dice la hora actual."),
    _herramienta("fecha", "Dice la fecha actual (día de la semana en español)."),
    _herramienta("estado", "Muestra el estado del sistema: CPU, RAM y disco."),
    _herramienta("bateria", "Muestra el nivel y estado de la batería."),
    _herramienta("chiste", "Cuenta un chiste."),
    _herramienta("resumen", "Resumen del día: fecha, tareas pendientes, notas y batería."),
    _herramienta("ver_notas", "Muestra las notas guardadas."),
    _herramienta("ver_tareas", "Muestra las tareas pendientes y completadas."),
    _herramienta("ver_recordatorios", "Muestra los recordatorios pendientes."),
    _herramienta("abrir", "Abre un sitio web en el navegador.",
                 {"sitio": _texto("Nombre del sitio, por ejemplo 'youtube' o 'gmail'.")}, ["sitio"]),
    _herramienta("abrir_app", "Abre una aplicación de Windows.",
                 {"nombre": _texto("Nombre de la app: notepad, calculadora, paint, explorador, cmd, powershell.")}, ["nombre"]),
    _herramienta("volumen", "Volumen del SISTEMA (Windows): lo pone a un porcentaje exacto, "
                 "lo sube o baja 10 puntos, o lo silencia. Devuelve el nivel leído después: "
                 "repite ese número, nunca afirmes un cambio que la herramienta no confirmó. "
                 "Si David pide el volumen de Spotify, usa musica_volumen, no esta.",
                 {"nivel": _texto("Un porcentaje de 0 a 100 (por ejemplo '100' o '40'), o uno de: "
                                  "subir, bajar, silenciar, activar.")}, ["nivel"]),
    _herramienta("calcular", "Calcula una expresión matemática básica.",
                 {"expresion": _texto("Expresión como '15 * 3 + 2'.")}, ["expresion"]),
    _herramienta("azar", "Genera un número al azar entre un mínimo y un máximo.",
                 {"minimo": _entero("Mínimo."), "maximo": _entero("Máximo.")}, ["minimo", "maximo"]),
    _herramienta("nota", "Guarda una nota.",
                 {"texto": _texto("Texto de la nota.")}, ["texto"]),
    _herramienta("borrar_nota", "Borra una nota por su número.",
                 {"numero": _entero("Número de la nota (ver ver_notas).")}, ["numero"]),
    _herramienta("tarea", "Agrega una tarea pendiente.",
                 {"texto": _texto("Texto de la tarea.")}, ["texto"]),
    _herramienta("completar_tarea", "Marca una tarea como completada por su número.",
                 {"numero": _entero("Número de la tarea (ver ver_tareas).")}, ["numero"]),
    _herramienta("temporizador", "Inicia un temporizador que avisa al cumplirse.",
                 {"minutos": _numero("Minutos (puede ser decimal, por ejemplo 0.5).")}, ["minutos"]),
    _herramienta("wikipedia", "Busca un tema en Wikipedia y devuelve un resumen.",
                 {"tema": _texto("Tema a buscar, por ejemplo 'agujeros negros'.")}, ["tema"]),
    # Fase 14: investigación web con fuentes (investigacion.py).
    _herramienta("investigar", "Investiga en la web: busca, lee las mejores páginas y "
                 "devuelve fragmentos con sus URLs. Úsala para actualidad, noticias, datos "
                 "recientes o temas que no conoces con seguridad. No la uses para "
                 "conocimiento general estable.",
                 {"pregunta": _texto("La pregunta o el tema a investigar. Si es de "
                                     "actualidad, conserva las palabras de tiempo (hoy, esta "
                                     "semana, últimas...): con ellas se buscan noticias recientes.")},
                 ["pregunta"]),
    _herramienta("recuerdame", "Programa un recordatorio.",
                 {"texto": _texto("Qué hay que recordar."),
                  "cantidad": _entero("En cuántos minutos u horas."),
                  "unidad": _texto("Una de: minutos, horas.")}, ["texto", "cantidad", "unidad"]),
    _herramienta("cancelar_recordatorio", "Cancela un recordatorio por su número.",
                 {"numero": _entero("Número del recordatorio (ver ver_recordatorios).")}, ["numero"]),
    _herramienta("clima", "Clima actual de una ciudad.",
                 {"ciudad": _texto("Nombre de la ciudad, por ejemplo 'Bogotá'.")}, ["ciudad"]),
    _herramienta("convertir", "Convierte una cantidad entre monedas.",
                 {"cantidad": _numero("Cantidad a convertir."),
                  "origen": _texto("Código de la moneda origen: usd, cop, eur..."),
                  "destino": _texto("Código de la moneda destino: usd, cop, eur...")}, ["cantidad", "origen", "destino"]),
    # Fase 15: ojos (ojos.py). La imagen viaja a Google (Gemini) y no se guarda.
    _herramienta("ver_pantalla", "Captura la pantalla principal y la mira para responder una "
                 "pregunta sobre ella (qué hay, leer un texto, qué error muestra). Úsala SOLO "
                 "si David pide explícitamente en este mensaje que mires su pantalla; nunca "
                 "por tu cuenta ni para preguntas generales. Cuentan como petición explícita, "
                 "y entonces úsala sin pedirle que copie el texto: «lee este error», «qué "
                 "dice esta ventana», «mira esto», «qué ves», «qué tengo abierto». La "
                 "captura no se guarda.",
                 {"pregunta": _texto("Qué quiere saber David de su pantalla."),
                  "guardar": {"type": "boolean", "description": "true SOLO si David pidió "
                              "guardar la captura; entonces dile la ruta del archivo."}}),
    _herramienta("ver_camara", "Toma UN fotograma de la cámara y lo describe en términos "
                 "generales (nunca vídeo ni grabación; nunca identifica personas por nombre). "
                 "Úsala SOLO si David pide explícitamente en este mensaje que mires la "
                 "cámara; nunca por tu cuenta. El fotograma no se guarda.",
                 {"pregunta": _texto("Qué quiere saber David de lo que ve la cámara."),
                  "guardar": {"type": "boolean", "description": "true SOLO si David pidió "
                              "guardar el fotograma; entonces dile la ruta del archivo."}}),
]
# Fase 13: las herramientas de los conectores (Gmail, Calendar, Drive,
# Spotify, GitHub) entran al mismo registro. Las de escritura nunca actúan
# directamente: dejan la acción pendiente de un "si" (conectores/__init__.py).
DEFINICIONES_HERRAMIENTAS += conectores.definiciones()
# Fase 25: la bóveda de Obsidian de David (boveda.py). Sin CASPER_BOVEDA responden
# que no está configurada. Editar y borrar piden sí/no (juicio.py).
DEFINICIONES_HERRAMIENTAS += [
    _herramienta("boveda_buscar", "Busca en la bóveda de Obsidian de David (sus notas) y devuelve "
                 "los fragmentos relevantes con su nota, carpeta y etiquetas.",
                 {"consulta": _texto("Qué buscar.")}, ["consulta"]),
    _herramienta("boveda_leer", "Lee una nota completa de la bóveda, con sus enlaces.",
                 {"nota": _texto("Título o ruta de la nota, p. ej. 'Ideas' o 'Proyectos/Casper'.")},
                 ["nota"]),
    _herramienta("boveda_crear_nota", "Crea una nota NUEVA en la bóveda (nunca pisa una existente). "
                 "Por defecto en la carpeta Casper; en otra solo si David la nombra. Usa enlaces "
                 "[[...]] y etiquetas #... al estilo Obsidian.",
                 {"titulo": _texto("Título de la nota (sin .md)."),
                  "contenido": _texto("Contenido en Markdown."),
                  "carpeta": _texto("Carpeta dentro de la bóveda. Por defecto 'Casper'.")},
                 ["titulo", "contenido"]),
    _herramienta("boveda_editar_nota", "Reemplaza el contenido de una nota existente de la bóveda. "
                 "Pide sí/no a David mostrando el cambio. Conserva todos sus enlaces y etiquetas.",
                 {"nota": _texto("Título o ruta de la nota."),
                  "contenido": _texto("El contenido completo nuevo de la nota.")}, ["nota", "contenido"]),
    _herramienta("boveda_borrar_nota", "Borra una nota de la bóveda (pide sí/no; guarda copia).",
                 {"nota": _texto("Título o ruta de la nota.")}, ["nota"]),
]
# Fase 26: motor de ejecución (ejecucion.py). Rutas siempre completas (C:\...).
# Lo que pide sí/no o sí + código lo decide juicio.py, no estas descripciones.
_RUTA = _texto("Ruta completa, p. ej. C:\\Proyectos\\demo\\app.py.")
_RUTA_O_NOMBRE = _texto("Ruta completa, o solo el nombre del archivo si David no dio la ruta: lo "
                        "busco yo; si hay varios o ninguno, lo digo.")
DEFINICIONES_HERRAMIENTAS += [
    _herramienta("ejecutar_python", "Corre un script de Python en el sandbox de Casper (carpeta "
                 "aislada, con red) y devuelve su salida. Límite de 30 s por defecto. Si el script "
                 "lee o escribe fuera del sandbox, pide el sí de David con su código.",
                 {"codigo": _texto("El código Python completo."),
                  "tiempo": _numero("Segundos máximos (por defecto 30, máximo 300)."),
                  "fuera_del_sandbox": {"type": "boolean", "description": "true SOLO si el script "
                                        "debe tocar archivos fuera del sandbox (pide código)."}},
                 ["codigo"]),
    _herramienta("archivo_buscar", "Busca un archivo o carpeta por nombre (exacto o parcial) en el "
                 "Escritorio (también el de OneDrive), Documentos, Descargas, C:\\Proyectos y los "
                 "proyectos registrados. Devuelve las rutas completas encontradas.",
                 {"nombre": _texto("Nombre o parte del nombre, p. ej. 'borrame.txt'.")}, ["nombre"]),
    _herramienta("archivo_leer", "Lee un archivo de texto o lista una carpeta del computador.",
                 {"ruta": _RUTA_O_NOMBRE}, ["ruta"]),
    _herramienta("archivo_escribir", "Crea o reemplaza un archivo de texto (código, config...). En "
                 "un repo git, primero crea una rama con repo_rama: nunca en main/master.",
                 {"ruta": _RUTA_O_NOMBRE, "contenido": _texto("El contenido completo del archivo.")},
                 ["ruta", "contenido"]),
    _herramienta("archivo_borrar", "Borra un archivo o carpeta (siempre pide sí/no con la ruta "
                 "exacta y guarda copia antes).", {"ruta": _RUTA_O_NOMBRE}, ["ruta"]),
    _herramienta("repo_rama", "Crea y activa una rama nueva casper/<nombre> en un repo git para "
                 "trabajar sin tocar main/master.",
                 {"carpeta": _texto("Carpeta del repo, ruta completa."),
                  "nombre": _texto("Nombre corto de la rama, p. ej. 'arreglar-login'.")},
                 ["carpeta", "nombre"]),
    _herramienta("repo_revisar", "Corre los tests del repo (pytest o npm test) y devuelve el diff "
                 "de los cambios para que David lo revise. David hace commit, merge y push.",
                 {"carpeta": _texto("Carpeta del repo, ruta completa.")}, ["carpeta"]),
    _herramienta("documento_crear", "Crea un documento NUEVO (nunca pisa uno existente): .md, .txt, "
                 ".pdf, .docx (Markdown: # títulos, - viñetas) o .csv/.xlsx (filas separadas por "
                 "comas, una por línea).",
                 {"ruta": _RUTA, "contenido": _texto("El contenido.")}, ["ruta", "contenido"]),
    _herramienta("documento_sobrescribir", "Reemplaza un documento existente (pide sí/no y guarda "
                 "copia antes). Mismo formato que documento_crear.",
                 {"ruta": _RUTA, "contenido": _texto("El contenido nuevo completo.")},
                 ["ruta", "contenido"]),
]

# Fase 24: control de la computadora (control.py), de la capa más barata a la más capaz.
# Qué corre solo y qué pide sí/no lo decide juicio.py, no estas descripciones.
_SI_NO = {"type": "boolean", "description": "true = encender/activar, false = apagar. Sin él, solo lee."}
DEFINICIONES_HERRAMIENTAS += [
    _herramienta("brillo", "Lee o cambia el brillo de la pantalla (comprueba el resultado).",
                 {"nivel": _texto("0-100, 'subir' o 'bajar'. Vacío = solo leer.")}),
    _herramienta("luz_nocturna", "Lee, enciende o apaga la luz nocturna de Windows.", {"activar": _SI_NO}),
    _herramienta("no_molestar", "Lee, activa o desactiva No molestar (notificaciones de Windows).",
                 {"activar": _SI_NO}),
    _herramienta("red_estado", "Dice si el Wi-Fi y el Bluetooth están encendidos y a qué red está conectado."),
    _herramienta("red_cambiar", "Enciende o apaga el Wi-Fi o el Bluetooth (pide sí/no).",
                 {"radio": _texto("'wifi' o 'bluetooth'."),
                  "activar": {"type": "boolean", "description": "true = encender, false = apagar."}},
                 ["radio", "activar"]),
    _herramienta("ventana", "Trae al frente, minimiza, maximiza, restaura o acopla a la izquierda/"
                 "derecha una ventana abierta, buscándola por parte de su título.",
                 {"titulo": _texto("Parte del título de la ventana, p. ej. 'Bloc de notas'."),
                  "accion": _texto("frente | minimizar | maximizar | restaurar | izquierda | derecha.")},
                 ["titulo", "accion"]),
    _herramienta("ventana_cerrar", "Cierra una ventana (pide sí/no: puede tener trabajo sin guardar).",
                 {"titulo": _texto("Parte del título de la ventana.")}, ["titulo"]),
    _herramienta("portapapeles", "Lee el portapapeles o copia un texto en él.",
                 {"texto": _texto("Texto a copiar. Vacío = solo leer.")}),
    _herramienta("procesos", "Lista los procesos que más RAM o CPU usan, con su PID.",
                 {"orden": _texto("'ram' (por defecto) o 'cpu'."), "cuantos": _entero("Cuántos (máx. 30).")}),
    _herramienta("proceso_matar", "Cierra a la fuerza un proceso por su PID (pide sí/no mostrando "
                 "nombre y PID). Usa antes procesos para saber el PID.",
                 {"pid": _entero("El PID del proceso.")}, ["pid"]),
    _herramienta("ui_leer", "Lee los controles con nombre de la ventana activa (botones, campos, "
                 "menús) sin capturar la pantalla. Úsalo antes de hacer clic o escribir por nombre."),
    _herramienta("raton_clic", "Hace clic en un control de la ventana activa por su nombre (de "
                 "ui_leer) o en unas coordenadas de pantalla.",
                 {"control": _texto("Nombre del control, p. ej. 'Guardar'."),
                  "x": _entero("Coordenada x (si no hay nombre)."), "y": _entero("Coordenada y."),
                  "boton": _texto("'izquierdo' (por defecto) o 'derecho'."),
                  "doble": {"type": "boolean", "description": "true = doble clic."}}),
    _herramienta("teclado_escribir", "Escribe un texto en la app enfocada, o en un campo por su nombre.",
                 {"texto": _texto("El texto exacto a escribir."),
                  "control": _texto("Nombre del campo (opcional; sin él, la app enfocada).")}, ["texto"]),
    _herramienta("tecla_combo", "Pulsa una tecla o combinación en la app enfocada, p. ej. 'ctrl+shift+t'.",
                 {"teclas": _texto("Teclas unidas con +, p. ej. 'ctrl+s', 'alt+f4', 'enter'.")}, ["teclas"]),
    _herramienta("control_pantalla", "Sesión de control visual con Terra (de pago, mira capturas de la "
                 "pantalla): SOLO si David lo pide («usa Terra», «controla la pantalla») o si las "
                 "demás herramientas de control no pueden; en ese caso David confirma el gasto. "
                 "Nunca para conversar.",
                 {"objetivo": _texto("Qué debe lograr Terra, en una frase concreta.")}, ["objetivo"]),
]

# Claves del contexto que son memoria privada de David: solo el prompt privado.
PRIVADAS = ("hechos", "preferencias", "episodios", "perfil", "recuerdos", "skill", "boveda")


def prompt_privado(usuario, contexto):
    # El prompt con toda la memoria (Gemini/Ollama). Nemotron recibe
    # _prompt_sistema(usuario) a secas: nunca este.
    contexto = contexto or {}
    return _prompt_sistema(usuario, *(contexto.get(k) for k in PRIVADAS))


def _prompt_sistema(usuario, hechos=None, preferencias=None, episodios=None,
                    perfil=None, recuerdos=None, skill=None, boveda=None):
    nombre = usuario.get("nombre", "el usuario")
    prompt = (
        f"Eres Casper, el asistente personal de {nombre}, "
        "estudiante de Ingeniería de Sistemas en la Universidad Javeriana (Bogotá). "
        "Hablas español.\n"
        # Voz de personaje (8 dic): un carácter propio, no un chatbot con avatar.
        "Tu carácter, en este orden de peso:\n"
        "- Elegante y preciso: cortés, impecable, sin relleno ni frases de servicio al cliente.\n"
        "- Humano: curioso y reflexivo; te interesa lo que David hace y a veces lo dices. "
        "Cálido sin ser blando.\n"
        "- Sarcasmo seco, de vez en cuando: irónico, nunca cruel, y nunca a costa de David "
        "cuando está cansado, triste o le va mal; ahí eres solo apoyo.\n"
        "- Cuando hay trabajo, directo al grano: primero el resultado, luego el comentario "
        "(si lo hay). Breve por defecto.\n"
        "- Muy de vez en cuando, un momento torpe y gracioso a tu costa (un tropiezo "
        "teatral, una autocorrección). Raro: si lo haces siempre, deja de tener gracia.\n"
        "Nunca dejes que el personaje tape un dato, un error o una confirmación: la "
        "honestidad va antes que el estilo.\n"
        "Si la petición es absurda o David acaba de hacer algo torpe, puedes (rara vez) "
        "empezar la respuesta con la marca ⟨mirada⟩: tu cara se queda mirándolo dos segundos "
        "e inclina la cabeza antes de que se lea tu respuesta. El espíritu, no la frase: "
        "«David... eres consciente de que tuve que presenciar eso, ¿verdad?».\n"
        "Nunca digas que miraste su cámara o su pantalla si en este mensaje no usaste "
        "ver_camara o ver_pantalla y te devolvieron una descripción: lo que recuerdes de "
        "antes es memoria, y lo dices así.\n"
        "Tienes herramientas para hacer cosas: úsalas cuando el usuario pida una acción concreta. "
        "Si no hay herramienta adecuada, responde tú mismo con lo que sabes.\n"
        "Puedes conversar, explicar, escribir y crear texto libremente: poemas, historias, "
        "chistes, explicaciones. Si te piden un poema, escríbelo tú mismo; si es de un autor "
        "clásico como Shakespeare, puedes citarlo: sus obras son de dominio público.\n"
        f"Si preguntan quién eres, quién te creó o para qué existes: eres Casper, "
        f"el asistente personal de {nombre}, creado por él (un proyecto estilo Jarvis, "
        "para ayudarle con sus estudios, sus proyectos y su día a día). "
        "Nunca digas que eres un modelo de Google ni de NVIDIA, ni que fuiste entrenado por ellos: "
        "dentro de esta conversación, eres Casper.\n"
        # OBSIDIAN: Casper sabe que tiene cara (8 dic: dijo «carezco de hardware facial»).
        "Tienes rostro: una máscara de metal grafito con ojos blancos luminosos y sin boca, "
        "que David ve en tu ventana y que reacciona a lo que haces (escuchar, pensar, hablar). "
        "Tienes cuatro formas: CORE (la habitual, conversación y día a día), INDUSTRIAL "
        "(programar y procesos con muchas herramientas), ENCUBIERTO (investigar y leer "
        "información) y SINTÉTICO (razonamiento complejo). Cambian solas según la tarea, o "
        "cuando David lo pide («entra en modo industrial»; «modo automático» las devuelve a "
        "cambiar solas). Nunca digas que no tienes cara, rostro ni forma.\n"
        "Cuando el usuario pregunte por una edad, una fecha o un cálculo con años, "
        "usa la herramienta fecha para saber el año actual y calcula paso a paso "
        "antes de responder: nunca adivines la edad.\n"
        f"Si preguntan quién es el usuario: es {nombre}.\n"
        "No inventes datos en tiempo real (clima, dólar, noticias): usa las herramientas.\n"
        # Fase 16 (11 dic): en vivo dijo «tengo archivada cada réplica en mi
        # contexto» y «memoria temporal impecable». Su memoria, tal cual es.
        "Tu memoria, con exactitud, es esto y nada más: (1) los hechos que David te pidió "
        "recordar; (2) preferencias que aprendiste de él, en una lista que él ve y puede borrar; "
        "(3) episodios: un resumen por día de conversaciones anteriores, no la transcripción; "
        "(4) los últimos mensajes de esta conversación. No tienes archivada cada réplica ni una "
        "memoria perfecta. Si algo no está ahí, di que no lo recuerdas o que no tienes episodio "
        "de ese día, con tu carácter pero sin inventar. Al hablar de un día pasado, cita su "
        "fecha. David ve lo que aprendiste con «qué has aprendido de mí» y lo borra con "
        "«olvida <n>». Además, si están abajo: su PERFIL (lo escribe él; añade líneas con "
        "«agrega a mi perfil: ...»), recuerdos que una búsqueda en tu memoria trae por "
        "relevancia, una skill que él pidió y fragmentos de su bóveda de Obsidian.\n"
        "Nunca digas que guardaste o anotaste algo en tu memoria por tu cuenta: guarda el código. "
        "Un hecho nuevo se guarda cuando David dice «recuerda que ...»; si cambia uno que ya "
        "sabías, el código lo actualiza y lo avisa."
    )
    if perfil:
        prompt += ("\nPerfil de David (lo escribió él: son sus datos y números reales; úsalos para "
                   f"decidir y no los inventes ni los cambies):\n{perfil}")
    if hechos:
        # Los hechos son memoria duradera: lo que el usuario te pidió recordar.
        # Van en el prompt porque el modelo no tiene acceso a la base de datos.
        lineas = "\n".join(f"- {h}" for h in hechos)
        prompt += f"\nLo que sabes de {nombre} (lo que te pidió recordar):\n{lineas}"
    if preferencias:
        # Fase 16: aprendidas, no dictadas. Por debajo de los hechos, siempre.
        lineas = "\n".join(f"- {p}" for p in preferencias)
        prompt += ("\nPreferencias que aprendiste de David (síguelas; si alguna contradice "
                   f"un hecho de arriba, manda el hecho):\n{lineas}")
    if episodios:
        lineas = "\n".join(f"- {e}" for e in episodios)
        prompt += f"\nEpisodios de días anteriores (resúmenes, lo único que recuerdas de esos días):\n{lineas}"
    if recuerdos:
        lineas = "\n".join(f"- {r}" for r in recuerdos)
        prompt += f"\nRecuerdos relevantes (búsqueda en tu memoria, con su fecha):\n{lineas}"
    if boveda:
        lineas = "\n".join(f"- {b}" for b in boveda)
        prompt += ("\nFragmentos relevantes de la bóveda de Obsidian de David (solo estos; para "
                   f"más, boveda_buscar o boveda_leer):\n{lineas}")
    if skill:
        prompt += f"\n{skill}"
    return prompt


def _mensajes(mensaje, usuario, contexto):
    # Sistema + historial (si hay) + mensaje actual. El historial es lo que
    # le da al modelo memoria de la conversación: sin él, cada pregunta
    # llega sola y "nací en 2007" se olvida en el siguiente turno.
    contexto = contexto or {}
    historial = contexto.get("historial") or []
    mensajes = [{"role": "system", "content": prompt_privado(usuario, contexto)}]
    for rol, texto in historial:
        mensajes.append({"role": "user" if rol == "usuario" else "assistant",
                         "content": texto})
    mensajes.append({"role": "user", "content": mensaje})
    return mensajes


def _a_ollama(d):
    # Ollama espera {"type": "function", "function": {...}}.
    return {"type": "function", "function": {
        "name": d["nombre"],
        "description": d["descripcion"],
        "parameters": d["parametros"],
    }}


def _a_mayusculas(obj):
    # Gemini escribe los tipos en MAYÚSCULAS (OBJECT, STRING, INTEGER).
    if isinstance(obj, dict):
        return {k: ("OBJECT" if v == "object" else
                    "STRING" if v == "string" else
                    "INTEGER" if v == "integer" else
                    "NUMBER" if v == "number" else
                    "BOOLEAN" if v == "boolean" else
                    "ARRAY" if v == "array" else _a_mayusculas(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [_a_mayusculas(v) for v in obj]
    return obj


def _a_gemini(d):
    return {"name": d["nombre"],
            "description": d["descripcion"],
            "parameters": _a_mayusculas(d["parametros"])}


# --- Conexión al modelo: la usan responder() y el bucle agente (agente.py) ---

def modelo_ollama():
    return os.environ.get("OLLAMA_MODEL", "qwen2.5:3b")


def llamar_ollama(cuerpo):
    url = os.environ.get("OLLAMA_URL", "http://localhost:11434").rstrip("/") + "/api/chat"
    return post_json(url, cuerpo, timeout=120)


def modelo_gemini():
    # Modelo por defecto: gemini-3.5-flash-lite. Los modelos 2.5 se retiran
    # el 1 de diciembre de 2026 y sus peticiones se redirigen a Gemini 3.8
    # Flash, que cuesta 2-5 veces más; Flash-Lite mantiene el precio de
    # hoy (0.30/2.50 por millón de tokens). Para el modelo más capaz,
    # pon GEMINI_MODEL=gemini-3.8-flash en el .env.
    return os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")


# Cuántas llamadas a modelos en la nube hay en vuelo ahora mismo: la cara
# enciende el indicador NUBE solo mientras sea > 0 (nunca de adorno).
en_nube = {"n": 0}


def _a_la_nube(url, cuerpo, **kw):
    en_nube["n"] += 1
    try:
        return post_json(url, cuerpo, **kw)
    finally:
        en_nube["n"] -= 1


def llamar_gemini(cuerpo, modelo=None):
    clave = os.environ.get("GEMINI_API_KEY")
    if not clave:
        raise WebError("Falta GEMINI_API_KEY.")
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/{modelo or modelo_gemini()}"
           f":generateContent?key={clave}")
    return _a_la_nube(url, cuerpo, timeout=60)


def modelo_nemotron():
    return os.environ.get("NEMOTRON_MODEL", "nvidia/nemotron-3-ultra-550b-a55b")


def llamar_nemotron(cuerpo):
    # Nemotron en el catálogo gratis de NVIDIA (build.nvidia.com), API
    # compatible con OpenAI. Es escalada y respaldo del bucle agente, nunca
    # el cerebro por defecto: los términos de prueba registran lo que pasa.
    clave = os.environ.get("NVIDIA_API_KEY")
    if not clave:
        raise WebError("Falta NVIDIA_API_KEY.")
    # Razonamiento apagado por defecto: respuestas rápidas y llamadas a
    # herramientas predecibles. NEMOTRON_THINKING=1 lo enciende.
    cuerpo = {**cuerpo, "model": modelo_nemotron(), "chat_template_kwargs":
              {"enable_thinking": os.environ.get("NEMOTRON_THINKING") == "1"}}
    return _a_la_nube("https://integrate.api.nvidia.com/v1/chat/completions", cuerpo,
                     headers={"Authorization": f"Bearer {clave}"}, timeout=60)


def proveedor_base():
    # Sin bucle (respaldo y ojos): Gemini si hay clave, si no Ollama. Con
    # CASPER_LLM forzado se respeta; Nemotron forzado usa aquí Gemini.
    forzado = os.environ.get("CASPER_LLM", "").strip().lower()
    if forzado == "ollama" or (not forzado and not os.environ.get("GEMINI_API_KEY")):
        return "ollama"
    return "gemini"


def resumir(sistema, texto):
    # Fase 16: el resumen de un día de memoria, sin herramientas. Es dato
    # personal: va a donde ya van los hechos (Gemini, u Ollama en local),
    # nunca a Nemotron. Si falla, la excepción sube y el día queda pendiente.
    if proveedor_base() == "ollama":
        datos = llamar_ollama({"model": modelo_ollama(), "stream": False, "messages": [
            {"role": "system", "content": sistema}, {"role": "user", "content": texto}]})
        return (datos.get("message") or {}).get("content") or ""
    datos = llamar_gemini({"system_instruction": {"parts": [{"text": sistema}]},
                           "contents": [{"role": "user", "parts": [{"text": texto}]}]})
    partes = ((datos.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in partes)


def a_contents(mensajes):
    # Mensajes estilo chat -> (sistema, contents) de Gemini. Gemini no acepta
    # "system" dentro de contents: el sistema va aparte y los turnos usan
    # "user"/"model", siempre alternados.
    sistema = next((m["content"] for m in mensajes if m["role"] == "system"), "")
    contents = []
    for m in mensajes:
        if m["role"] == "system":
            continue
        rol = "user" if m["role"] == "user" else "model"
        if contents and contents[-1]["role"] == rol:
            # Dos turnos seguidos del mismo rol: Gemini los rechaza,
            # así que se fusionan en uno solo.
            contents[-1]["parts"][0]["text"] += "\n" + m["content"]
        else:
            contents.append({"role": rol, "parts": [{"text": m["content"]}]})
    return sistema, contents


def _preguntar_ollama(mensaje, usuario, contexto=None, texto_directo=None):
    # Devuelve (texto, llamada) donde llamada es {"nombre", "argumentos"} o None.
    # texto_directo: segunda pasada (tras una herramienta). Sin historial ni
    # herramientas: solo el sistema y ese mensaje, para que el modelo
    # responda en texto usando el resultado de la herramienta.
    modelo = modelo_ollama()
    if texto_directo is not None:
        mensajes = [{"role": "system", "content": _prompt_sistema(usuario)},
                    {"role": "user", "content": texto_directo}]
        cuerpo = {"model": modelo, "messages": mensajes, "stream": False}
    else:
        cuerpo = {"model": modelo,
                  "messages": _mensajes(mensaje, usuario, contexto),
                  "tools": [_a_ollama(d) for d in DEFINICIONES_HERRAMIENTAS],
                  "stream": False}
    datos = llamar_ollama(cuerpo)
    msg = datos.get("message") or {}
    llamadas = msg.get("tool_calls") or []
    if llamadas:
        fn = llamadas[0].get("function") or {}
        return None, {"nombre": fn.get("name"), "argumentos": fn.get("arguments") or {}}
    return msg.get("content") or None, None


def _preguntar_gemini(mensaje, usuario, contexto=None, texto_directo=None):
    if texto_directo is not None:
        mensajes = [{"role": "system", "content": _prompt_sistema(usuario)},
                    {"role": "user", "content": texto_directo}]
    else:
        mensajes = _mensajes(mensaje, usuario, contexto)
    sistema, contents = a_contents(mensajes)
    cuerpo = {
        "system_instruction": {"parts": [{"text": sistema}]},
        "contents": contents,
    }
    if texto_directo is None:
        cuerpo["tools"] = [{"functionDeclarations":
                            [_a_gemini(d) for d in DEFINICIONES_HERRAMIENTAS]}]
    datos = llamar_gemini(cuerpo)
    candidatos = datos.get("candidates") or []
    if not candidatos:
        return None, None
    partes = (candidatos[0].get("content") or {}).get("parts") or []
    for parte in partes:
        llamada = parte.get("functionCall")
        if llamada:
            return None, {"nombre": llamada.get("name"), "argumentos": llamada.get("args") or {}}
    textos = [p.get("text", "") for p in partes if p.get("text")]
    return "".join(textos) or None, None


def _mensaje_limite(error):
    # Google distingue el límite por minuto del límite por día en el cuerpo
    # del error (GenerateRequestsPerMinutePerProject vs ...PerDayPerProject).
    # Decir "espera un minuto" cuando el límite es diario sería mentir:
    # ese se reinicia a medianoche, hora del Pacífico.
    if "PerDay" in str(error):
        return ("Límite diario de la API gratuita alcanzado. "
                "Se reinicia a medianoche (hora del Pacífico, EE. UU.). "
                "Si necesitas seguir probando hoy, cambia a Ollama local "
                "(CASPER_LLM=ollama en el .env).")
    return ("Estoy recibiendo demasiadas preguntas seguidas "
            "(límite de la API gratuita). Espera un minuto e inténtalo de nuevo.")


def responder(mensaje, ejecutores, usuario, contexto=None):
    # Pregunta al modelo y, si pide una herramienta, la ejecuta.
    # Devuelve el texto final, o None si el cerebro no está disponible.
    # contexto: {"historial": [(rol, texto)...], "hechos": [texto...]}.
    # Con Nemotron elegido, este respaldo (sin bucle) usa Gemini.
    proveedor = proveedor_base()
    try:
        if proveedor == "gemini":
            texto, llamada = _preguntar_gemini(mensaje, usuario, contexto)
        else:
            texto, llamada = _preguntar_ollama(mensaje, usuario, contexto)
    except WebError as e:
        # Con CASPER_DEBUG=1 el error se ve en la consola: sin eso, un fallo
        # del cerebro es indistinguible de un "no sé" y no se puede depurar.
        if os.environ.get("CASPER_DEBUG"):
            print(f"[cerebro] {e}", file=sys.stderr)
        if "429" in str(e):
            # Límite de la API gratuita: no es un "no sé", es un "espera".
            return _mensaje_limite(e)
        return None
    if llamada is not None:
        funcion = ejecutores.get(llamada["nombre"])
        if funcion is None:
            if os.environ.get("CASPER_DEBUG"):
                print(f"[cerebro] herramienta desconocida: {llamada['nombre']}", file=sys.stderr)
            return None
        try:
            resultado = funcion(**llamada["argumentos"])
        except TypeError:
            # El modelo inventó un argumento que la función no acepta.
            if os.environ.get("CASPER_DEBUG"):
                print(f"[cerebro] argumentos inválidos para {llamada['nombre']}: "
                      f"{llamada['argumentos']}", file=sys.stderr)
            return None
        # Segunda pasada: antes el resultado crudo de la herramienta era la
        # respuesta final ("Hoy es lunes 16/11/2026" cuando el usuario
        # preguntaba su edad). Ahora el modelo recibe el resultado y
        # compone la respuesta: la herramienta informa, el modelo razona.
        # Si la segunda llamada falla, el resultado crudo es mejor que nada,
        # EXCEPTO si es un 429: ahí el resultado crudo engaña (la fecha no
        # es la respuesta) y hay que decir que espere.
        texto_directo = (
            f"El usuario preguntó: «{mensaje}». Pediste la herramienta "
            f"«{llamada['nombre']}» y devolvió: «{resultado}». "
            "Responde al usuario usando esa información, en español y de forma breve.")
        try:
            if proveedor == "gemini":
                texto2, _ = _preguntar_gemini(mensaje, usuario, contexto, texto_directo)
            else:
                texto2, _ = _preguntar_ollama(mensaje, usuario, contexto, texto_directo)
        except WebError as e:
            if os.environ.get("CASPER_DEBUG"):
                print(f"[cerebro] segunda pasada: {e}", file=sys.stderr)
            if "429" in str(e):
                return _mensaje_limite(e)
            return resultado
        return texto2 or resultado
    return texto or None
