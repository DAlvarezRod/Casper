# GitHub: issues, pull requests y archivos de los repos de David. Solo
# lectura, con un token personal de permisos de lectura (más simple que OAuth).
import base64

from .base import Conector, herramienta, texto


class GitHub(Conector):
    nombre = "github"
    titulo = "GitHub"
    oauth = None  # token personal, se pega una vez con --conectar github
    base_url = "https://api.github.com/"

    def http(self, metodo, ruta, headers=None, **kwargs):
        cabeceras = {"Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28", **(headers or {})}
        return super().http(metodo, ruta, headers=cabeceras, **kwargs)

    def herramientas(self):
        repo = texto("Repositorio: 'nombre' (de David) o 'dueño/nombre'.")
        estado = texto("Opcional: open, closed o all. Por defecto open.")
        return [
            herramienta("github_issues", "Issues de un repositorio de GitHub.", self.issues,
                        {"repo": repo, "estado": estado}, ["repo"]),
            herramienta("github_prs", "Pull requests de un repositorio de GitHub.", self.prs,
                        {"repo": repo, "estado": estado}, ["repo"]),
            herramienta("github_archivo", "Lee un archivo (o lista una carpeta) de un repositorio "
                        "de GitHub.", self.archivo,
                        {"repo": repo, "ruta": texto("Ruta dentro del repo; vacío = la raíz.")},
                        ["repo"]),
        ]

    def _repo(self, repo):
        if "/" in repo:
            return repo
        return f"{self.http('GET', 'user')['login']}/{repo}"

    def issues(self, repo, estado="open"):
        r = self._repo(repo)
        datos = self.http("GET", f"repos/{r}/issues", params={"state": estado, "per_page": 15}) or []
        # La API de issues también devuelve los PR: esos se quitan.
        issues = [i for i in datos if "pull_request" not in i]
        if not issues:
            return f"No hay issues ({estado}) en {r}."
        return "\n".join(f"- #{i['number']} {i['title']} ({i['state']}, @{i['user']['login']})"
                         for i in issues)

    def prs(self, repo, estado="open"):
        r = self._repo(repo)
        datos = self.http("GET", f"repos/{r}/pulls", params={"state": estado, "per_page": 15}) or []
        if not datos:
            return f"No hay pull requests ({estado}) en {r}."
        return "\n".join(f"- #{p['number']} {p['title']} ({p['head']['ref']} → {p['base']['ref']}, "
                         f"@{p['user']['login']})" for p in datos)

    def archivo(self, repo, ruta=""):
        r = self._repo(repo)
        datos = self.http("GET", f"repos/{r}/contents/{ruta.strip('/')}")
        if isinstance(datos, list):  # es una carpeta
            return f"{r}/{ruta}:\n" + "\n".join(
                f"- {d['name']}{'/' if d['type'] == 'dir' else ''}" for d in datos)
        contenido = base64.b64decode(datos.get("content", "")).decode("utf-8", "replace")
        cola = "\n[…recortado]" if len(contenido) > 4000 else ""
        return f"{r}/{datos['path']}:\n{contenido[:4000]}{cola}"
