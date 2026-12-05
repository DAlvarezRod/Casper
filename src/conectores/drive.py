# Google Drive: listar, buscar y leer archivos de texto. Solo lectura.
from .base import Conector, herramienta, texto

# Documentos de Google: no tienen contenido propio, se exportan a texto.
EXPORTAR = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "text/plain",
}
TEXTO_PLANO = ("application/json", "application/xml", "application/x-yaml")


class Drive(Conector):
    nombre = "drive"
    titulo = "Google Drive"
    oauth = "google"
    permisos = ["https://www.googleapis.com/auth/drive.readonly"]
    base_url = "https://www.googleapis.com/drive/v3/"

    def herramientas(self):
        return [
            herramienta("drive_buscar", "Lista los archivos recientes de Google Drive o busca "
                        "por nombre (id, nombre, tipo).", self.buscar,
                        {"consulta": texto("Opcional: parte del nombre del archivo.")}),
            herramienta("drive_leer", "Lee el contenido de un archivo de texto o documento de "
                        "Google por su id (de drive_buscar).", self.leer,
                        {"id": texto("Id del archivo.")}, ["id"]),
        ]

    def buscar(self, consulta=""):
        q = "trashed = false"
        if consulta:
            q += " and name contains '{}'".format(consulta.replace("\\", "\\\\").replace("'", "\\'"))
        datos = self.http("GET", "files", params={
            "q": q, "pageSize": 10, "orderBy": "modifiedTime desc",
            "fields": "files(id,name,mimeType,modifiedTime)"}) or {}
        archivos = datos.get("files", [])
        if not archivos:
            return f"No encontré archivos{f' con «{consulta}»' if consulta else ''}."
        return "\n".join(f"- [{a['id']}] {a['name']} ({a['mimeType'].split('.')[-1]}, "
                         f"{a.get('modifiedTime', '')[:10]})" for a in archivos)

    def leer(self, id):
        meta = self.http("GET", f"files/{id}", params={"fields": "id,name,mimeType"})
        nombre, tipo = meta["name"], meta["mimeType"]
        if tipo in EXPORTAR:
            contenido = self.http("GET", f"files/{id}/export",
                                  params={"mimeType": EXPORTAR[tipo]}, crudo=True)
        elif tipo.startswith("text/") or tipo in TEXTO_PLANO:
            contenido = self.http("GET", f"files/{id}", params={"alt": "media"}, crudo=True)
        else:
            return f"«{nombre}» es {tipo}: por ahora solo leo texto y documentos de Google."
        contenido = contenido or ""
        cola = "\n[…recortado]" if len(contenido) > 4000 else ""
        return f"{nombre}:\n{contenido[:4000]}{cola}"
