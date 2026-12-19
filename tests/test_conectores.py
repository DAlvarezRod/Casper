# Pruebas de los conectores (Fase 13). HTTP simulado y tokens falsos:
# nunca se llama a las APIs reales ni se leen credenciales reales (el
# conftest bloquea conectores.base.pedir y manda las credenciales a tmp).
import base64
import copy
import hashlib
import threading
import time
import urllib.request
from email import message_from_bytes
from urllib.parse import parse_qs, urlparse

import pytest

import agente
import cerebro
import conectores
import juicio
import main
from conectores import base
from conectores.calendario import rango
from conectores.gmail import texto_del_correo
from conectores.plantilla import Ejemplo
from web import WebError

TOKEN = "token-falso-de-prueba"


def _conectar(*nombres):
    for n in nombres:
        if n == "github":
            base.guardar_credenciales(n, {"token": TOKEN})
        else:
            base.guardar_credenciales(n, {"access_token": TOKEN, "refresh_token": "ref-falso",
                                          "expira": time.time() + 3600})


def _http(monkeypatch, rutas):
    # rutas: [(METODO, fragmento de la url, respuesta)]; la primera que encaja
    # responde. Devuelve la lista de llamadas (metodo, url, kwargs).
    llamadas = []

    def _pedir(metodo, url, **kw):
        llamadas.append((metodo, url, copy.deepcopy(kw)))
        for m, fragmento, respuesta in rutas:
            if m == metodo and fragmento in url:
                if isinstance(respuesta, Exception):
                    raise respuesta
                return copy.deepcopy(respuesta)
        raise AssertionError(f"petición no esperada: {metodo} {url}")

    monkeypatch.setattr(base, "pedir", _pedir)
    return llamadas


def _b64(texto):
    return base64.urlsafe_b64encode(texto.encode()).decode().rstrip("=")


def _ejecutar(_herramienta, **kw):
    # _herramienta con guion bajo: no choca con argumentos llamados "nombre".
    return main.EJECUTORES_LLM[_herramienta](**kw)


# --- Lectura: cada conector con datos simulados ---

def test_gmail_bandeja_y_leer(monkeypatch):
    _conectar("gmail")
    llamadas = _http(monkeypatch, [
        ("GET", "messages/m1", {"id": "m1", "payload": {"headers": [
            {"name": "From", "value": "Sara <sara@ejemplo.com>"},
            {"name": "Subject", "value": "¿Vienes el viernes?"},
            {"name": "Date", "value": "Fri, 4 Dec 2026"}],
            "mimeType": "multipart/alternative", "parts": [
                {"mimeType": "text/plain", "body": {"data": _b64("Hola David, ¿vienes?")}},
                {"mimeType": "text/html", "body": {"data": _b64("<b>Hola</b>")}}]}}),
        ("GET", "messages", {"messages": [{"id": "m1"}]}),
    ])
    r = _ejecutar("correo_bandeja", cantidad=3)
    assert "[m1] Sara <sara@ejemplo.com> — ¿Vienes el viernes?" in r
    metodo, url, kw = llamadas[0]
    assert kw["params"] == {"labelIds": "INBOX", "maxResults": 3}
    assert kw["headers"]["Authorization"] == f"Bearer {TOKEN}"
    leido = _ejecutar("correo_leer", id="m1")
    assert "Hola David, ¿vienes?" in leido and "<b>" not in leido


def test_gmail_html_sin_texto_plano():
    parte = {"mimeType": "text/html", "body": {"data": _b64("<p>Nota &amp; <i>examen</i></p>")}}
    assert texto_del_correo(parte) == "Nota & examen"


def test_calendario_rangos():
    from datetime import datetime, timedelta, timezone
    ahora = datetime(2026, 12, 5, 15, 30, tzinfo=timezone(timedelta(hours=-5)))
    hoy = datetime(2026, 12, 5, 0, 0, tzinfo=timezone(timedelta(hours=-5)))
    assert rango("hoy", ahora) == (hoy, hoy + timedelta(days=1))
    assert rango("mañana", ahora) == (hoy + timedelta(days=1), hoy + timedelta(days=2))
    assert rango("semana", ahora) == (hoy, hoy + timedelta(days=7))


def test_calendario_eventos_de_manana(monkeypatch):
    _conectar("calendario")
    llamadas = _http(monkeypatch, [("GET", "calendars/primary/events", {"items": [
        {"summary": "Parcial de Física", "location": "Edificio 67",
         "start": {"dateTime": "2026-12-06T08:00:00-05:00"},
         "end": {"dateTime": "2026-12-06T10:00:00-05:00"}},
        {"summary": "Cumpleaños de Sara", "start": {"date": "2026-12-06"}, "end": {"date": "2026-12-07"}},
    ]})])
    r = _ejecutar("calendario_eventos", cuando="manana")
    assert "Parcial de Física — Edificio 67" in r
    assert "06/12 (todo el día) Cumpleaños de Sara" in r
    params = llamadas[0][2]["params"]
    assert params["singleEvents"] == "true" and params["timeMin"] < params["timeMax"]


def test_drive_buscar_y_leer(monkeypatch):
    _conectar("drive")
    llamadas = _http(monkeypatch, [
        ("GET", "files/doc1/export", "Temas: cinemática, Newton"),
        ("GET", "files/doc1", {"id": "doc1", "name": "Plan Física",
                               "mimeType": "application/vnd.google-apps.document"}),
        ("GET", "files/pdf1", {"id": "pdf1", "name": "libro.pdf", "mimeType": "application/pdf"}),
        ("GET", "files", {"files": [{"id": "doc1", "name": "Plan Física",
                                     "mimeType": "application/vnd.google-apps.document",
                                     "modifiedTime": "2026-12-01T10:00:00Z"}]}),
    ])
    assert "[doc1] Plan Física (document, 2026-12-01)" in _ejecutar("drive_buscar", consulta="Física")
    assert "name contains 'Física'" in llamadas[0][2]["params"]["q"]
    assert _ejecutar("drive_leer", id="doc1") == "Plan Física:\nTemas: cinemática, Newton"
    assert llamadas[-1][2]["params"] == {"mimeType": "text/plain"}
    assert "solo leo texto" in _ejecutar("drive_leer", id="pdf1")


def test_drive_es_solo_lectura():
    drive = conectores.buscar("drive")
    assert drive.permisos == ["https://www.googleapis.com/auth/drive.readonly"]
    assert not any(h["escritura"] for h in drive.herramientas())


def test_spotify_actual_y_listas(monkeypatch):
    _conectar("spotify")
    _http(monkeypatch, [
        ("GET", "currently-playing", {"is_playing": True, "item": {
            "name": "Clocks", "artists": [{"name": "Coldplay"}]}}),
        ("GET", "me/playlists", {"items": [{"name": "Estudio", "id": "p1", "uri": "spotify:playlist:p1"},
                                           None]}),
    ])
    assert _ejecutar("musica_actual") == "Sonando: «Clocks» de Coldplay."
    assert _ejecutar("musica_listas") == "- Estudio"


def test_spotify_pon_mi_lista_de_estudio_sin_confirmacion(monkeypatch):
    # Reproducir es reversible: corre al instante, sin "si".
    _conectar("spotify")
    llamadas = _http(monkeypatch, [
        ("GET", "me/playlists", {"items": [{"name": "Lista de Estudio 📚", "id": "p1",
                                            "uri": "spotify:playlist:p1"}]}),
        ("GET", "me/player/devices", {"devices": [{"id": "portatil", "is_active": False}]}),
        ("PUT", "me/player/play", None),
    ])
    assert _ejecutar("musica_reproducir", que="estudio") == "Reproduciendo tu lista «Lista de Estudio 📚»."
    metodo, url, kw = llamadas[-1]
    assert kw["json"] == {"context_uri": "spotify:playlist:p1"}
    assert kw["params"] == {"device_id": "portatil"}  # no había activo: usa el abierto
    assert main._confirmacion_pendiente["funcion"] is None


def test_spotify_sin_dispositivo_o_sin_premium(monkeypatch):
    _conectar("spotify")
    _http(monkeypatch, [("GET", "me/player/devices", {"devices": []})])
    assert "Abre Spotify" in _ejecutar("musica_pausar")
    _http(monkeypatch, [("GET", "me/player/devices", {"devices": [{"id": "d", "is_active": True}]}),
                        ("PUT", "me/player/pause", WebError("El servicio devolvió un error (HTTP 403)."))])
    assert "Premium" in _ejecutar("musica_pausar")


def test_github_issues_prs_y_archivos(monkeypatch):
    _conectar("github")
    llamadas = _http(monkeypatch, [
        ("GET", "api.github.com/user", {"login": "dalvarez"}),
        ("GET", "repos/dalvarez/Casper/issues", [
            {"number": 7, "title": "Responde la hora a todo", "state": "open", "user": {"login": "dalvarez"}},
            {"number": 8, "title": "Un PR", "state": "open", "user": {"login": "x"}, "pull_request": {}}]),
        ("GET", "repos/dalvarez/Casper/pulls", []),
        ("GET", "contents/README.md", {"path": "README.md",
                                       "content": base64.b64encode("# Casper\n".encode()).decode()}),
        ("GET", "contents/", [{"name": "src", "type": "dir"}, {"name": "README.md", "type": "file"}]),
    ])
    assert _ejecutar("github_issues", repo="Casper") == "- #7 Responde la hora a todo (open, @dalvarez)"
    assert llamadas[0][2]["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert "No hay pull requests" in _ejecutar("github_prs", repo="dalvarez/Casper")
    assert _ejecutar("github_archivo", repo="dalvarez/Casper", ruta="README.md") == "dalvarez/Casper/README.md:\n# Casper\n"
    assert "- src/" in _ejecutar("github_archivo", repo="dalvarez/Casper")
    assert {m for m, _, _ in llamadas} == {"GET"}  # solo lectura


# --- Escritura: el bucle propone, David confirma ---

def _correo(monkeypatch):
    _conectar("gmail")
    return _http(monkeypatch, [("POST", "messages/send", {"id": "enviado"})])


def test_escritura_sin_confirmacion_no_se_ejecuta(monkeypatch):
    llamadas = _correo(monkeypatch)
    r = _ejecutar("correo_redactar", para="sara@ejemplo.com", asunto="Re: viernes", cuerpo="Sí, cuenta conmigo.")
    assert r.startswith("¿Seguro que quieres enviar este correo a sara@ejemplo.com")
    assert "Sí, cuenta conmigo." in r  # David ve el borrador antes de decidir
    assert llamadas == []  # nada salió de la máquina


def test_escritura_con_si_se_ejecuta(monkeypatch):
    llamadas = _correo(monkeypatch)
    _ejecutar("correo_redactar", para="sara@ejemplo.com", asunto="Re: viernes", cuerpo="Sí, cuenta conmigo.")
    assert main.process_message("si") == "Correo enviado a sara@ejemplo.com."
    (metodo, url, kw), = llamadas
    enviado = message_from_bytes(base64.urlsafe_b64decode(kw["json"]["raw"]))
    assert enviado["To"] == "sara@ejemplo.com" and enviado["Subject"] == "Re: viernes"
    assert "Sí, cuenta conmigo." in enviado.get_payload(decode=True).decode()
    assert main.process_message("si") == "No hay nada que confirmar."  # no se envía dos veces


def test_escritura_con_no_no_se_ejecuta(monkeypatch):
    llamadas = _correo(monkeypatch)
    _ejecutar("correo_redactar", para="sara@ejemplo.com", asunto="x", cuerpo="y")
    assert main.process_message("no") == "Cancelado."
    assert main.process_message("si") == "No hay nada que confirmar."
    assert llamadas == []


def test_crear_evento_con_si(monkeypatch):
    _conectar("calendario")
    llamadas = _http(monkeypatch, [("POST", "events", {"htmlLink": "https://cal/evento"})])
    r = _ejecutar("calendario_crear", titulo="Repaso de Física", inicio="2026-12-07T15:00")
    assert "crear el evento «Repaso de Física» el lun 07/12 15:00" in r and llamadas == []
    assert main.process_message("si").startswith("Evento creado: Repaso de Física")
    cuerpo = llamadas[0][2]["json"]
    assert cuerpo["start"]["dateTime"].startswith("2026-12-07T15:00")
    assert cuerpo["end"]["dateTime"].startswith("2026-12-07T16:00")  # 1 hora por defecto


def test_cambiar_listas_de_spotify_pide_confirmacion(monkeypatch):
    _conectar("spotify")
    llamadas = _http(monkeypatch, [("POST", "me/playlists", {"id": "nueva"})])
    assert "¿Seguro que quieres crear en Spotify la lista privada «Física»" in \
        _ejecutar("musica_crear_lista", nombre="Física")
    assert llamadas == []
    main.process_message("si")
    assert llamadas[0][2]["json"] == {"name": "Física", "public": False}


def test_el_bucle_nunca_envia_por_su_cuenta(monkeypatch):
    # Aunque el modelo pida enviar el correo, el bucle solo deja la propuesta.
    llamadas = _correo(monkeypatch)
    monkeypatch.setenv("CASPER_LLM", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    guion = iter([
        {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": {
            "name": "correo_redactar",
            "args": {"para": "sara@ejemplo.com", "asunto": "Re: viernes", "cuerpo": "Sí."}}}]}}]},
        {"candidates": [{"content": {"role": "model", "parts": [{"text": "Te dejé el borrador; "
                                                                 "¿lo envío? Responde si o no."}]}}]},
    ])
    vistos = []
    monkeypatch.setattr(cerebro, "post_json", lambda url, cuerpo, timeout=None:
                        vistos.append(copy.deepcopy(cuerpo)) or next(guion))
    r = agente.pensar("mandale un correo a sara diciendo que si", main.EJECUTORES_LLM, {"nombre": "David"})
    assert "Responde si o no" in r
    assert llamadas == []  # nada enviado
    resultado = vistos[-1]["contents"][-1]["parts"][0]["functionResponse"]["response"]["resultado"]
    assert resultado.startswith("¿Seguro que quieres enviar este correo")
    assert main.cmd_si() == "Correo enviado a sara@ejemplo.com."  # solo el "si" de David envía
    assert len(llamadas) == 1


def test_escritura_sin_cuenta_conectada_no_deja_nada_pendiente():
    r = _ejecutar("correo_redactar", para="a@b.c", asunto="x", cuerpo="y")
    assert r.startswith("ERROR: Gmail no está conectado")
    assert main._confirmacion_pendiente["funcion"] is None


# --- Tokens ---

def test_token_guardado_se_usa_sin_refrescar(monkeypatch):
    _conectar("drive")
    llamadas = _http(monkeypatch, [])
    assert conectores.buscar("drive").token() == TOKEN
    assert llamadas == []


def test_token_vencido_se_refresca_y_se_guarda(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cliente-falso")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secreto-falso")
    base.guardar_credenciales("gmail", {"access_token": "viejo", "refresh_token": "ref-falso",
                                        "expira": time.time() - 10})
    llamadas = _http(monkeypatch, [("POST", "oauth2.googleapis.com/token",
                                    {"access_token": "nuevo", "expires_in": 3599})])
    assert conectores.buscar("gmail").token() == "nuevo"
    datos = llamadas[0][2]["data"]
    assert datos == {"grant_type": "refresh_token", "refresh_token": "ref-falso",
                     "client_id": "cliente-falso", "client_secret": "secreto-falso"}
    guardado = base.leer_credenciales("gmail")
    assert guardado["access_token"] == "nuevo" and guardado["refresh_token"] == "ref-falso"
    assert guardado["expira"] > time.time() + 3000
    assert conectores.buscar("gmail").token() == "nuevo" and len(llamadas) == 1  # ya no refresca


def test_spotify_refresca_sin_secreto(monkeypatch):
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "spotify-falso")
    base.guardar_credenciales("spotify", {"access_token": "v", "refresh_token": "r", "expira": 0})
    llamadas = _http(monkeypatch, [("POST", "accounts.spotify.com/api/token",
                                    {"access_token": "n", "refresh_token": "r2", "expires_in": 3600})])
    assert conectores.buscar("spotify").token() == "n"
    assert "client_secret" not in llamadas[0][2]["data"]
    assert base.leer_credenciales("spotify")["refresh_token"] == "r2"  # Spotify lo rota


def test_permiso_revocado_pide_volver_a_conectar(monkeypatch):
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "c")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "s")
    base.guardar_credenciales("calendario", {"access_token": "v", "refresh_token": "r", "expira": 0})
    _http(monkeypatch, [("POST", "token", WebError("El servicio devolvió un error (HTTP 400). invalid_grant"))])
    with pytest.raises(base.CuentaNoConectada, match="volver a conectarse"):
        conectores.buscar("calendario").token()


def test_token_ausente_da_un_error_claro():
    with pytest.raises(base.CuentaNoConectada) as e:
        conectores.buscar("gmail").token()
    assert "Gmail no está conectado" in str(e.value)
    assert "--conectar gmail" in str(e.value) and "docs/conectar-cuentas.md" in str(e.value)
    # Y el bucle lo recibe como texto, no como excepción.
    assert _ejecutar("correo_bandeja").startswith("ERROR: Gmail no está conectado")


def test_falta_el_cliente_en_el_env():
    base.guardar_credenciales("drive", {"access_token": "v", "refresh_token": "r", "expira": 0})
    with pytest.raises(base.ErrorConector, match="Falta GOOGLE_CLIENT_ID"):
        conectores.buscar("drive").token()


def test_consentimiento_oauth_completo(monkeypatch):
    # El flujo de una sola vez: navegador -> 127.0.0.1 -> canje del código.
    # El "navegador" es un hilo que visita la redirección (socket local real).
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cliente-falso")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "secreto-falso")
    pedido = {}

    def navegador(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        pedido.update(q)
        destino = f"{q['redirect_uri']}/?code=codigo-falso&state={q['state']}"
        threading.Thread(target=lambda: urllib.request.urlopen(destino, timeout=5).read()).start()

    llamadas = _http(monkeypatch, [("POST", "oauth2.googleapis.com/token", {
        "access_token": "acceso", "refresh_token": "refresco", "expires_in": 3600})])
    assert conectores.buscar("calendario").conectar(abrir=navegador) == "Google Calendar conectado."
    assert pedido["redirect_uri"].startswith("http://127.0.0.1:")
    assert pedido["scope"] == "https://www.googleapis.com/auth/calendar.events"
    assert pedido["access_type"] == "offline"
    canje = llamadas[0][2]["data"]
    assert canje["code"] == "codigo-falso"
    reto = base64.urlsafe_b64encode(hashlib.sha256(canje["code_verifier"].encode()).digest())
    assert reto.decode().rstrip("=") == pedido["code_challenge"]  # PKCE correcto
    assert base.leer_credenciales("calendario")["refresh_token"] == "refresco"


def test_github_se_conecta_con_token_personal():
    assert conectores.buscar("github").conectar(pedir_texto=lambda _: "  ghp_falso  ") == "GitHub conectado."
    assert base.leer_credenciales("github") == {"token": "ghp_falso"}


# --- El marco ---

def test_todos_los_conectores_y_la_plantilla_cumplen_la_interfaz():
    for c in conectores.CONECTORES + [Ejemplo()]:
        assert base.revisar_interfaz(c) == [], c.nombre


def test_la_revision_de_interfaz_detecta_errores():
    class Roto(base.Conector):
        nombre, titulo = "Roto App", ""

        def herramientas(self):
            return [base.herramienta("Borrar Todo", "", None, {"x": base.texto("x")}, ["y"],
                                     escritura=True)]

    problemas = " | ".join(base.revisar_interfaz(Roto()))
    for esperado in ("nombre debe ser", "falta titulo", "snake_case", "falta descripción",
                     "no es invocable", "requerido", "necesita propuesta"):
        assert esperado in problemas


def test_una_app_nueva_con_la_plantilla_entra_al_registro(monkeypatch):
    # La sexta app: se añade a CONECTORES y sus herramientas salen solas,
    # con la escritura ya protegida por la confirmación.
    monkeypatch.setattr(conectores, "CONECTORES", conectores.CONECTORES + [Ejemplo()])
    assert "ejemplo_listar" in {d["nombre"] for d in conectores.definiciones()}
    base.guardar_credenciales("ejemplo", {"token": TOKEN})
    llamadas = _http(monkeypatch, [("GET", "api.ejemplo.com/v1/elementos", [{"titulo": "uno"}]),
                                   ("POST", "api.ejemplo.com/v1/elementos", {})])
    ejecutores = juicio.proteger(conectores.ejecutores(), conectores.propuestas())
    # Fase 20, regla de oro: sin clase en juicio.CLASES, hasta leer pide sí/no...
    assert ejecutores["ejemplo_listar"]().startswith("¿Seguro que quieres usar «ejemplo_listar»")
    assert llamadas == []
    main.cmd_no()
    # ...y una vez clasificada como lectura, corre sola.
    monkeypatch.setattr(juicio, "CLASES", {**juicio.CLASES, "ejemplo_listar": juicio.AUTOMATICA})
    assert ejecutores["ejemplo_listar"]() == "- uno"
    assert ejecutores["ejemplo_crear"](titulo="dos").startswith("¿Seguro que quieres crear «dos»")
    assert [m for m, _, _ in llamadas] == ["GET"]
    assert main.cmd_si() == "Creé «dos»."


def test_registro_en_el_cerebro_y_herramientas_de_escritura():
    nuevas = {d["nombre"] for d in conectores.definiciones()}
    assert nuevas <= {d["nombre"] for d in cerebro.DEFINICIONES_HERRAMIENTAS}
    assert nuevas <= set(main.EJECUTORES_LLM) and nuevas <= agente.HERRAMIENTAS_PERMITIDAS
    assert conectores.herramientas_de_escritura() == {
        "correo_redactar", "calendario_crear", "musica_crear_lista", "musica_agregar"}
    assert not {"apagar", "salir", "decir"} & nuevas


def test_credenciales_fuera_de_git():
    with open(".gitignore", encoding="utf-8") as f:
        assert "credenciales/" in f.read().split()
    # Ningún identificador de cliente quemado en el código: todo viene del .env.
    assert all(c["id_env"].isupper() for c in base.OAUTH.values())


def test_spotify_usa_la_redireccion_fija_8888(monkeypatch):
    # El dashboard de Spotify exige registrar la URI con puerto: 127.0.0.1:8888.
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "spotify-falso")
    pedido = {}

    def navegador(url):
        q = {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}
        pedido.update(q)
        destino = f"{q['redirect_uri']}/?code=c&state={q['state']}"
        threading.Thread(target=lambda: urllib.request.urlopen(destino, timeout=5).read()).start()

    llamadas = _http(monkeypatch, [("POST", "accounts.spotify.com/api/token",
                                    {"access_token": "a", "refresh_token": "r", "expires_in": 3600})])
    assert conectores.buscar("spotify").conectar(abrir=navegador) == "Spotify conectado."
    assert pedido["redirect_uri"] == "http://127.0.0.1:8888"
    assert llamadas[0][2]["data"]["redirect_uri"] == "http://127.0.0.1:8888"  # el canje debe coincidir
    assert "client_secret" not in llamadas[0][2]["data"]


def test_puerto_ocupado_da_un_error_claro(monkeypatch):
    import socket
    monkeypatch.setenv("SPOTIFY_CLIENT_ID", "spotify-falso")
    ocupante = socket.socket()
    ocupante.bind(("127.0.0.1", 0))
    ocupante.listen()
    monkeypatch.setitem(base.OAUTH["spotify"], "puerto", ocupante.getsockname()[1])
    try:
        with pytest.raises(base.ErrorConector, match="está ocupado"):
            conectores.buscar("spotify").conectar(abrir=lambda url: None)
    finally:
        ocupante.close()


def test_spotify_sin_esa_lista_lo_dice_claro(monkeypatch):
    # Caso real en vivo: "pon mi lista de estudio" sin lista "estudio" ponía
    # una canción cualquiera y el modelo decía "puse tu música para estudiar".
    _conectar("spotify")
    _http(monkeypatch, [
        ("GET", "me/playlists", {"items": [{"name": "Tokyo Rain", "id": "p", "uri": "spotify:playlist:p"}]}),
        ("GET", "search", {"tracks": {"items": [{"name": "DÁKITI", "uri": "spotify:track:t",
                                                 "artists": [{"name": "Bad Bunny"}]}]}}),
        ("GET", "me/player/devices", {"devices": [{"id": "d", "is_active": True}]}),
        ("PUT", "me/player/play", None),
    ])
    r = _ejecutar("musica_reproducir", que="estudio")
    assert "no tienes una lista llamada «estudio»" in r
    assert "DÁKITI" in r


# --- Volumen de Spotify (8 dic): por la API y comprobado ---

def test_spotify_volumen_exacto_y_comprobado(monkeypatch):
    _conectar("spotify")
    llamadas = _http(monkeypatch, [
        ("GET", "me/player/devices", {"devices": [{"id": "pc", "name": "PORTATIL", "is_active": True,
                                                   "supports_volume": True}]}),
        ("PUT", "me/player/volume", None),
        ("GET", "me/player", {"device": {"volume_percent": 100}}),
    ])
    assert _ejecutar("musica_volumen", porcentaje=100) == "Volumen de Spotify en «PORTATIL»: 100% (comprobado)."
    put = [kw for m, u, kw in llamadas if m == "PUT"][0]
    assert put["params"] == {"volume_percent": 100, "device_id": "pc"}


def test_spotify_volumen_que_no_cambia_no_se_afirma(monkeypatch):
    _conectar("spotify")
    monkeypatch.setattr("conectores.spotify.time.sleep", lambda s: None)
    _http(monkeypatch, [
        ("GET", "me/player/devices", {"devices": [{"id": "pc", "name": "PORTATIL", "is_active": True}]}),
        ("PUT", "me/player/volume", None),
        ("GET", "me/player", {"device": {"volume_percent": 30}}),
    ])
    r = _ejecutar("musica_volumen", porcentaje=40)
    assert r.startswith("ERROR") and "quedó en 30%" in r


def test_spotify_volumen_rechazado_dice_la_causa(monkeypatch):
    _conectar("spotify")
    _http(monkeypatch, [
        ("GET", "me/player/devices", {"devices": [{"id": "m", "name": "Móvil", "is_active": True}]}),
        ("PUT", "me/player/volume", WebError("El servicio devolvió un error (HTTP 403). "
                                             "Detalle: VOLUME_CONTROL_DISALLOW")),
    ])
    r = _ejecutar("musica_volumen", porcentaje=40)
    assert r.startswith("ERROR: Spotify rechazó") and "VOLUME_CONTROL_DISALLOW" in r
    _http(monkeypatch, [("GET", "me/player/devices", {"devices": [
        {"id": "m", "name": "Altavoz", "is_active": True, "supports_volume": False}]})])
    assert "no permite cambiar el volumen de «Altavoz»" in _ejecutar("musica_volumen", porcentaje=40)
