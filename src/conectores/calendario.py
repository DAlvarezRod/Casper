# Google Calendar: leer eventos (hoy, mañana, esta semana, buscar) y crear
# eventos. Crear es escritura: se propone y se crea solo tras el "si" de David.
import unicodedata
from datetime import datetime, timedelta

from .base import Conector, herramienta, texto

DIAS = ["lun", "mar", "mié", "jue", "vie", "sáb", "dom"]


def rango(cuando, ahora):
    # (inicio, fin) del periodo pedido, en la zona horaria local de 'ahora'.
    cuando = unicodedata.normalize("NFD", (cuando or "hoy").lower())
    cuando = "".join(c for c in cuando if unicodedata.category(c) != "Mn").strip()
    hoy = ahora.replace(hour=0, minute=0, second=0, microsecond=0)
    if cuando == "manana":
        return hoy + timedelta(days=1), hoy + timedelta(days=2)
    if cuando == "semana":
        return hoy, hoy + timedelta(days=7)
    return hoy, hoy + timedelta(days=1)


def _momento(valor):
    # "2026-12-06T15:00" (hora local) -> datetime con zona horaria.
    m = datetime.fromisoformat(valor)
    return m if m.tzinfo else m.astimezone()


def legible(m):
    return f"{DIAS[m.weekday()]} {m:%d/%m %H:%M}"


def formato_evento(e):
    inicio, fin = e.get("start") or {}, e.get("end") or {}
    if "dateTime" in inicio:
        a, b = _momento(inicio["dateTime"]).astimezone(), _momento(fin["dateTime"]).astimezone()
        cuando = f"{legible(a)}–{b:%H:%M}"
    else:
        d = datetime.fromisoformat(inicio.get("date", "1970-01-01"))
        cuando = f"{DIAS[d.weekday()]} {d:%d/%m} (todo el día)"
    lugar = f" — {e['location']}" if e.get("location") else ""
    return f"- {cuando} {e.get('summary', '(sin título)')}{lugar}"


class Calendario(Conector):
    nombre = "calendario"
    titulo = "Google Calendar"
    oauth = "google"
    permisos = ["https://www.googleapis.com/auth/calendar.events"]
    base_url = "https://www.googleapis.com/calendar/v3/calendars/primary/"

    def herramientas(self):
        return [
            herramienta("calendario_eventos", "Eventos del calendario de David: hoy, mañana o "
                        "esta semana.", self.eventos,
                        {"cuando": texto("Uno de: hoy, manana, semana. Por defecto hoy.")}),
            herramienta("calendario_buscar", "Busca próximos eventos por texto (título, lugar...).",
                        self.buscar, {"texto": texto("Qué buscar.")}, ["texto"]),
            herramienta("calendario_crear", "Crea un evento. NO lo crea al instante: David "
                        "confirma con sí o no. Las horas son locales.", self.crear,
                        {"titulo": texto("Título del evento."),
                         "inicio": texto("Inicio en formato AAAA-MM-DDTHH:MM, hora local."),
                         "fin": texto("Opcional: fin en el mismo formato. Por defecto, 1 hora."),
                         "descripcion": texto("Opcional: notas del evento.")},
                        ["titulo", "inicio"], escritura=True,
                        propuesta=lambda titulo, inicio, fin=None, descripcion="":
                            f"crear el evento «{titulo}» el {legible(_momento(inicio))}"),
        ]

    def _listar(self, params, vacio):
        datos = self.http("GET", "events", params={"singleEvents": "true",
                                                   "orderBy": "startTime", **params}) or {}
        eventos = datos.get("items", [])
        return "\n".join(formato_evento(e) for e in eventos) if eventos else vacio

    def eventos(self, cuando="hoy", ahora=None):
        inicio, fin = rango(cuando, ahora or datetime.now().astimezone())
        return self._listar({"timeMin": inicio.isoformat(), "timeMax": fin.isoformat(),
                             "maxResults": 25}, f"No tienes eventos ({cuando}).")

    def buscar(self, texto):
        return self._listar({"q": texto, "timeMin": datetime.now().astimezone().isoformat(),
                             "maxResults": 10}, f"No encontré eventos próximos con «{texto}».")

    def crear(self, titulo, inicio, fin=None, descripcion=""):
        # Solo corre después del "si" de David.
        a = _momento(inicio)
        b = _momento(fin) if fin else a + timedelta(hours=1)
        evento = self.http("POST", "events", json={
            "summary": titulo, "description": descripcion,
            "start": {"dateTime": a.isoformat()}, "end": {"dateTime": b.isoformat()}}) or {}
        return f"Evento creado: {titulo}, {legible(a)}. {evento.get('htmlLink', '')}".strip()
