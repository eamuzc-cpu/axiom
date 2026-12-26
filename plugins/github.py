"""GitHub por la API REST (portado de github_tool de v1, sin dependencias).
GITHUB_TOKEN en .env es opcional para leer repos públicos (con él, más cuota)
y obligatorio para comentar."""
import json
import os
import urllib.request
from typing import Annotated

from axiom.herramientas import herramienta

API = "https://api.github.com"
Repo = Annotated[str, "Repositorio como dueño/nombre"]


def _api(ruta: str, datos: dict | None = None, diff: bool = False):
    cabeceras = {"Accept": "application/vnd.github.v3.diff" if diff else "application/vnd.github+json", "User-Agent": "axiom"}
    if os.environ.get("GITHUB_TOKEN"):
        cabeceras["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    req = urllib.request.Request(API + ruta, data=json.dumps(datos).encode() if datos else None, headers=cabeceras)
    with urllib.request.urlopen(req, timeout=15) as r:
        cuerpo = r.read().decode("utf-8", errors="replace")
    return cuerpo if diff else json.loads(cuerpo)


@herramienta(riesgo="seguro")
def issues_github(repo: Repo, estado: Annotated[str, "open, closed o all"] = "open") -> str:
    """Lista issues de un repositorio de GitHub."""
    issues = [i for i in _api(f"/repos/{repo}/issues?state={estado}&per_page=20") if "pull_request" not in i]
    return "\n".join(f"#{i['number']}: {i['title']}" for i in issues) or f"No hay issues {estado} en {repo}."


@herramienta(riesgo="seguro")
def prs_github(repo: Repo, estado: Annotated[str, "open, closed o all"] = "open") -> str:
    """Lista pull requests de un repositorio de GitHub."""
    prs = _api(f"/repos/{repo}/pulls?state={estado}&per_page=20")
    return "\n".join(f"#{p['number']}: {p['title']} ({p['user']['login']})" for p in prs) or f"No hay PRs {estado} en {repo}."


@herramienta(riesgo="seguro")
def diff_pr_github(repo: Repo, numero: int) -> str:
    """Trae el diff de un pull request."""
    return _api(f"/repos/{repo}/pulls/{numero}", diff=True)[:6000]


@herramienta(riesgo="preguntar")
def comentar_github(repo: Repo, numero: Annotated[int, "Número del issue o PR"], texto: str) -> str:
    """Publica un comentario en un issue o PR. Pide confirmación antes."""
    _api(f"/repos/{repo}/issues/{numero}/comments", {"body": texto})
    return f"Comentario publicado en {repo}#{numero}."
