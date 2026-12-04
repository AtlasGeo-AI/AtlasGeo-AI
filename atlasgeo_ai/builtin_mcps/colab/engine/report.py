# ==============================================================================
# SCRIPT_ID: colab_report
# DESCRIPTION: Informe tecnico desde el cuaderno de Colab: un HTML autonomo (se abre sin conexion y se imprime a PDF
#   desde el navegador) con el texto de las celdas de Markdown, el codigo (opcional), sus resultados (texto, tablas,
#   graficos y mapas embebidos) y el linaje de los datos: capas de entrada con su origen, filtro, workspace y CRS,
#   scripts reutilizados con sus parametros, maquina y fecha de cada celda. Se guarda en el workspace.
# INPUTS: {"cells": "[{markdown} | {exec}] en orden", "title": "str", "include_code": "bool", "workspace": "ruta"}
# OUTPUTS: {"path": "str HTML en <workspace>/outputs/colab/informes/"}
# DEPENDENCIES: [markdown-it-py (opcional: sin el, el texto va sin formato)]
# EPSG_TARGET: n/a
# ==============================================================================
"""Informe HTML del cuaderno de Colab con el linaje de sus datos."""

from __future__ import annotations

import base64
import html
import time
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine import session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError
from atlasgeo_ai.paths import free_path

REPORTS_SUBDIR = "informes"             # dentro de <workspace>/outputs/colab/
DEFAULT_TITLE = "Informe"
DATE_FORMAT = "%Y-%m-%d %H:%M"
MAP_HEIGHT_PX = 460
FRAME_SANDBOX = "allow-scripts"         # mapas y tablas HTML aislados del informe
MARKDOWN_KEY = "markdown"

_STYLE = """
body{font:15px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;max-width:960px;margin:32px auto;padding:0 20px;
color:#1f2328}
h1{font-size:28px;border-bottom:2px solid #d0d7de;padding-bottom:6px}
h2{font-size:21px;margin-top:28px}
pre{background:#f6f8fa;border:1px solid #d0d7de;border-radius:6px;padding:10px;overflow:auto;font-size:12.5px}
pre.code{border-left:3px solid #0969da}
pre.err{background:#fff1f0;border-color:#ffccc7;color:#a8071a}
img{max-width:100%;height:auto}
iframe{width:100%;border:1px solid #d0d7de;border-radius:6px}
table.lineage{border-collapse:collapse;width:100%;font-size:13px}
table.lineage th,table.lineage td{border:1px solid #d0d7de;padding:5px 8px;text-align:left;vertical-align:top}
.meta{color:#57606a;font-size:12px}
@media print{iframe{display:none}pre{white-space:pre-wrap}}
"""


def _markdown(text: str) -> str:
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        return f"<pre>{html.escape(text)}</pre>"
    return MarkdownIt("commonmark", {"html": False}).enable("table").render(text)


def _output(record: dict[str, Any], folder: Path | None) -> str:
    kind = record.get("kind")
    if kind in ("stream", "text"):
        return f"<pre>{html.escape(str(record.get('text') or ''))}</pre>"
    if kind == "error":
        return f"<pre class=\"err\">{html.escape(str(record.get('ename')))}: {html.escape(str(record.get('evalue')))}</pre>"
    path = folder / str(record.get("file") or "") if folder and record.get("file") else None
    if path is None or not path.is_file():
        return ""
    if kind == "image":
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"<p><img alt=\"figura\" src=\"data:{html.escape(str(record.get('mime')))};base64,{data}\"></p>"
    if kind == "html":
        doc = html.escape(path.read_text(encoding="utf-8", errors="replace"), quote=True)
        return f"<iframe sandbox=\"{FRAME_SANDBOX}\" height=\"{MAP_HEIGHT_PX}\" srcdoc=\"{doc}\"></iframe>"
    return ""


def _when(record: dict[str, Any]) -> str:
    started = record.get("started_at")
    return time.strftime(DATE_FORMAT, time.localtime(float(started))) if started else ""


def _lineage_rows(records: list[dict[str, Any]]) -> list[str]:
    rows = []
    for rec in records:
        lin = rec.get("lineage") or {}
        if "layer" in lin:
            layer = lin["layer"]
            detail = "; ".join(x for x in (
                f"filtro: {layer['where']}" if layer.get("where") else "",
                f"workspace: {layer['workspace']}" if layer.get("workspace") else "",
                f"EPSG:{layer['epsg']}" if layer.get("epsg") else "CRS de origen") if x)
            rows.append((f"Capa <code>{html.escape(str(layer.get('variable')))}</code>",
                         html.escape(str(layer.get("origin"))), html.escape(detail), _when(rec)))
        if "script" in lin:
            script = lin["script"]
            rows.append((f"Script <code>{html.escape(str(script.get('id')))}</code>", "scripts de Colab de AtlasGeo",
                         html.escape(", ".join(f"{k}={v!r}" for k, v in (script.get("params") or {}).items())),
                         _when(rec)))
    return [f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>" for a, b, c, d in rows]


def build(cells: list[dict[str, Any]], title: str = DEFAULT_TITLE, *, include_code: bool = True) -> str:
    """HTML del informe para `cells` ({"markdown": texto} o {"exec": id}, en orden)."""
    parts, used = [], []
    for cell in cells:
        if not isinstance(cell, dict):
            continue
        if MARKDOWN_KEY in cell:
            parts.append(_markdown(str(cell[MARKDOWN_KEY] or "")))
            continue
        record = session.read_execution(str(cell.get("exec") or ""))
        if not record:
            continue
        used.append(record)
        folder = session.execution_folder(record["id"])
        if include_code:
            parts.append(f"<pre class=\"code\">{html.escape(str(record.get('code') or ''))}</pre>")
        parts.extend(_output(o, folder) for o in record.get("outputs") or [])
    if not used:
        raise ColabError("El informe necesita al menos una celda de codigo ejecutada.")
    machines = sorted({str(r.get("accelerator")) for r in used if r.get("accelerator")})
    rows = _lineage_rows(used)
    lineage = ("<table class=\"lineage\"><tr><th>Dato</th><th>Origen</th><th>Detalle</th><th>Fecha</th></tr>"
               + "".join(rows) + "</table>") if rows else "<p class=\"meta\">Sin capas ni scripts de AtlasGeo.</p>"
    title = " ".join(str(title or "").split()) or DEFAULT_TITLE
    return (f"<!DOCTYPE html><html lang=\"es\"><head><meta charset=\"utf-8\"><title>{html.escape(title)}</title>"
            f"<style>{_STYLE}</style></head><body><h1>{html.escape(title)}</h1>"
            f"<p class=\"meta\">Generado por AtlasGeo AI el {time.strftime(DATE_FORMAT)} · Google Colab "
            f"({html.escape(', '.join(machines) or 'maquina')}) · {len(used)} celdas ejecutadas</p>"
            + "".join(p for p in parts if p)
            + f"<h2>Linaje de los datos</h2>{lineage}</body></html>")


def save(cells: list[dict[str, Any]], workspace_root: Path, title: str = DEFAULT_TITLE, *,
         include_code: bool = True) -> dict[str, Any]:
    """Escribe el informe en <workspace>/outputs/colab/informes/<titulo>.html (sin sobrescribir)."""
    from atlasgeo_ai.tools.layer_extract import safe_name

    document = build(cells, title, include_code=include_code)
    dest = free_path(Path(workspace_root).joinpath(*settings.DOWNLOAD_SUBDIR, REPORTS_SUBDIR,
                                                   f"{safe_name(title or DEFAULT_TITLE)}.html"))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(document, encoding="utf-8")
    return {"path": str(dest), "cells": sum(1 for c in cells if isinstance(c, dict) and c.get("exec"))}
