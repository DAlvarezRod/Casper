# Marco de conectores (Fase 13): las "manos" de Casper en otros servicios.
#
# Cada servicio (Gmail, Calendar, Drive, Spotify, GitHub...) es una clase
# que hereda de Conector y declara sus herramientas. Este archivo trae lo
# común para que la sexta app sea fácil:
# - credenciales: un JSON local (credenciales/cuentas.json), fuera de git.
#   Nunca en el código, nunca en un commit.
# - OAuth 2.0 con PKCE (Google, Spotify): consentimiento una vez en el
#   navegador, el token se guarda y se refresca solo.
# - token personal (GitHub): se pega una vez y se guarda.
# - http(): cada petición lleva el token, ya refrescado si hacía falta.
# - herramienta(): el mismo formato que las 24 herramientas de cerebro.py,
#   más dos campos: escritura (¿cambia algo fuera de la máquina?) y
#   propuesta (qué se le pregunta a David antes de hacerlo).
#
# Regla de Umka: primero solo lectura. Toda herramienta de escritura pasa
# por la confirmación sí/no del despachador (ver conectores/__init__.py).
import base64
import getpass
import hashlib
import json
import os
import secrets
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlparse

from web import WebError, pedir

RUTA_CREDENCIALES = os.path.join("credenciales", "cuentas.json")

# Proveedores OAuth. Los identificadores del cliente NO van aquí: se leen
# del .env (ver .env.example y docs/conectar-cuentas.md).
OAUTH = {
    "google": {
        "autorizar": "https://accounts.google.com/o/oauth2/v2/auth",
        "token": "https://oauth2.googleapis.com/token",
        "id_env": "GOOGLE_CLIENT_ID",
        "secreto_env": "GOOGLE_CLIENT_SECRET",
        # offline + consent: sin esto Google no devuelve refresh_token.
        "extra": {"access_type": "offline", "prompt": "consent"},
    },
    "spotify": {
        "autorizar": "https://accounts.spotify.com/authorize",
        "token": "https://accounts.spotify.com/api/token",
        "id_env": "SPOTIFY_CLIENT_ID",
        "secreto_env": None,  # con PKCE, Spotify no necesita secreto
        "extra": {},
        # El dashboard de Spotify no acepta la URI sin puerto: se registra
        # exactamente http://127.0.0.1:8888 (docs/conectar-cuentas.md).
        "puerto": 8888,
    },
}


class ErrorConector(Exception):
    # Un fallo explicable al usuario: falta configurar algo, cuenta sin conectar...
    pass


class CuentaNoConectada(ErrorConector):
    def __init__(self, conector, motivo="no está conectado"):
        super().__init__(
            f"{conector.titulo} {motivo}. Conéctalo una vez con: "
            f".venv\\Scripts\\python.exe src\\main.py --conectar {conector.nombre} "
            "(pasos en docs/conectar-cuentas.md).")


# --- Credenciales: un archivo local, fuera de git ---

def _leer_todo():
    try:
        with open(RUTA_CREDENCIALES, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def leer_credenciales(servicio):
    return _leer_todo().get(servicio)


def guardar_credenciales(servicio, datos):
    todo = _leer_todo()
    todo[servicio] = datos
    os.makedirs(os.path.dirname(RUTA_CREDENCIALES), exist_ok=True)
    # Escribir en un temporal y reemplazar: un corte a mitad no deja el
    # archivo de credenciales a medias.
    temporal = RUTA_CREDENCIALES + ".tmp"
    with open(temporal, "w", encoding="utf-8") as f:
        json.dump(todo, f, indent=2)
    os.replace(temporal, RUTA_CREDENCIALES)


def _env(nombre):
    valor = os.environ.get(nombre)
    if not valor:
        raise ErrorConector(f"Falta {nombre} en el .env (pasos en docs/conectar-cuentas.md).")
    return valor


# --- Herramientas ---

def texto(descripcion):
    return {"type": "string", "description": descripcion}


def entero(descripcion):
    return {"type": "integer", "description": descripcion}


def herramienta(nombre, descripcion, funcion, propiedades=None, requeridos=None,
                escritura=False, propuesta=None):
    # escritura=True: envía, crea, cambia o borra algo fuera de la máquina.
    # propuesta(**argumentos) -> texto que completa "¿Seguro que quieres ...?".
    return {
        "nombre": nombre,
        "descripcion": descripcion,
        "parametros": {"type": "object", "properties": propiedades or {},
                       "required": requeridos or []},
        "funcion": funcion,
        "escritura": escritura,
        "propuesta": propuesta,
    }


# --- El conector ---

class Conector:
    nombre = ""       # clave en cuentas.json y en --conectar (minúsculas, sin espacios)
    titulo = ""       # cómo se llama para David
    oauth = None      # "google", "spotify"... o None si usa token personal
    permisos = []     # scopes de OAuth: lo mínimo que haga falta
    base_url = ""     # las rutas de http() son relativas a esto

    def herramientas(self):
        return []

    def conectado(self):
        return leer_credenciales(self.nombre) is not None

    # -- conectar: una sola vez por servicio --
    def conectar(self, abrir=webbrowser.open, pedir_texto=getpass.getpass):
        if self.oauth:
            return self._consentir(abrir)
        token = pedir_texto(f"Pega tu token personal de {self.titulo} (no se mostrará): ").strip()
        if not token:
            raise ErrorConector("No pegaste ningún token.")
        guardar_credenciales(self.nombre, {"token": token})
        return f"{self.titulo} conectado."

    def _consentir(self, abrir):
        # OAuth 2.0 con PKCE y redirección a 127.0.0.1: el navegador vuelve a
        # este pequeño servidor con el código. Puerto fijo si el proveedor lo
        # exige (Spotify: 8888); si no, uno libre (Google lo permite).
        cfg = OAUTH[self.oauth]
        cliente_id = _env(cfg["id_env"])
        verificador = secrets.token_urlsafe(64)
        reto = base64.urlsafe_b64encode(
            hashlib.sha256(verificador.encode()).digest()).decode().rstrip("=")
        estado = secrets.token_urlsafe(16)
        puerto = cfg.get("puerto", 0)
        try:
            servidor = HTTPServer(("127.0.0.1", puerto), _Receptor)
        except OSError:
            raise ErrorConector(f"El puerto {puerto} está ocupado por otro programa; "
                                f"ciérralo e inténtalo de nuevo.")
        servidor.timeout, servidor.recibido = 300, {}
        redireccion = f"http://127.0.0.1:{servidor.server_address[1]}"
        url = cfg["autorizar"] + "?" + urlencode({
            "client_id": cliente_id, "response_type": "code", "redirect_uri": redireccion,
            "scope": " ".join(self.permisos), "state": estado,
            "code_challenge": reto, "code_challenge_method": "S256", **cfg["extra"]})
        print(f"Abriendo el navegador para conectar {self.titulo}. Si no se abre, visita:\n{url}")
        abrir(url)
        try:
            for _ in range(5):  # el navegador puede pedir también /favicon.ico
                servidor.handle_request()
                if servidor.recibido:
                    break
        finally:
            servidor.server_close()
        recibido = servidor.recibido
        if recibido.get("state") != estado:
            raise ErrorConector("La respuesta del navegador no coincide (state). Inténtalo de nuevo.")
        if "code" not in recibido:
            raise ErrorConector(f"No se dio permiso: {recibido.get('error', 'sin respuesta')}.")
        datos = {"grant_type": "authorization_code", "code": recibido["code"],
                 "redirect_uri": redireccion, "client_id": cliente_id,
                 "code_verifier": verificador}
        if cfg["secreto_env"]:
            datos["client_secret"] = _env(cfg["secreto_env"])
        respuesta = pedir("POST", cfg["token"], data=datos)
        guardar_credenciales(self.nombre, {
            "access_token": respuesta["access_token"],
            "refresh_token": respuesta.get("refresh_token"),
            "expira": time.time() + respuesta.get("expires_in", 3600),
            # Fase 28: Google (app en modo pruebas) caduca el permiso a los 7 días.
            "conectado": time.time(),
        })
        return f"{self.titulo} conectado."

    # -- token: cargado y refrescado solo --
    def token(self):
        datos = leer_credenciales(self.nombre)
        if not datos:
            raise CuentaNoConectada(self)
        if self.oauth and datos.get("expira", 0) < time.time() + 60:
            datos = self._refrescar(datos)
        return datos.get("access_token") or datos["token"]

    def _refrescar(self, datos):
        if not datos.get("refresh_token"):
            raise CuentaNoConectada(self, "necesita volver a conectarse")
        cfg = OAUTH[self.oauth]
        cuerpo = {"grant_type": "refresh_token", "refresh_token": datos["refresh_token"],
                  "client_id": _env(cfg["id_env"])}
        if cfg["secreto_env"]:
            cuerpo["client_secret"] = _env(cfg["secreto_env"])
        try:
            respuesta = pedir("POST", cfg["token"], data=cuerpo)
        except WebError as e:
            if "HTTP 400" in str(e) or "HTTP 401" in str(e):  # invalid_grant: permiso revocado
                raise CuentaNoConectada(self, "perdió el permiso y necesita volver a conectarse")
            raise
        datos = dict(datos, access_token=respuesta["access_token"],
                     expira=time.time() + respuesta.get("expires_in", 3600))
        if respuesta.get("refresh_token"):  # algunos proveedores lo rotan
            datos["refresh_token"] = respuesta["refresh_token"]
        guardar_credenciales(self.nombre, datos)
        return datos

    def http(self, metodo, ruta, headers=None, **kwargs):
        url = ruta if ruta.startswith("http") else self.base_url + ruta
        cabeceras = {"Authorization": f"Bearer {self.token()}", **(headers or {})}
        return pedir(metodo, url, headers=cabeceras, **kwargs)


class _Receptor(BaseHTTPRequestHandler):
    # Recibe la vuelta del navegador (?code=...&state=...) una sola vez.
    def do_GET(self):
        consulta = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if "code" in consulta or "error" in consulta:
            self.server.recibido = consulta
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write("<p>Casper: listo, ya puedes cerrar esta pestaña.</p>".encode())

    def log_message(self, *args):
        pass  # sin ruido en la consola


# --- Revisión de interfaz: todo conector nuevo debe pasarla ---

def revisar_interfaz(conector):
    # Devuelve la lista de problemas (vacía = el conector cumple el contrato).
    problemas = []
    if not conector.nombre or not conector.nombre.replace("_", "").isalnum() \
            or conector.nombre != conector.nombre.lower():
        problemas.append("nombre debe ser minúsculas, sin espacios")
    if not conector.titulo:
        problemas.append("falta titulo")
    if conector.oauth and conector.oauth not in OAUTH:
        problemas.append(f"oauth «{conector.oauth}» no está en OAUTH")
    if conector.oauth and not conector.permisos:
        problemas.append("un conector OAuth necesita permisos (scopes)")
    herramientas = conector.herramientas()
    if not herramientas:
        problemas.append("no declara herramientas")
    nombres = [h["nombre"] for h in herramientas]
    if len(nombres) != len(set(nombres)):
        problemas.append("nombres de herramienta repetidos")
    for h in herramientas:
        n = h["nombre"]
        if not n.replace("_", "").isalnum() or n != n.lower():
            problemas.append(f"{n}: el nombre debe ser snake_case")
        if not h["descripcion"]:
            problemas.append(f"{n}: falta descripción")
        if not callable(h["funcion"]):
            problemas.append(f"{n}: funcion no es invocable")
        props = h["parametros"]["properties"]
        if not set(h["parametros"]["required"]) <= set(props):
            problemas.append(f"{n}: un requerido no está en las propiedades")
        if any(p.get("type") not in ("string", "integer", "number", "boolean") for p in props.values()):
            problemas.append(f"{n}: tipo de parámetro no soportado")
        if h["escritura"] and not callable(h["propuesta"]):
            problemas.append(f"{n}: una herramienta de escritura necesita propuesta")
    return problemas
