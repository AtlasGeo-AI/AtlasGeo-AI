# ==============================================================================
# SCRIPT_ID: colab_notebook
# DESCRIPTION: Cuadernos .ipynb de Colab: guardar las celdas del cuaderno (texto y ejecuciones con sus salidas
#   originales, como las ve Colab) en la carpeta de Drive de AtlasGeo, como hace Colab web (el mismo nombre se
#   actualiza como nueva version), con el enlace para abrirlo en Colab; abrir un cuaderno de esa carpeta con su texto,
#   su codigo y sus salidas; y leer las celdas de un .ipynb del equipo para el editor.
# INPUTS: {"cells": "ids de ejecucion o {'markdown': texto}, en orden", "name": "nombre del cuaderno", "path": "ruta .ipynb"}
# OUTPUTS: {"dict": "cuaderno guardado en Drive con su enlace, o celdas de codigo"}
# DEPENDENCIES: [nbformat]
# EPSG_TARGET: n/a
# ==============================================================================
"""Cuadernos .ipynb a partir del historial de ejecuciones."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine import auth, drive, session, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError, raise_for_google
from atlasgeo_ai.builtin_mcps.colab.engine.transfer import clean_remote

SUFFIX = ".ipynb"
NB_VERSION = 4
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
UPLOAD_PARAMS = {"uploadType": "multipart", "fields": "id,name"}
COLAB_MIME = "application/vnd.google.colaboratory"
COLAB_OPEN_URL = "https://colab.research.google.com/drive/{file_id}"
HTTP_TIMEOUT_S = 120
_BOUNDARY = "atlasgeo-colab-notebook"
CODE_KEY = "code"                   # tipos de celda de nbformat: tambien son las llaves de las celdas que van al editor
MARKDOWN_KEY = "markdown"
# Campos que nbformat 4 admite en cada tipo de salida. Los mensajes del kernel traen otros (transient...) que un
# .ipynb no acepta.
OUTPUT_FIELDS = {
    "stream": ("name", "text"),
    "display_data": ("data", "metadata"),
    "execute_result": ("data", "metadata", "execution_count"),
    "error": ("ename", "evalue", "traceback"),
}


def _execution(exec_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    folder = session.execution_folder(exec_id)
    record = session.read_execution(exec_id)
    if folder is None or not record:
        raise ColabError(f"No existe la ejecucion {exec_id}.")
    raw = settings.read_json(folder / session.RAW_FILE).get("outputs") or []
    return record, raw


def _nb_output(out: dict[str, Any], count: int) -> dict[str, Any] | None:
    """Salida del kernel como salida de .ipynb (None si su tipo no va en un cuaderno)."""
    kind = out.get("output_type")
    if kind not in OUTPUT_FIELDS:
        return None
    clean = {"output_type": kind, **{k: out[k] for k in OUTPUT_FIELDS[kind] if k in out}}
    if kind in ("display_data", "execute_result"):
        clean.setdefault("data", {})
        clean.setdefault("metadata", {})
    if kind == "execute_result":
        clean["execution_count"] = count
    return clean


def build(cells: list[Any]) -> Any:
    """Cuaderno con las celdas en el orden dado: un id de ejecucion (o {"exec": id}) es una celda de codigo con sus
    salidas originales; {"markdown": texto} es una celda de texto."""
    import nbformat

    if not cells:
        raise ColabError("El cuaderno no tiene celdas que guardar.")
    nb = nbformat.v4.new_notebook()
    nb.metadata.update({"kernelspec": {"name": "python3", "display_name": "Python 3"},
                        "language_info": {"name": "python"}})
    count = 0
    for item in cells:
        if isinstance(item, dict) and MARKDOWN_KEY in item:
            nb.cells.append(nbformat.v4.new_markdown_cell(source=str(item[MARKDOWN_KEY] or "")))
            continue
        count += 1
        record, raw = _execution(str(item.get("exec") if isinstance(item, dict) else item))
        cell = nbformat.v4.new_code_cell(source=record.get("code") or "", execution_count=count)
        cell.outputs = [nbformat.from_dict(clean) for clean in (_nb_output(out, count) for out in raw) if clean]
        nb.cells.append(cell)
    nbformat.validate(nb)
    return nb


def _parse(text: str) -> Any:
    import nbformat

    try:
        return nbformat.reads(text, as_version=NB_VERSION)
    except (ValueError, json.JSONDecodeError) as exc:
        raise ColabError(f"No se pudo leer el cuaderno: {exc}") from exc


def read_cells(path: Path) -> list[dict[str, str]]:
    """Celdas de un .ipynb del equipo, en orden: {"code": ...} o {"markdown": ...} (sin salidas)."""
    path = Path(path)
    if path.suffix.lower() != SUFFIX or not path.is_file():
        raise ColabError(f"No es un cuaderno .ipynb: {path}")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ColabError(f"No se pudo leer el cuaderno: {exc}") from exc
    return [{cell.cell_type: cell.source} for cell in _parse(text).cells
            if cell.cell_type in (CODE_KEY, MARKDOWN_KEY) and cell.source.strip()]


def code_cells(path: Path) -> list[str]:
    """Codigo de las celdas de un .ipynb (las de texto se omiten), en orden."""
    return [cell[CODE_KEY] for cell in read_cells(path) if CODE_KEY in cell]


def open_from_drive(path: str) -> dict[str, Any]:
    """Abre un cuaderno de la carpeta de Drive: sus celdas de texto y de codigo, estas con sus salidas guardadas (sin
    ejecutarse)."""
    rel = clean_remote(path)
    if not rel.lower().endswith(SUFFIX):
        raise ColabError(f"No es un cuaderno .ipynb: {path}")
    item = next((f for f in drive.list_saved()["files"] if f["path"] == rel), None)
    if item is None:
        raise ColabError(f"No esta en la carpeta de Drive: {path}.")
    resp = auth.authorized_session().get(f"{drive.DRIVE_FILES_URL}/{item['id']}", params={"alt": "media"},
                                         timeout=HTTP_TIMEOUT_S)
    if not resp.ok:
        raise_for_google(resp, auth.quota_project())
    try:
        nb = _parse(resp.content.decode("utf-8"))
    except UnicodeDecodeError as exc:
        raise ColabError(f"No se pudo leer el cuaderno: {exc}") from exc
    cells = [{MARKDOWN_KEY: cell.source} if cell.cell_type == MARKDOWN_KEY else
             {CODE_KEY: cell.source, "exec": session.record_imported(cell.source, [dict(o) for o in cell.get("outputs", [])])}
             for cell in nb.cells if cell.cell_type in (CODE_KEY, MARKDOWN_KEY)]
    return {"name": Path(rel).stem, "drive_path": "/".join((*settings.DRIVE_FOLDER, rel)), "cells": cells}


def save_to_drive(cells: list[Any], name: str) -> dict[str, Any]:
    """Guarda el cuaderno en la carpeta de Drive de AtlasGeo y da el enlace para abrirlo en Colab. Si ya hay uno con
    ese nombre se actualiza (Drive guarda la version anterior en su historial), como al guardar en Colab web."""
    import nbformat

    title = (Path(str(name or "")).stem or settings.DEFAULT_NOTEBOOK_NAME) + SUFFIX
    content = nbformat.writes(build(cells))
    http = auth.authorized_session()
    folder = drive.folder_id(http)
    existing = next((f for f in drive.children(http, folder) if f["name"] == title and f["mimeType"] != drive.FOLDER_MIME), None)
    metadata = {"mimeType": COLAB_MIME} if existing else {"name": title, "mimeType": COLAB_MIME, "parents": [folder]}
    body = (f"--{_BOUNDARY}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{json.dumps(metadata)}\r\n"
            f"--{_BOUNDARY}\r\nContent-Type: application/x-ipynb+json\r\n\r\n{content}\r\n--{_BOUNDARY}--\r\n")
    send = http.patch if existing else http.post
    url = f"{DRIVE_UPLOAD_URL}/{existing['id']}" if existing else DRIVE_UPLOAD_URL
    resp = send(url, params=UPLOAD_PARAMS, data=body.encode("utf-8"), timeout=HTTP_TIMEOUT_S,
                headers={"Content-Type": f"multipart/related; boundary={_BOUNDARY}"})
    file_id = raise_for_google(resp, auth.quota_project())["id"]
    return {"drive_id": file_id, "name": title, "drive_path": "/".join((*settings.DRIVE_FOLDER, title)),
            "cells": len(cells), "updated": existing is not None, "url": COLAB_OPEN_URL.format(file_id=file_id)}
