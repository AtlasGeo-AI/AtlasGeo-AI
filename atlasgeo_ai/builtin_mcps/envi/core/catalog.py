"""Catalogo de ENVITask: se lee de los .task de la instalacion (sin arrancar ENVI). Busqueda, detalle y capacidades."""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from atlasgeo_ai.builtin_mcps.envi.core import install


def task_dirs(exe: Path) -> list[Path]:
    """Carpetas con .task: las de la instalacion y las extra de ENVI_TASK_DIRS (separadas por os.pathsep)."""
    home = install.envi_home(exe)
    dirs = [home / "resource" / "templates" / "tasks", home / "extensions", home / "custom_code"]
    for extra in os.getenv("ENVI_TASK_DIRS", "").split(os.pathsep):
        if extra.strip():
            dirs.append(Path(extra.strip()))
    return [d for d in dirs if d.is_dir()]


@lru_cache(maxsize=2)
def catalog(exe_str: str) -> dict[str, dict[str, Any]]:
    """{nombre_en_minusculas: definicion .task} de todos los directorios de tareas."""
    cat: dict[str, dict[str, Any]] = {}
    for d in task_dirs(Path(exe_str)):
        for f in d.rglob("*.task"):
            try:
                data = json.loads(f.read_text(encoding="utf-8-sig"))
            except (OSError, json.JSONDecodeError):
                continue
            # Un .task corrupto/hostil (parametros que no son lista de dicts con name y type) se descarta:
            # si no, rompe el catalogo entero con KeyError/AttributeError en cada busqueda.
            params = data.get("parameters") if isinstance(data, dict) else None
            if (
                isinstance(data, dict)
                and isinstance(data.get("name"), str)
                and data["name"].strip()
                and isinstance(params, list)
                and all(isinstance(p, dict) and isinstance(p.get("name"), str) and "type" in p for p in params)
            ):
                cat[str(data["name"]).lower()] = data
    return cat


def short(text: Any, n: int) -> str:
    """Texto en una linea, recortado a `n` caracteres con elipsis."""
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# Tareas clave por flujo; si falta una (p. ej. FLAASH) el LLM debe saberlo ANTES de empezar a programar.
KEY_TASKS = {
    "atmosferica": ["flaash", "quac", "darksubtractioncorrection", "iarreflectancecorrection"],
    "calibracion": ["radiometriccalibration", "calculatequacgainoffset"],
    "relieve": ["topographicmodeling", "topographicfeatures"],
}
FLOW_HELP = (
    "Correccion atmosferica sin FLAASH: RadiometricCalibration (reflectancia TOA) + DarkSubtractionCorrection (DOS) "
    "o QUAC o IARReflectanceCorrection. FLAASH, si no hay tarea, solo se usa desde la interfaz de ENVI "
    "o con la API clasica; NO escribas cientos de lineas de IDL para emularlo."
)


def capabilities(cat: dict[str, dict[str, Any]]) -> dict[str, Any]:
    flows = {flow: {t: (t in cat) for t in tasks} for flow, tasks in KEY_TASKS.items()}
    notes = []
    if "flaash" not in cat:
        notes.append("FLAASH no tiene ENVITask en esta instalacion. " + FLOW_HELP)
    return {"tareas_clave": flows, "notas": notes}


def search_impl(query: str, limit: int) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    words = [w for w in re.split(r"\W+", query.lower()) if w]
    scored = []
    for task in catalog(str(exe)).values():
        name, disp = str(task["name"]).lower(), str(task.get("display_name", "")).lower()
        tags = " ".join(map(str, task.get("tags", []))).lower()
        desc = str(task.get("description", "")).lower()
        score = 0
        for w in words:
            score += 5 * (w in name) + 4 * (w in disp) + 3 * (w in tags) + 1 * (w in desc)
        if not words or score:
            scored.append((score, task))
    scored.sort(key=lambda s: (-s[0], str(s[1]["name"])))
    return {
        "total_matches": len(scored),
        "tasks": [
            {
                "task_name": t["name"],
                "display_name": t.get("display_name", ""),
                "tags": t.get("tags", []),
                "description": short(t.get("description"), 160),
            }
            for _, t in scored[:limit]
        ],
        "next": "get_envi_task_details(task_name) para ver parametros; run_envi_task para ejecutar.",
    }


def details_impl(task_name: str) -> dict[str, Any]:
    exe, err = install.need_exe()
    if err:
        return err
    task = catalog(str(exe)).get(task_name.strip().lower())
    if task is None:
        return {"error": f"Tarea '{task_name}' no encontrada. Usa search_envi_tasks para buscarla."}
    params = []
    for p in task.get("parameters", []):
        if p.get("hidden"):
            continue
        item: dict[str, Any] = {
            "name": p["name"],
            "type": p["type"],
            "direction": str(p.get("direction", "INPUT")).upper(),
            "required": bool(p.get("required", False)),
            "description": short(p.get("description"), 200),
        }
        for k in ("default", "min", "max", "choice_list", "uri_param"):
            if k in p:
                item["choices" if k == "choice_list" else k] = p[k]
        params.append(item)
    return {
        "task_name": task["name"],
        "display_name": task.get("display_name", ""),
        "description": short(task.get("description"), 400),
        "parameters": params,
        "usage": "run_envi_task(task_name, params={NOMBRE: valor}). Rasters/vectores de entrada = ruta de archivo; "
        "salidas raster: fija el parametro *_URI (o deja que output_dir lo asigne).",
    }
