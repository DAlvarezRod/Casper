# PLANTILLA para conectar una app nueva. Copia este archivo, cambia los
# nombres y sigue docs/nueva-app.md. No está registrado: es solo el molde.
#
# Un conector es una clase con:
#   1. nombre, titulo        -> cómo se llama (nombre = clave para --conectar)
#   2. cómo se autentica     -> oauth = "google"/"spotify" (o uno nuevo en
#                               base.OAUTH) + permisos; o oauth = None si es
#                               un token personal que David pega una vez
#   3. base_url              -> raíz de la API; self.http() pone el token
#   4. herramientas()        -> lo que el bucle agente puede usar
#
# Regla de Umka: primero solo lectura. Si una herramienta envía, crea,
# cambia o borra algo fuera de la máquina, márcala escritura=True y dale
# una propuesta: Casper preguntará "¿Seguro que quieres <propuesta>?" y
# solo la ejecutará si David responde "si".
from .base import Conector, herramienta, texto


class Ejemplo(Conector):
    nombre = "ejemplo"                 # minúsculas, sin espacios
    titulo = "App de ejemplo"
    oauth = None                       # token personal (como GitHub)
    base_url = "https://api.ejemplo.com/v1/"

    def herramientas(self):
        return [
            # Lectura: se ejecuta directamente cuando el modelo la pide.
            herramienta("ejemplo_listar", "Lista los elementos de David en la app de ejemplo.",
                        self.listar),
            # Escritura: solo propone; corre tras el "si" de David.
            herramienta("ejemplo_crear", "Crea un elemento. NO lo crea al instante: David "
                        "confirma con sí o no.", self.crear,
                        {"titulo": texto("Título del elemento.")}, ["titulo"],
                        escritura=True,
                        propuesta=lambda titulo: f"crear «{titulo}» en la app de ejemplo"),
        ]

    # Las funciones devuelven TEXTO corto y claro: es lo que lee el modelo.
    def listar(self):
        datos = self.http("GET", "elementos") or []
        return "\n".join(f"- {e['titulo']}" for e in datos) or "No hay elementos."

    def crear(self, titulo):
        self.http("POST", "elementos", json={"titulo": titulo})
        return f"Creé «{titulo}»."
