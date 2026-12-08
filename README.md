# Casper

Casper es un asistente personal desarrollado en Python.

Su objetivo es evolucionar progresivamente hasta convertirse en un asistente capaz de interactuar de forma cercana con el entorno tecnológico de su usario.

## Casperv1

La primera versión de Casper se centra en la interacción mediante chat de texto.

### Capacidades

- Resolución de problemas matemáticos.
- Ayuda con programación.
- C y C++.
- Java.
- Python.
- Oracle SQL.
- Bash.
- Git.
- GitHub.
- Bash en Windows y Linux.

### Restricciones actuales

Casper v1 no:

- Manipula archivos del computador.
- Crea programas automáticamente en el computador.
- Ejecuta comandos automáticamente.
- Controla dispositivos externos.
- Utiliza interacción por voz.

## Tecnologías

- Python
- Git
- GitHub

## Cómo ejecutar

```bash
python -m pip install -r requirements.txt
python src/main.py
```

## Fase 4 — Poderes web

Casper consulta APIs reales por internet:

- `clima <ciudad>` — clima actual (Open-Meteo, gratis y sin clave).
- `dolar` — precio del dólar en pesos (ExchangeRate-API, gratis y sin clave).
- `convertir <cantidad> <moneda> a <moneda>` — ej. `convertir 100 usd a cop`.
- `noticias` — titulares de tecnología (Hacker News). Con una clave gratis de
  [NewsAPI](https://newsapi.org) guardada como variable de entorno
  `NEWS_API_KEY` (o en un archivo `.env`, ver `.env.example`), muestra
  titulares generales de Colombia. Las claves nunca van en el código.

## Fase 5 — Voz

Casper habla y escucha (todo opcional: sin micrófono o sin las librerías,
los comandos avisan en vez de romperse):

- `decir <texto>` — Casper lo dice en voz alta (pyttsx3, offline, voces SAPI).
- `escuchar` — graba 5 segundos del micrófono, lo transcribe con Google
  (gratis, sin clave) y procesa lo que dijiste como si lo hubieras escrito.
- `voz on` / `voz off` — activa o desactiva que Casper hable sus respuestas.

En Windows, si no hay voz en español instalada, Windows la descarga en
Configuración → Hora e idioma → Voz. El micrófono necesita permiso de la app.

## Fase 6 — Cerebro (LLM)

Cuando ningún comando coincide, Casper le pregunta a un modelo de lenguaje,
que puede responder con texto o llamar a uno de sus comandos como herramienta.
Así entiende paráfrasis ("deshazte de la primera nota"), conversación
("¿cómo estás?") y preguntas de conocimiento ("¿cuál es la fórmula de
la velocidad?"). Si el cerebro no está disponible, Casper contesta como antes.

**Opción A — Ollama (local, gratis, sin clave, recomendado):**

1. Instala Ollama desde https://ollama.com
2. Descarga el modelo: `ollama pull qwen2.5:3b`
3. Listo: sin `GEMINI_API_KEY`, Casper usa Ollama.

**Opción B — Gemini (nube, gratis con clave):**

1. Crea una clave gratis en https://aistudio.google.com/app/apikey
2. Copia `.env.example` a `.env` y pon tu `GEMINI_API_KEY`: desde
   OBSIDIAN, Casper elige el modelo solo (ver más abajo).

El modelo por defecto es `gemini-3.5-flash-lite`: los modelos 2.5 se
retiran el 1 de diciembre de 2026 y sus peticiones se redirigen a Gemini
3.8 Flash, que cuesta 2-5 veces más. Para el modelo más capaz, pon
`GEMINI_MODEL=gemini-3.8-flash` en el `.env`.

El modelo NO puede usar: apagar, reiniciar, bloquear, decir, voz, escuchar
ni salir. Las acciones destructivas y el control de voz los inicia solo
el humano. Las claves viven en variables de entorno o en `.env`, nunca en
el código.

**Límites (429):** Casper distingue el límite por minuto del límite por
diario leyendo el cuerpo del error de Google: si es por minuto, dice que
esperes un minuto; si es diario, dice que se reinicia a medianoche (hora
del Pacífico) y sugiere Ollama local para seguir probando. El código HTTP
solo no basta: dos 429 idénticos pueden significar cosas distintas.

**Segunda pasada:** cuando el modelo llama a una herramienta, Casper
ejecuta y le devuelve el resultado para que componga la respuesta final
(la herramienta informa, el modelo razona). Sin esto, "nací en 2007, eso
significa que tengo cuántos años?" devolvía la fecha cruda porque el
modelo había llamado a `fecha` para calcular la edad. Si la segunda
llamada falla, se devuelve el resultado crudo. El prompt también fija la
identidad: Casper es Casper, creado por David — nunca un modelo de Google.

## OBSIDIAN — Cerebro autónomo, cara y voz

**Cerebro autónomo.** Ya no hay botón «Cambiar cerebro»: Casper elige el
modelo en cada mensaje (`agente.elegir_cerebro`, una función pura):

| La tarea | Modelo |
|---|---|
| Visión (cámara, pantalla) y datos personales (correo, calendario, Drive, memoria) | Gemini, siempre |
| Razonamiento duro, análisis largo, código, síntesis | Nemotron desde el inicio (o Gemini Pro si `GEMINI_MODEL_PRO` está) |
| Conversación diaria y datos rápidos | Gemini Flash-Lite (con la escalada de siempre si usa muchas herramientas) |
| Sin `GEMINI_API_KEY`, o sin red | Ollama local, si está; si no, error honesto |

Nemotron (NVIDIA registra lo que recibe) solo ve el mensaje actual: nunca
el historial ni los hechos de la memoria, y si el turno lee correo,
calendario, Drive o la cámara, lo que queda del turno no va a NVIDIA. La
barra superior de la cara muestra el modelo activo, y si preguntas qué
modelo usó, Casper lo dice.

**Vía de emergencia:** `CASPER_LLM=ollama|gemini|nemotron` en el `.env`
fuerza un cerebro (por si uno se porta mal). Sin interfaz: déjala
comentada para que Casper elija solo.

**Cara.** `.venv\Scripts\python.exe -m src.cara`. Paleta, tipografías y
tiempos en `src/diseno.py`; el rostro, sus cuatro formas y su máquina de
estados en `src/avatar.py`. Las fuentes (Space Grotesk, IBM Plex Mono,
Inter, Rajdhani; licencia OFL) vienen en `assets/fonts/` y se cargan solo
para Casper, sin instalarlas en Windows; si faltaran, se usan Bahnschrift,
Consolas y Segoe UI.

**Voz.** Por defecto, la voz neuronal `es-ES-AlvaroNeural` de Microsoft
(gratis, vía `edge-tts`), un poco más lenta y grave. Se cambia en la cara:
Configuración → Voz (Álvaro, Jorge, Gonzalo, Tomás o «solo voz de
Windows»), o en `preferencias.json` (`voz`, `voz_velocidad`, `voz_tono`,
`voz_local`). Ojo: con la voz neuronal, el texto que Casper dice viaja a
Microsoft para sintetizarse (se enciende NUBE). Sin red, habla con la voz
de Windows. La escucha sigue mientras hablas y cierra tras 1,8 s de
silencio (tope de 60 s).

## Fase 7 — Memoria

Casper recuerda en dos niveles, ambos en SQLite (`casper.db`, ignorado por Git):

- **Historial:** cada turno de la conversación queda guardado. El cerebro
  recibe los últimos 8, así que "nací en 2007" sirve para responder
  "¿cuántos años tengo?" en el turno siguiente. Se poda a 100 turnos.
- **Hechos:** lo que TÚ le pides que recuerde, y solo eso:
  `recuerda que nací en 2007`, `recuerda que prefiero respuestas cortas`.
  El cerebro los ve en cada mensaje, incluso después de reiniciar.
  `que sabes de mi` los lista, `olvida <n>` borra uno.

Nada se guarda solo: Casper no adivina qué es importante ni extrae datos
de la conversación sin que se lo pidas. La memoria duradera es una
decisión del usuario, no un efecto secundario.

## Fase 8 — Proactividad

Casper ya no solo responde cuando le hablan: cada mañana prepara el
informe solo y te lo muestra cuando lo abres.

- **Informe enriquecido:** `resumen` ahora trae, además de la fecha, las
  tareas y las notas, el clima de Bogotá, el precio del dólar y los
  recordatorios pendientes. Sin internet, esas líneas se omiten: un
  informe incompleto es mejor que ningún informe.
- **Modo de una sola vez:** `python src/main.py --briefing` genera el
  informe, lo imprime, lo guarda en `briefing.txt` y sale sin abrir el
  bucle interactivo. Está hecho para que lo lance el Programador de
  tareas de Windows cada mañana.
- **Al abrir Casper:** si existe el informe de hoy, lo muestra una sola
  vez y lo borra. Un informe de otro día está caducado y se borra sin
  mostrar.

**Programar el informe (Windows, una sola vez):**

1. Abre el Programador de tareas → Crear tarea básica.
2. Desencadenador: Diariamente, 6:00 AM.
3. Acción: Iniciar un programa.
   - Programa: `C:\Proyectos\Casper\.venv\Scripts\python.exe`
   - Argumentos: `src\main.py --briefing`
   - Iniciar en: `C:\Proyectos\Casper`
4. Listo: cada mañana el informe queda en `briefing.txt` y Casper te lo
   muestra al abrirlo.

## Fase 13 — Cuentas conectadas

Casper lee tu Gmail, tu Google Calendar, tus archivos de Google Drive y
tus repos de GitHub, y controla Spotify ("¿qué tengo mañana?", "pon mi
lista de estudio", "mándale un correo a Sara diciendo que sí").

- Primero solo lectura: enviar un correo, crear un evento o cambiar una
  lista de Spotify **siempre** te pregunta antes (`si` / `no`).
- Cada servicio se conecta una vez: `src\main.py --conectar gmail`
  (pasos en [docs/conectar-cuentas.md](docs/conectar-cuentas.md)).
- Los tokens viven en `credenciales/`, fuera de git.
- Añadir otra app: [docs/nueva-app.md](docs/nueva-app.md).
- WhatsApp no está: no hay API oficial para cuentas personales.

## Cómo correr las pruebas

```bash
pip install -r requirements.txt
python -m pytest
```
