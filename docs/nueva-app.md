# Añadir una app nueva a Casper

Un conector es un archivo en `src/conectores/`. Partes de la plantilla y
en cinco pasos el bucle agente ya puede usarlo.

## 1. Copia la plantilla

```
copy src\conectores\plantilla.py src\conectores\notion.py
```

Cambia `Ejemplo` por el nombre de la app (`class Notion(Conector)`).

## 2. Di cómo se llama y cómo se autentica

```python
nombre = "notion"          # minúsculas: es lo que se escribe en --conectar
titulo = "Notion"
base_url = "https://api.notion.com/v1/"
```

- **Token personal** (lo más simple, como GitHub): deja `oauth = None`.
  `--conectar notion` pedirá el token y lo guardará en `credenciales/`.
- **OAuth** (como Google o Spotify): pon `oauth = "google"` (u otro
  proveedor) y `permisos = [...]` con los scopes mínimos. Si el proveedor
  es nuevo, añádelo a `OAUTH` en `src/conectores/base.py` (URL de
  autorización, URL del token y el nombre de la variable del `.env` con
  el client id). El id del cliente va en el `.env` y en `.env.example`
  sin valor. Nunca lo escribas en el código.

Si la API necesita cabeceras extra, sobrescribe `http()` como hace
`github.py`.

## 3. Declara las herramientas

Cada herramienta es una función que devuelve **texto corto** (lo lee el
modelo) y una entrada en `herramientas()`:

```python
herramienta("notion_buscar", "Busca páginas de Notion por título.",
            self.buscar, {"texto": texto("Qué buscar.")}, ["texto"])
```

**Regla de Umka:** si la herramienta envía, crea, cambia o borra algo
fuera del portátil, márcala `escritura=True` y dale una `propuesta`:

```python
herramienta("notion_crear", "Crea una página. NO la crea al instante: "
            "David confirma con sí o no.", self.crear,
            {"titulo": texto("Título.")}, ["titulo"],
            escritura=True,
            propuesta=lambda titulo: f"crear en Notion la página «{titulo}»")
```

Casper preguntará "¿Seguro que quieres crear en Notion la página «…»?" y
solo llamará a `self.crear` si David responde `si`. No tienes que
programar la confirmación: la pone el motor de juicio (`src/juicio.py`).

**Clase de permiso (Fase 20):** toda herramienta nueva nace CONFIRMAR, incluso
las de solo lectura: pediría sí/no hasta que la clasifiques. Las de lectura
añádelas como `AUTOMATICA` en `CLASES` de `src/juicio.py`; las de escritura,
como `CONFIRMAR`. Nunca hagas AUTOMATICA algo que envía, crea o borra.

**Privacidad (cerebro autónomo):** si una herramienta **lee datos personales**
(correos, documentos, mensajes, notas de David), añade su nombre a
`PERSONALES` en `src/agente.py`. Así, cuando el turno la use, lo que queda
del turno no va a Nemotron (NVIDIA registra lo que recibe). Si el servicio
se nombra en los mensajes («mis páginas de Notion»), añade la palabra
también a `_PERSONAL`, para que el turno empiece directamente en Gemini.

## 4. Regístralo

En `src/conectores/__init__.py`:

```python
from .notion import Notion
CONECTORES = [Gmail(), Calendario(), Drive(), Spotify(), GitHub(), Notion()]
```

Con eso sus herramientas entran a `cerebro.DEFINICIONES_HERRAMIENTAS` y a
`main.EJECUTORES_LLM`, y el bucle agente las ve como las demás (también
Nemotron, que recibe las mismas herramientas que Gemini).

## 5. Pruébalo (sin tocar la API real)

En `tests/test_conectores.py`, copia una prueba de lectura (por ejemplo
`test_github_issues_prs_y_archivos`). `_conectar("notion")` guarda un token
falso y `_http(...)` responde con datos simulados. La prueba
`test_todos_los_conectores_y_la_plantilla_cumplen_la_interfaz` revisa sola
el contrato (nombres, descripciones, parámetros, propuesta en las de
escritura).

Una prueba va a fallar a propósito: `tests/test_agente.py` fija el número
total de herramientas del bucle (hoy 46) para que ninguna entre sin que
nadie lo note. Súbelo a mano con las que añadiste y di en el commit cuáles
son.

```
.venv\Scripts\python.exe -m pytest -q
```

Añade los pasos de configuración del servicio a `docs/conectar-cuentas.md`.
