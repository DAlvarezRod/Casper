# Conectar las cuentas de Casper (Fase 13)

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

## 5. Cerebro de respaldo: Nemotron de NVIDIA

Casper piensa con Gemini Flash-Lite. Nemotron 3 Ultra (NVIDIA, gratis en
su catálogo de APIs) entra solo en dos casos, y solo si pones la clave:

- **Escalada**: si un turno ya usó 2 herramientas y sigue abierto (un plan
  de verdad) y `GEMINI_MODEL_PRO` está vacío, los pasos que faltan van a
  Nemotron. Si `GEMINI_MODEL_PRO` está puesto, manda Pro. Si Nemotron
  falla, el turno sigue en Flash-Lite.
- **Respaldo**: si Gemini no responde (sin red, timeout, sin clave) o
  agotó la cuota del día (429 diario), responde Nemotron en vez del
  despachador o del "espera hasta medianoche". Solo si Nemotron también
  falla pasa lo de siempre.

Sin clave no cambia nada.

Pasos:

1. Entra a <https://build.nvidia.com/> e inicia sesión (no pide tarjeta).
2. Abre el modelo `nemotron-3-ultra-550b-a55b` y pulsa **Get API Key**.
   La clave empieza por `nvapi-`.
3. Pégala en el `.env`:

   ```
   NVIDIA_API_KEY=nvapi-...
   ```

4. Reinicia Casper. Con `CASPER_DEBUG=1` ves en la consola cuándo responde
   Nemotron.

Opcional: `NEMOTRON_MODEL` cambia el modelo (por defecto
`nvidia/nemotron-3-ultra-550b-a55b`) y `NEMOTRON_THINKING=1` enciende el
razonamiento (piensa antes de responder: mejor en problemas difíciles, pero
más lento y con llamadas a herramientas menos predecibles). Viene apagado.
Límite del plan gratis: unas 40 peticiones por minuto.

**Privacidad, en claro.** Los términos de prueba de NVIDIA registran las
entradas y salidas de la API y pueden usarlas para mejorar sus modelos.
Cuando Nemotron responde, lo que le pasa Casper incluye los resultados de
las herramientas de ese turno: si leyó tu correo o tu calendario, esos
datos personales pasan por NVIDIA. Por eso Nemotron es escalada y
respaldo, no el cerebro por defecto. Si no quieres eso, deja
`NVIDIA_API_KEY` vacío.

## 6. Ojos: pantalla y cámara (Fase 15)

Casper puede mirar tu pantalla (`ver_pantalla`) o tomar un fotograma de la
cámara (`ver_camara`) y responder sobre lo que ve: "qué hay en mi
pantalla", "lee este error", "qué se ve en la cámara". No hace falta
ninguna clave nueva: la imagen va a Gemini, con la misma `GEMINI_API_KEY`.

Requisitos: `CASPER_LLM=gemini` (con Ollama no puede ver: el modelo local
solo entiende texto, y Casper te lo dice en vez de inventar) y, para la
cámara, `pip install -r requirements.txt` (instala
`opencv-python-headless`).

**Privacidad, en claro.**

- Casper **solo** mira si se lo pides en ese mensaje, con palabras como
  "pantalla", "ventana", "este error", "cámara" o "webcam". Una pregunta
  general no captura nada, aunque el modelo intente usar la herramienta:
  el código se lo niega.
- Nunca captura por su cuenta: ni en segundo plano, ni en temporizadores,
  ni en recordatorios.
- La cámara toma **un** fotograma por petición y se apaga enseguida. Nunca
  vídeo, nunca grabación. No identifica a nadie por su nombre.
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
