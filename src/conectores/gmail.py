# Gmail: leer la bandeja, buscar, leer un correo completo y redactar.
# Redactar NO envía: la herramienta es de escritura, así que solo propone
# el correo y se envía cuando David confirma con "si" (Regla de Umka).
import base64
import html
import re
from email.message import EmailMessage

from .base import Conector, entero, herramienta, texto


def _cabeceras(mensaje):
    # Gmail repite los nombres con mayúsculas distintas (Message-ID / Message-Id).
    return {h["name"].lower(): h["value"]
            for h in (mensaje.get("payload") or {}).get("headers", [])}


def _decodificar(datos):
    return base64.urlsafe_b64decode(datos + "=" * (-len(datos) % 4)).decode("utf-8", "replace")


def texto_del_correo(parte):
    # Busca el cuerpo legible: primero text/plain; si solo hay HTML, sin etiquetas.
    planos, htmls = [], []

    def recorrer(p):
        datos = (p.get("body") or {}).get("data")
        if datos and p.get("mimeType") == "text/plain":
            planos.append(_decodificar(datos))
        elif datos and p.get("mimeType") == "text/html":
            htmls.append(_decodificar(datos))
        for hija in p.get("parts") or []:
            recorrer(hija)

    recorrer(parte)
    if planos:
        return "\n".join(planos).strip()
    if htmls:
        sin_etiquetas = re.sub(r"<[^>]+>", " ", "\n".join(htmls))
        return re.sub(r"\s+", " ", html.unescape(sin_etiquetas)).strip()
    return ""


class Gmail(Conector):
    nombre = "gmail"
    titulo = "Gmail"
    oauth = "google"
    # Leer + enviar; nada de borrar ni modificar etiquetas.
    permisos = ["https://www.googleapis.com/auth/gmail.readonly",
                "https://www.googleapis.com/auth/gmail.send"]
    base_url = "https://gmail.googleapis.com/gmail/v1/users/me/"

    def herramientas(self):
        return [
            herramienta("correo_bandeja", "Lista los últimos correos de la bandeja de entrada "
                        "(id, remitente, asunto, fecha).", self.bandeja,
                        {"cantidad": entero("Cuántos, de 1 a 10. Por defecto 5.")}),
            herramienta("correo_buscar", "Busca correos con la sintaxis de Gmail, por ejemplo "
                        "'from:sara', 'subject:examen', 'is:unread'.", self.buscar,
                        {"consulta": texto("La búsqueda.")}, ["consulta"]),
            herramienta("correo_leer", "Lee un correo completo por su id (de correo_bandeja "
                        "o correo_buscar).", self.leer, {"id": texto("Id del correo.")}, ["id"]),
            herramienta("correo_redactar", "Redacta un correo o una respuesta. NO lo envía: "
                        "David lo ve y confirma con sí o no. Para responder a un correo, pasa "
                        "su id en responder_a. Si solo sabes el nombre del destinatario, busca "
                        "antes su dirección con correo_buscar.", self.enviar,
                        {"para": texto("Dirección de correo del destinatario."),
                         "asunto": texto("Asunto."),
                         "cuerpo": texto("Texto del correo."),
                         "responder_a": texto("Opcional: id del correo al que se responde.")},
                        ["para", "asunto", "cuerpo"], escritura=True,
                        propuesta=lambda para, asunto, cuerpo, responder_a=None:
                            f"enviar este correo a {para} (asunto «{asunto}»):\n\n{cuerpo}\n\n"),
        ]

    def _listar(self, params):
        datos = self.http("GET", "messages", params=params) or {}
        ids = [m["id"] for m in datos.get("messages", [])]
        if not ids:
            return "No encontré correos."
        lineas = []
        for i in ids:
            m = self.http("GET", f"messages/{i}", params={
                "format": "metadata", "metadataHeaders": ["From", "Subject", "Date"]})
            h = _cabeceras(m)
            lineas.append(f"- [{i}] {h.get('from', '?')} — {h.get('subject', '(sin asunto)')} "
                          f"({h.get('date', '')})")
        return "\n".join(lineas)

    def bandeja(self, cantidad=5):
        return self._listar({"labelIds": "INBOX", "maxResults": max(1, min(int(cantidad), 10))})

    def buscar(self, consulta):
        return self._listar({"q": consulta, "maxResults": 10})

    def leer(self, id):
        m = self.http("GET", f"messages/{id}", params={"format": "full"})
        h = _cabeceras(m)
        cuerpo = texto_del_correo(m.get("payload") or {}) or m.get("snippet", "")
        return (f"De: {h.get('from', '?')}\nPara: {h.get('to', '?')}\n"
                f"Asunto: {h.get('subject', '(sin asunto)')}\nFecha: {h.get('date', '')}\n\n"
                f"{cuerpo[:4000]}")

    def enviar(self, para, asunto, cuerpo, responder_a=None):
        # Solo corre después del "si" de David (ver conectores/__init__.py).
        msg = EmailMessage()
        msg["To"], msg["Subject"] = para, asunto
        msg.set_content(cuerpo)
        envio = {}
        if responder_a:
            original = self.http("GET", f"messages/{responder_a}", params={
                "format": "metadata", "metadataHeaders": ["Message-ID"]})
            mid = _cabeceras(original).get("message-id")
            if mid:  # así Gmail lo encadena en la misma conversación
                msg["In-Reply-To"] = msg["References"] = mid
            envio["threadId"] = original.get("threadId")
        envio["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        self.http("POST", "messages/send", json=envio)
        return f"Correo enviado a {para}."
