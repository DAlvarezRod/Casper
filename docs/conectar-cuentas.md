# Conectar las cuentas y claves de Casper

Guía de lo que necesita una clave o un permiso: cuentas (Gmail, Calendar,
Drive, Spotify, GitHub), búsqueda web, Nemotron, y qué sale de tu equipo
con los ojos, la memoria y la voz. Todo es opcional: Casper funciona con
cualquier subconjunto y dice claramente lo que le falta.

Casper puede leer tu correo, tu calendario, tus archivos de Drive, tus
repos de GitHub y controlar Spotify. Cada servicio se conecta **una sola
vez**; después el token se guarda en `credenciales/cuentas.json` y se
refresca solo.

> `credenciales/` está en `.gitignore`: tus tokens nunca van a git.
> En el `.env` solo van los identificadores de las **apps** que creas abajo,
> nunca contraseñas ni tokens de tu cuenta.

Para ver qué está conectado:

```
.venv\Scripts\python.exe src\main.py --conexiones
```

## Qué puede hacer Casper sin preguntarte

Primero solo lectura. Todo lo que **envía, crea o cambia** algo fuera del
portátil (mandar un correo, crear un evento, crear o cambiar una lista de
Spotify) Casper solo lo **propone**: te muestra qué va a hacer y espera tu
`si` o `no`. Reproducir y pausar música no pregunta (es reversible).

| Servicio | Lee | Escribe (siempre con tu "si") |
|---|---|---|
| Gmail | bandeja, búsquedas, correos completos | enviar un correo o respuesta |
| Google Calendar | hoy, mañana, semana, búsquedas | crear un evento |
| Google Drive | listar, buscar, leer texto y Docs | — (solo lectura) |
| Spotify | qué suena, tus listas | crear lista, añadir canción (reproducir/pausar sin preguntar) |
| GitHub | issues, PRs, archivos | — (solo lectura) |

## 1. Google (Gmail, Calendar y Drive): un proyecto, tres consentimientos

Se hace una vez y sirve para los tres.

1. Entra a <https://console.cloud.google.com/> y crea un proyecto
   (por ejemplo `casper`).
2. **APIs y servicios → Biblioteca**: activa **Gmail API**,
   **Google Calendar API** y **Google Drive API**.
3. **APIs y servicios → Pantalla de consentimiento de OAuth** (en la consola
   nueva: "Google Auth Platform → Branding / Audience"):
   - Tipo de usuario: **Externo**. Nombre de la app: `Casper`. Tu correo
     como soporte y como contacto.
   - En **Usuarios de prueba** (Audience → Test users) añade **tu propia
     cuenta de Gmail**. Mientras la app esté "En pruebas" solo esas
     cuentas pueden conectarse, sin verificar nada con Google.
4. **APIs y servicios → Credenciales → Crear credenciales → ID de cliente
   de OAuth** → tipo **App de escritorio** → nombre `Casper`.
5. Copia el **ID de cliente** y el **Secreto del cliente** al `.env`:

   ```
   GOOGLE_CLIENT_ID=...apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=...
   ```

6. Conecta cada servicio (se abre el navegador, eliges tu cuenta y aceptas):

   ```
   .venv\Scripts\python.exe src\main.py --conectar gmail
   .venv\Scripts\python.exe src\main.py --conectar calendario
   .venv\Scripts\python.exe src\main.py --conectar drive
   ```

   Google avisará "Google no verificó esta app": es tu propia app en modo
   de pruebas. Pulsa **Continuar**.

Permisos que pide cada uno (lo mínimo):
- Gmail: leer correo (`gmail.readonly`) y enviar (`gmail.send`). No puede borrar.
- Calendar: eventos (`calendar.events`).
- Drive: solo lectura (`drive.readonly`).

Nota: mientras la app esté "En pruebas", Google caduca el permiso a los
**7 días**. Cuando pase, Casper te dirá "perdió el permiso y necesita
volver a conectarse": repite el `--conectar` de ese servicio. Si se vuelve
molesto, revisa en la consola si te conviene publicar la app para uso
personal (Google mostrará igualmente el aviso de app no verificada).

## 2. Spotify

1. Entra a <https://developer.spotify.com/dashboard> y pulsa **Create app**.
2. Nombre `Casper`, descripción la que quieras.
   **Redirect URI**: `http://127.0.0.1:8888` (exactamente así; `localhost`
   no vale). Pulsa **Add**, marca **Web API** y guarda.
3. En **Settings** copia el **Client ID** al `.env` (no hace falta el
   secreto: Casper usa PKCE):

   ```
   SPOTIFY_CLIENT_ID=...
   ```

4. Si tu app está en modo desarrollo, en **User Management** añade el
   correo de tu cuenta de Spotify.
5. Conecta:

   ```
   .venv\Scripts\python.exe src\main.py --conectar spotify
   ```

Reproducir y pausar desde otra app exige **Spotify Premium** y tener
Spotify abierto en algún dispositivo (portátil o móvil).

Si al conectar Casper dice que **el puerto 8888 está ocupado**, cierra el
programa que lo usa y repite el `--conectar spotify`.

## 3. GitHub (token personal de solo lectura)

1. <https://github.com/settings/personal-access-tokens/new>
   (**Fine-grained token**).
2. Nombre `Casper`, caducidad la que quieras (por ejemplo 90 días).
3. **Repository access**: *All repositories* (o solo los que quieras).
4. **Permissions → Repository permissions**, todo en **Read-only**:
   - Contents
   - Issues
   - Pull requests
   - (Metadata se marca solo)
5. **Generate token** y cópialo. Luego:

   ```
   .venv\Scripts\python.exe src\main.py --conectar github
   ```

   Pega el token cuando lo pida (no se muestra en pantalla). Queda en
   `credenciales/cuentas.json`, nunca en el `.env` ni en git.

## Si algo falla

- **"X no está conectado"**: corre el `--conectar` que indica el mensaje.
- **"Falta GOOGLE_CLIENT_ID en el .env"**: revisa el paso 5 de Google.
- **"perdió el permiso"**: el token caducó o lo revocaste; vuelve a conectar.
- Para desconectar un servicio, borra su entrada en
  `credenciales/cuentas.json` (o el archivo entero) y revoca el acceso en
  tu cuenta (Google: <https://myaccount.google.com/permissions>; Spotify:
  <https://www.spotify.com/account/apps/>; GitHub: borra el token).

## 4. Búsqueda web: Tavily (Fase 14)

Con esta clave Casper puede **investigar**: busca en la web, lee las mejores
páginas y te responde citando sus URLs. Sin clave no se rompe nada: Casper
te dice que la búsqueda web no está configurada y usa Wikipedia, como antes.

**Por qué Tavily** (planes revisados en sus páginas el 5 dic 2026; los
planes cambian, compruébalos antes de decidir):

| | Tavily (elegida) | Brave Search API (alternativa) |
|---|---|---|
| Gratis | Plan "Researcher": **1.000 créditos al mes**, **sin tarjeta** | Sin plan gratis como tal: un crédito mensual (la página de planes dice $5 al mes; la portada, "hasta $20") |
| Coste por búsqueda | 1 crédito (búsqueda básica, la que usa Casper) | $5 por 1.000 búsquedas |
| Tarjeta | No hace falta | Obligatoria para suscribirse |

Casper usa Tavily **solo para buscar** (1 crédito). Las páginas las lee él
mismo, así que ~1.000 investigaciones al mes salen gratis.

Pasos:

1. Entra a <https://app.tavily.com/> y regístrate (con Google o correo).
2. En el panel, copia tu **API key** (empieza por `tvly-`).
3. Pégala en el `.env`:

   ```
   TAVILY_API_KEY=tvly-...
   ```

4. Reinicia Casper. Pruébalo con: `investiga qué pasó hoy con …`.

El `.env` está en `.gitignore`: la clave nunca va a git. Si se acaban los
créditos del mes, la herramienta lo dice (error HTTP 432) hasta que se
reinicien el día 1.

## 5. Nemotron de NVIDIA (cerebro autónomo)

Desde OBSIDIAN no hay botón para elegir cerebro: Casper decide en cada
mensaje (`agente.elegir_cerebro`). Con `NVIDIA_API_KEY`, Nemotron 3 Ultra
(gratis en el catálogo de NVIDIA) entra en tres casos:

- **Razonamiento duro desde el principio**: análisis, código, «explícame a
  fondo», mensajes largos. Si `GEMINI_MODEL_PRO` está puesto, manda Pro.
- **Escalada**: si un turno ya usó 2 herramientas y sigue abierto (un plan
  de verdad), los pasos que faltan van a Nemotron (o a Pro).
- **Respaldo**: si Gemini no responde (sin red, timeout, 503) o agotó la
  cuota del día, responde Nemotron en vez del despachador.

Si Nemotron falla, el turno sigue en Gemini y Casper lo dice. Sin clave no
cambia nada.

Pasos:

1. Entra a <https://build.nvidia.com/> e inicia sesión (no pide tarjeta).
2. Abre el modelo `nemotron-3-ultra-550b-a55b` y pulsa **Get API Key**.
   La clave empieza por `nvapi-`.
3. Pégala en el `.env`:

   ```
   NVIDIA_API_KEY=nvapi-...
   ```

4. Reinicia Casper. La barra superior de la cara muestra qué modelo
   respondió; con `CASPER_DEBUG=1` también lo ves en la consola.

Opcional: `NEMOTRON_MODEL` cambia el modelo (por defecto
`nvidia/nemotron-3-ultra-550b-a55b`) y `NEMOTRON_THINKING=1` enciende el
razonamiento (mejor en problemas difíciles, pero más lento y con llamadas a
herramientas menos predecibles). Viene apagado. Límite del plan gratis:
unas 40 peticiones por minuto.

**Privacidad, en claro.** Los términos de prueba de NVIDIA registran las
entradas y salidas de la API y pueden usarlas para mejorar sus modelos. Por
eso Casper le manda lo mínimo:

- Nemotron **solo ve el mensaje actual**: nunca el historial, los hechos de
  la memoria, los episodios ni las preferencias aprendidas.
- Un mensaje que habla de correo, calendario, Drive, la memoria, la cámara
  o la pantalla va a Gemini desde el principio.
- Si a mitad de turno se lee el correo, el calendario o Drive, se mira la
  cámara o la pantalla, o hay una sesión en vivo abierta, **el resto del
  turno ya no va a NVIDIA**. Si Gemini no responde en ese momento, Casper
  te dice que no puede en vez de mandarlo a Nemotron.
- Las imágenes nunca van a NVIDIA (sección 6).

`CASPER_LLM=ollama|gemini|nemotron` en el `.env` fuerza un cerebro (vía de
emergencia, sin interfaz). Déjala comentada para que Casper elija solo.

## 6. Ojos: un vistazo a la pantalla o la cámara

Casper puede mirar tu pantalla (`ver_pantalla`) o tomar un fotograma de la
cámara (`ver_camara`) y responder sobre lo que ve: "qué hay en mi
pantalla", "lee este error", "qué se ve en la cámara". No hace falta
ninguna clave nueva: la imagen va a Gemini, con la misma `GEMINI_API_KEY`.

Requisitos: `GEMINI_API_KEY` y que `CASPER_LLM` no fuerce `ollama` (el
modelo local solo entiende texto, y Casper te lo dice en vez de inventar).
Para la cámara basta `pip install -r requirements.txt` (MediaPipe trae su
propio OpenCV).

**Privacidad, en claro.**

- Casper **solo** mira si se lo pides en ese mensaje, con palabras como
  "pantalla", "ventana", "este error", "cámara" o "webcam". Una pregunta
  general no captura nada, aunque el modelo intente usar la herramienta:
  el código se lo niega. La única excepción es una sesión en vivo que tú
  abriste (sección 7): mientras dure, la sesión es el permiso.
- Nunca captura por su cuenta: ni en segundo plano, ni en temporizadores,
  ni en recordatorios.
- Fuera de una sesión en vivo, la cámara toma **un** fotograma por petición
  y se apaga enseguida. Nunca graba. No identifica a nadie por su nombre.
- Las capturas **no se guardan**: viven en memoria, se envían al modelo y
  se descartan. Solo si pides guardarla ("mira mi pantalla y guarda la
  captura") se escribe un archivo en `capturas/` (fuera de git) y Casper te
  dice la ruta.
- **La captura incluye TODO lo visible** en la pantalla principal, no solo
  la ventana de la que preguntas: otras ventanas, notificaciones, archivos
  abiertos, pestañas. Antes de decir "mira mi pantalla", cierra o minimiza
  lo que no quieras enviar (por ejemplo, un archivo de contraseñas).
- **La imagen viaja a Google**, igual que todo lo que procesa el cerebro
  por defecto (Gemini). En el **plan gratis** de la API de Gemini, Google
  puede usar lo que le envías (imágenes incluidas) para mejorar sus
  productos, y revisores humanos pueden leerlo. Así lo dicen los términos
  de la API revisados (versiones de abril a octubre de 2025); compruébalo en
  <https://ai.google.dev/gemini-api/terms> antes de confiar en ello. Solo
  con facturación activa (plan de pago) Google dice no usarlo.
- **Credenciales:** Casper tiene la instrucción de no transcribir
  contraseñas, claves ni tokens que vea; si los hay, te avisa de que hay
  credenciales visibles sin repetirlas. Es una instrucción al modelo, no
  una garantía, y la imagen ya habrá llegado a Google: lo único seguro es
  que no estén en pantalla.
- **La visión es solo de Gemini.** La imagen nunca va a Nemotron/NVIDIA
  (sección 5), ni cuando escala ni cuando hace de respaldo, porque su
  nivel gratis registra entradas y salidas. Si es Nemotron quien responde
  ese turno, la herramienta mira con Gemini por dentro y a Nemotron solo le
  llega la descripción en texto. Si Gemini no está disponible, Casper te
  dice que no puede ver ahora: no manda la imagen a otro modelo.

## 7. Ojos en vivo (Fase 23)

«Mírame en vivo», «mira mi pantalla en vivo» o «ve lo que estoy viendo»
(o el botón **VIVO** de la cara) abren una sesión que dura hasta que dices
«deja de mirar», «apaga la cámara» o haces clic en el indicador CAM / PANT
de la barra superior. Parar es inmediato y no pregunta nada. Cámara y
pantalla pueden ir a la vez y cada una se para por separado.

No necesita claves nuevas. Cómo ve:

- **Percepción local, en tu equipo.** La cámara se lee a 30 fps
  (`CASPER_VIVO_FPS`) y MediaPipe (pose, manos y rostro) corre a ~10 fps en
  la CPU: sabe si estás, si te mueves, si levantas la mano. La pantalla se
  lee a 1 fps para notar cambios. Los modelos de MediaPipe (~17 MB) se
  descargan solos la primera vez, en `modelos/` (fuera de git).
- **Comprensión con Gemini, solo cuando hace falta.** Va un fotograma a
  Gemini cuando preguntas («¿qué tengo en la mano?», «¿qué dice ese
  error?») o cuando salta un aviso que pediste («avísame si entra
  alguien»). Con un aviso activo, mira solo si la percepción local vio un
  cambio (como mucho cada 4 s) y una vez de control cada 30 s
  (`CASPER_VIVO_MUESTREO`). Nunca se sube vídeo.
- **Lo que ves.** En el chat, la imagen con los landmarks dibujados encima
  (la vista se oculta con un clic, en el menú VIVO o en Configuración). Con
  la pantalla en vivo y Casper detrás de otra app, un avatar pequeño queda
  flotando con PANT y el tiempo de sesión. El panel CONTEXTO muestra qué
  está viendo, desde cuándo, los fps medidos y lo último que analizó.

Privacidad: los fotogramas van solo a Gemini, nunca a NVIDIA, y un turno con
sesión abierta es personal entero. Nada se guarda salvo que digas «guarda
esto» (va a `capturas/` y Casper dice la ruta). Casper anota en `casper.db`
cuándo empezó y terminó cada sesión, sin contenido: «sesiones en vivo» las
lista. Si Gemini corta por cuota, Casper lo dice y sigue percibiendo en
local; no finge ver lo que no ve.

## 8. Memoria (Fase 7 y Fase 16)

Todo vive en `casper.db`, en tu equipo y fuera de git:

- **Hechos**: solo lo que pides con «recuerda que…».
- **Preferencias aprendidas**: salen del resumen diario y de frases de tono
  que le dices («créete un poco sabelotodo»). Cuando aprende una, lo dice.
  Los hechos mandan sobre ellas.
- **Episodios**: un resumen por día de lo que hablaron, que hace el cerebro
  en el primer arranque del día siguiente («resume la memoria» lo fuerza).
- **Historial**: los últimos turnos, para seguir la conversación.

«¿Qué has aprendido de mí?» lista hechos, preferencias y episodios
recientes, numerados; «olvida <n>» borra cualquiera (olvidar un día borra
también lo que se habló ese día).

Qué sale de tu equipo: los hechos, las preferencias y los episodios
relevantes viajan a Gemini como contexto de cada mensaje, y el resumen de
cada día se hace con Gemini (u Ollama si lo fuerzas). Nada de eso va nunca a
NVIDIA (sección 5).

## 9. Voz

Casper habla con la voz neuronal `es-ES-AlvaroNeural` de Microsoft (gratis,
vía `edge-tts`), un poco más lenta y grave. Se cambia en la cara
(Configuración → Voz: Álvaro, Jorge, Gonzalo, Tomás o «solo voz de
Windows») o en `preferencias.json`.

- **Lo que dice Casper viaja a Microsoft** para sintetizarse cuando usas una
  voz neuronal (se enciende NUBE en la barra). La voz de Windows no sale
  del equipo; sin red, Casper la usa sola.
- **Lo que dices al micrófono viaja a Google** para transcribirse (servicio
  gratuito de reconocimiento de voz, sin clave). El indicador MIC se
  enciende mientras escucha y un clic lo para.
- Un clic en NUBE pasa a «solo local»: cerebro en Ollama y voz de Windows,
  hasta que lo vuelvas a pulsar.
