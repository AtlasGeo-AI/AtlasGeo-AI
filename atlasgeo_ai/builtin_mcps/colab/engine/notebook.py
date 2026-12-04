# ==============================================================================
# SCRIPT_ID: colab_notebook
# DESCRIPTION: Cuadernos .ipynb de las ejecuciones de Colab: guardar en el workspace las ejecuciones elegidas (codigo
#   y salidas originales, como las ve Colab), leer las celdas de codigo de un .ipynb para el editor y subir un
#   cuaderno a la carpeta de Drive del usuario para abrirlo en Colab (permiso drive.file: solo ve lo que AtlasGeo crea).
# INPUTS: {"exec_ids": "list[str]", "dest": "ruta .ipynb", "path": "ruta .ipynb"}
# OUTPUTS: {"dict": "ruta guardada, celdas o enlace de Colab"}
# DEPENDENCIES: [nbformat]
# EPSG_TARGET: n/a
# ==============================================================================
"""Cuadernos .ipynb a partir del historial de ejecuciones."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.colab.engine import auth, settings
from atlasgeo_ai.builtin_mcps.colab.engine.errors import ColabError, explain_google_error
from atlasgeo_ai.builtin_mcps.colab.engine.transfer import free_path

SUFFIX = ".ipynb"
NB_VERSION = 4
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart&fields=id,name"
COLAB_MIME = "application/vnd.google.colaboratory"
COLAB_OPEN_URL = "https://colab.research.google.com/drive/{file_id}"
HTTP_TIMEOUT_S = 120
_BOUNDARY = "atlasgeo-colab-notebook"
# Campos que nbformat 4 admite en cada tipo de salida. Los mensajes del kernel traen otros (transient...) que un
# .ipynb no acepta.
OUTPUT_FIELDS = {
    "stream": ("name", "text"),
    "display_data": ("data", "metadata"),
    "execute_result": ("data", "metadata", "execution_count"),
    "error": ("ename", "evalue", "traceback"),
}


def _execution(exec_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from atlasgeo_ai.builtin_mcps.colab.engine import session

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


def build(exec_ids: list[str]) -> Any:
    """Cuaderno con una celda por ejecucion, en el orden dado, con sus salidas originales."""
    import nbformat

    if not exec_ids:
        raise ColabError("Elige al menos una ejecucion para el cuaderno.")
    nb = nbformat.v4.new_notebook()
    nb.metadata.update({"kernelspec": {"name": "python3", "display_name": "Python 3"},
                        "language_info": {"name": "python"}})
    for count, exec_id in enumerate(exec_ids, start=1):
        record, raw = _execution(exec_id)
        cell = nbformat.v4.new_code_cell(source=record.get("code") or "", execution_count=count)
        cell.outputs = [nbformat.from_dict(clean) for clean in (_nb_output(out, count) for out in raw) if clean]
        nb.cells.append(cell)
    nbformat.validate(nb)
    return nb


def save(exec_ids: list[str], dest: Path) -> dict[str, Any]:
    """Guarda el cuaderno en `dest` (.ipynb). No sobrescribe: si existe agrega _2, _3..."""
    import nbformat

    dest = Path(dest)
    if dest.suffix.lower() != SUFFIX:
        dest = dest.with_suffix(SUFFIX)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest = free_path(dest)
    nbformat.write(build(exec_ids), str(dest))
    return {"path": str(dest), "cells": len(exec_ids)}


def code_cells(path: Path) -> list[str]:
    """Codigo de las celdas de un .ipynb (las de texto se omiten), en orden."""
    import nbformat

    path = Path(path)
    if path.suffix.lower() != SUFFIX or not path.is_file():
        raise ColabError(f"No es un cuaderno .ipynb: {path}")
    try:
        nb = nbformat.read(str(path), as_version=NB_VERSION)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise ColabError(f"No se pudo leer el cuaderno: {exc}") from exc
    return [cell.source for cell in nb.cells if cell.cell_type == "code" and cell.source.strip()]


def open_in_colab(exec_ids: list[str], name: str) -> dict[str, Any]:
    """Sube el cuaderno a Drive (carpeta raiz del usuario) y devuelve el enlace para abrirlo en Colab."""
    import nbformat

    title = (Path(name).stem or "atlasgeo") + SUFFIX
    metadata = json.dumps({"name": title, "mimeType": COLAB_MIME})
    content = nbformat.writes(build(exec_ids))
    body = (f"--{_BOUNDARY}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{metadata}\r\n"
            f"--{_BOUNDARY}\r\nContent-Type: application/x-ipynb+json\r\n\r\n{content}\r\n--{_BOUNDARY}--\r\n")
    resp = auth.authorized_session().post(
        DRIVE_UPLOAD_URL, data=body.encode("utf-8"), timeout=HTTP_TIMEOUT_S,
        headers={"Content-Type": f"multipart/related; boundary={_BOUNDARY}"})
    if not resp.ok:
        try:
            detail = resp.json()
        except ValueError:
            detail = {}
        raise ColabError(explain_google_error(resp.status_code, detail, auth.quota_project()))
    file_id = resp.json()["id"]
    return {"drive_id": file_id, "name": title, "url": COLAB_OPEN_URL.format(file_id=file_id)}
