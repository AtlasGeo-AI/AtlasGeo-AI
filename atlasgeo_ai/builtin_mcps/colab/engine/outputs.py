# ==============================================================================
# SCRIPT_ID: colab_outputs
# DESCRIPTION: Convierte las salidas del kernel (formato nbformat) en registros que la WebUI dibuja y el LLM lee:
#   texto (stdout/stderr unidos), errores sin colores ANSI, imagenes y HTML (tablas, mapas folium, widgets
#   embebidos) guardados como archivos de la ejecucion. Al LLM solo le llega texto y rutas, nunca base64.
# INPUTS: {"outputs": "list nbformat", "folder": "carpeta de la ejecucion"}
# OUTPUTS: {"list": "registros {kind: stream|error|image|html|text, ...}"}
# DEPENDENCIES: [stdlib]
# EPSG_TARGET: n/a
# ==============================================================================
"""Salidas de una ejecucion en Colab: registros para la WebUI y resumen para el LLM."""

from __future__ import annotations

import base64
import binascii
import re
from pathlib import Path
from typing import Any

MAX_TEXT_CHARS = 200_000            # por registro de texto guardado (la WebUI no necesita mas)
LLM_TEXT_CHARS = 6_000              # texto que se devuelve al LLM
LLM_TRACEBACK_LINES = 12
WIDGET_MIME = "application/vnd.jupyter.widget-view+json"
_IMAGE_MIMES = {"image/png": ".png", "image/jpeg": ".jpg"}
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
# HTML que no dibuja nada (solo <style>, comentarios o espacios), como los estilos que publica geemap al importarse.
_INVISIBLE_HTML = re.compile(r"<style\b[^>]*>.*?</style>|<!--.*?-->|\s+", re.S | re.I)


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text or "")


def _text(value: Any) -> str:
    """Los campos de texto de nbformat llegan como str o lista de lineas."""
    return "".join(value) if isinstance(value, list) else str(value or "")


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + f"\n… ({len(text) - limit} caracteres mas)"


def _rich(data: dict[str, Any], folder: Path, index: int) -> dict[str, Any]:
    """Registro de un display_data / execute_result con el tipo MIME mas util ({} si no hay nada que mostrar)."""
    for mime, ext in _IMAGE_MIMES.items():
        if mime in data:
            try:
                raw = base64.b64decode(_text(data[mime]))
            except (binascii.Error, ValueError):
                break
            name = f"out_{index}{ext}"
            (folder / name).write_bytes(raw)
            return {"kind": "image", "file": name, "mime": mime}
    if "image/svg+xml" in data:
        name = f"out_{index}.svg"
        (folder / name).write_text(_text(data["image/svg+xml"]), encoding="utf-8")
        return {"kind": "image", "file": name, "mime": "image/svg+xml"}
    if "text/html" in data and not _INVISIBLE_HTML.sub("", _text(data["text/html"])):
        return {}
    if "text/html" in data:
        name = f"out_{index}.html"
        (folder / name).write_text(_text(data["text/html"]), encoding="utf-8")
        return {"kind": "html", "file": name, "text": _clip(_text(data.get("text/plain")), 300)}
    if WIDGET_MIME in data:
        return {"kind": "text", "text": "(widget sin vista embebida: muestralo con display() o usa folium)"}
    return {"kind": "text", "text": _clip(_text(data.get("text/plain")), MAX_TEXT_CHARS)}


def to_records(outputs: list[dict[str, Any]], folder: Path) -> list[dict[str, Any]]:
    """Registros de las salidas, en orden. Los stream consecutivos del mismo canal se unen."""
    folder.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    for index, out in enumerate(outputs):
        kind = out.get("output_type")
        if kind == "stream":
            name, text = str(out.get("name") or "stdout"), _text(out.get("text"))
            last = records[-1] if records else None
            if last and last["kind"] == "stream" and last["name"] == name:
                last["text"] = _clip(last["text"] + text, MAX_TEXT_CHARS)
            else:
                records.append({"kind": "stream", "name": name, "text": _clip(text, MAX_TEXT_CHARS)})
        elif kind == "error":
            records.append({"kind": "error", "ename": str(out.get("ename") or "Error"),
                            "evalue": strip_ansi(str(out.get("evalue") or "")),
                            "traceback": [strip_ansi(line) for line in out.get("traceback") or []]})
        elif kind in ("display_data", "execute_result"):
            rich = _rich(out.get("data") or {}, folder, index)
            if rich:                                       # {} = salida sin nada que mostrar
                records.append(rich)
    return records


def error_of(records: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((r for r in records if r["kind"] == "error"), None)


def llm_summary(records: list[dict[str, Any]], folder: Path) -> dict[str, Any]:
    """Lo que ve el LLM: texto recortado, el error con el final del traceback y las rutas de figuras y tablas."""
    text = "".join(r["text"] for r in records if r["kind"] == "stream")
    text += "".join(r["text"] + "\n" for r in records if r["kind"] == "text")
    out: dict[str, Any] = {"output": _clip(text, LLM_TEXT_CHARS)}
    err = error_of(records)
    if err:
        out["error"] = {"type": err["ename"], "message": err["evalue"][:500],
                        "traceback": "\n".join(err["traceback"][-LLM_TRACEBACK_LINES:])[-3000:]}
    files = [{"kind": r["kind"], "path": str(folder / r["file"])} for r in records if r.get("file")]
    if files:
        out["files"] = files
        out["note"] = "Las figuras, tablas y mapas se ven en la pestaña Colab de la WebUI."
    return out
