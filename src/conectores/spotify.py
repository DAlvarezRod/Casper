# Spotify: qué suena, tus listas, reproducir y pausar. Reproducir/pausar es
# reversible y de bajo riesgo: sin confirmación. Crear listas o cambiarlas
# es escritura: se propone y se hace solo tras el "si" de David.
# Ojo: controlar la reproducción exige Spotify Premium (lo dice la API).
import unicodedata

from web import WebError

from .base import Conector, herramienta, texto


def _plano(s):
    s = unicodedata.normalize("NFD", (s or "").lower())
    return "".join(c for c in s if unicodedata.category(c) != "Mn").strip()


def _artistas(pista):
    return ", ".join(a["name"] for a in pista.get("artists", []))


SIN_DISPOSITIVO = ("No veo ningún Spotify abierto. Abre Spotify en el portátil o en el "
                   "móvil y vuelve a pedírmelo.")
SIN_PREMIUM = "Spotify solo deja controlar la reproducción desde otras apps con Premium."


class Spotify(Conector):
    nombre = "spotify"
    titulo = "Spotify"
    oauth = "spotify"
    permisos = ["user-read-playback-state", "user-read-currently-playing",
                "user-modify-playback-state", "playlist-read-private",
                "playlist-modify-private", "playlist-modify-public"]
    base_url = "https://api.spotify.com/v1/"

    def herramientas(self):
        return [
            herramienta("musica_actual", "Qué está sonando ahora en Spotify.", self.actual),
            herramienta("musica_listas", "Las listas de reproducción de David en Spotify.", self.listas),
            herramienta("musica_reproducir", "Pone música en Spotify: una de sus listas (por "
                        "nombre) o una canción/artista. Vacío = reanudar.", self.reproducir,
                        {"que": texto("Opcional: nombre de una lista suya, o canción/artista.")}),
            herramienta("musica_pausar", "Pausa la música de Spotify.", self.pausar),
            herramienta("musica_crear_lista", "Crea una lista privada en Spotify. NO la crea al "
                        "instante: David confirma con sí o no.", self.crear_lista,
                        {"nombre": texto("Nombre de la lista.")}, ["nombre"], escritura=True,
                        propuesta=lambda nombre: f"crear en Spotify la lista privada «{nombre}»"),
            herramienta("musica_agregar", "Agrega una canción a una de sus listas. NO lo hace "
                        "al instante: David confirma con sí o no.", self.agregar,
                        {"lista": texto("Nombre de la lista."), "cancion": texto("Canción (y artista).")},
                        ["lista", "cancion"], escritura=True,
                        propuesta=lambda lista, cancion:
                            f"agregar «{cancion}» a tu lista de Spotify «{lista}»"),
        ]

    # -- lectura --
    def actual(self):
        r = self.http("GET", "me/player/currently-playing")
        pista = (r or {}).get("item")
        if not pista:
            return "No está sonando nada."
        estado = "Sonando" if r.get("is_playing") else "En pausa"
        return f"{estado}: «{pista['name']}» de {_artistas(pista)}."

    def _todas_las_listas(self):
        datos = self.http("GET", "me/playlists", params={"limit": 50}) or {}
        return [l for l in datos.get("items", []) if l]

    def _lista(self, nombre):
        buscado = _plano(nombre)
        listas = self._todas_las_listas()
        return (next((l for l in listas if _plano(l["name"]) == buscado), None)
                or next((l for l in listas if buscado in _plano(l["name"])), None))

    def listas(self):
        listas = self._todas_las_listas()
        return "\n".join(f"- {l['name']}" for l in listas) if listas else "No tienes listas."

    def _pista(self, consulta):
        r = self.http("GET", "search", params={"q": consulta, "type": "track", "limit": 1}) or {}
        items = (r.get("tracks") or {}).get("items") or []
        return items[0] if items else None

    # -- reproducción: reversible, sin confirmación --
    def _reproductor(self, metodo, ruta, **kwargs):
        # Si no hay dispositivo activo, usa el primero abierto.
        dispositivos = (self.http("GET", "me/player/devices") or {}).get("devices", [])
        if not dispositivos:
            return SIN_DISPOSITIVO
        if not any(d.get("is_active") for d in dispositivos):
            kwargs["params"] = {"device_id": dispositivos[0]["id"]}
        try:
            self.http(metodo, ruta, **kwargs)
        except WebError as e:
            if "HTTP 403" in str(e):
                return SIN_PREMIUM
            raise
        return None

    def reproducir(self, que=""):
        if not que:
            return self._reproductor("PUT", "me/player/play") or "Reanudé la música."
        lista = self._lista(que)
        if lista:
            cuerpo, descripcion = {"context_uri": lista["uri"]}, f"tu lista «{lista['name']}»"
        else:
            pista = self._pista(que)
            if not pista:
                return f"No tienes una lista llamada «{que}» ni encontré esa canción en Spotify."
            cuerpo = {"uris": [pista["uri"]]}
            # Dicho claro: sin esto, "pon mi lista de estudio" ponía la primera
            # canción que Spotify encontraba buscando "estudio" y el modelo
            # contestaba "puse tu música para estudiar".
            descripcion = (f"«{pista['name']}» de {_artistas(pista)} (no tienes una lista "
                           f"llamada «{que}»; es la canción que encontré buscándolo)")
        return self._reproductor("PUT", "me/player/play", json=cuerpo) or f"Reproduciendo {descripcion}."

    def pausar(self):
        return self._reproductor("PUT", "me/player/pause") or "Pausado."

    # -- escritura: solo tras el "si" de David --
    def crear_lista(self, nombre):
        self.http("POST", "me/playlists", json={"name": nombre, "public": False})
        return f"Creé la lista «{nombre}» en Spotify."

    def agregar(self, lista, cancion):
        destino = self._lista(lista)
        if not destino:
            return f"No tienes una lista llamada «{lista}»."
        pista = self._pista(cancion)
        if not pista:
            return f"No encontré «{cancion}» en Spotify."
        self.http("POST", f"playlists/{destino['id']}/items", json={"uris": [pista["uri"]]})
        return f"Agregué «{pista['name']}» de {_artistas(pista)} a «{destino['name']}»."
