"""Vista Documentos de la WebUI: subir archivos sueltos o una carpeta entera
(PDF/Word/Excel/PowerPoint/HTML/Markdown...) y convertirlos a Markdown en local con MarkItDown (sin gastar
tokens del LLM), guardarlos o llevarlos al cerebro. Es la unica entrada de documentos, skills del usuario y
notas (p. ej. una boveda de Obsidian). Sin workspace y sin LLM."""

from __future__ import annotations

from typing import Any

from atlasgeo_ai.tools.ingest import INGESTIBLE_EXTS
from atlasgeo_ai.views.webui import templates
from atlasgeo_ai.views.webui.registry import view


@view("documents", "Documentos", "documents", "Documentos a Markdown",
      "Sube archivos o carpetas y llévalos al cerebro sin gastar tokens", order=44)
def render(state: dict[str, Any]) -> str:
    accept = ",".join(sorted(INGESTIBLE_EXTS))
    formats = ", ".join(e.lstrip(".").upper() for e in sorted(INGESTIBLE_EXTS))
    return templates.render_template("views/documents.html", state=state, accept=accept, formats=formats)