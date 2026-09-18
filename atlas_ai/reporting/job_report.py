# ==============================================================================
# SCRIPT_ID: reporting_job_report
# DESCRIPTION: Reporte profesional AUTOMATICO a partir de un job (F3): el LLM no
#   redacta nada — el sistema arma el reporte con el estado, los pasos, los
#   productos (imagenes, mapas GeoJSON, tablas CSV) y el linaje que ya quedaron
#   registrados en el registro de eventos del gateway. Reutilizado por la tool
#   MCP generate_job_report, la WebUI, la CLI y el auto-reporte de jobs.
# INPUTS: {"job": "dict (de gateway_activity()['jobs'])", "template": "default|cartographic"}
# OUTPUTS: {"path": "ruta del PDF/HTML en ~/.atlasai/reports/"}
# DEPENDENCIES: [reporting.pdf_report, tools.gateway_activity, core.activity_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import csv
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.reporting.pdf_report import ReportBuilder, ReportingDependencyError

_STATUS_ES = {"success": "completado", "error": "con errores", "running": "en ejecución",
              "cancelled": "cancelado", "pending": "pendiente"}
_GEO_EXTS = {".geojson"}
_IMG_EXTS = {".png", ".jpg", ".jpeg"}
_MAX_TABLE_ROWS = 20
_MAX_MAPS = 3


def _human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n} B"


def _csv_rows(path: Path) -> list[dict[str, Any]]:
    try:
        with path.open(encoding="utf-8", errors="replace", newline="") as fh:
            reader = csv.DictReader(fh)
            return [row for _, row in zip(range(_MAX_TABLE_ROWS), reader)]
    except (OSError, csv.Error):
        return []


def build_job_report(
    job: dict[str, Any], *, template: str = "default", title: str | None = None
) -> ReportBuilder:
    """Arma el ReportBuilder de un job (dict con id, name, status, steps, ...)."""
    name = job.get("name", "job")
    status = _STATUS_ES.get(job.get("status", ""), job.get("status", "?"))
    outputs = [Path(p) for p in (job.get("output_files") or [])]
    existing = [p for p in outputs if p.is_file()]
    steps = job.get("steps") or []
    failed = [s for s in steps if s.get("status") == "error"]

    rb = ReportBuilder(title or f"Reporte de trabajo: {name}", template=template)

    resumen = [
        f"Trabajo «{name}» (id {job.get('id', '?')}) — estado: {status}.",
        f"Inicio: {job.get('started_at', 'n/d')}"
        + (f" · Fin: {job['finished_at']}" if job.get("finished_at") else "")
        + (f" · Duración: {job['duration_s']} s" if job.get("duration_s") is not None else "")
        + ".",
        f"Pasos ejecutados: {len(steps)} ({len(failed)} con error). "
        f"Productos generados: {len(existing)}.",
    ]
    if job.get("error"):
        resumen.append(f"Incidencia principal: {job['error']}")
    rb.add_section("Resumen ejecutivo", "\n\n".join(resumen))

    if steps:
        rb.add_table(
            [
                {"Paso": s.get("name", ""), "Estado": _STATUS_ES.get(s.get("status", ""), s.get("status", "")),
                 "Detalle": s.get("detail", "")}
                for s in steps
            ],
            ["Paso", "Estado", "Detalle"],
        )

    if existing:
        rb.add_section("Productos generados", "Archivos producidos por el trabajo (derivados; los datos originales no se modifican).")
        rb.add_table(
            [
                {"Archivo": p.name, "Tipo": p.suffix.lstrip(".").upper() or "?",
                 "Tamaño": _human_size(p.stat().st_size), "Ruta": str(p)}
                for p in existing
            ],
            ["Archivo", "Tipo", "Tamaño", "Ruta"],
        )
        maps = 0
        for p in existing:
            ext = p.suffix.lower()
            if ext in _IMG_EXTS:
                rb.add_image(p, p.name)
            elif ext in _GEO_EXTS and maps < _MAX_MAPS:
                try:
                    rb.add_map(str(p), p.name)
                    maps += 1
                except Exception:  # noqa: BLE001 - un GeoJSON invalido no debe tumbar el reporte
                    pass
            elif ext == ".csv":
                rows = _csv_rows(p)
                if rows:
                    rb.add_section(f"Vista previa: {p.name}", f"Primeras {len(rows)} filas.")
                    rb.add_table(rows)
    elif outputs:
        rb.add_section("Productos generados", "Los archivos declarados ya no existen en disco: " + ", ".join(p.name for p in outputs))

    if failed:
        rb.add_section(
            "Incidencias",
            "\n\n".join(f"{s.get('name')}: {s.get('detail') or 'sin detalle'}" for s in failed),
        )

    duration = job.get("duration_s")
    rb.add_lineage(
        sources=job.get("sources") or [],
        params=job.get("params") or {},
        script=job.get("script"),
        duration_seconds=float(duration) if duration is not None else None,
    )
    if job.get("memory_note"):
        rb.add_section("Trazabilidad", f"Nota de linaje en la bóveda de Obsidian: {job['memory_note']}")
    return rb


def find_job(job_id: str | None = None, events: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """Busca un job por id (o 'latest'/None = el más reciente que no sea un reporte)
    en el registro de eventos del gateway. Funciona desde cualquier proceso."""
    from atlas_ai.core.activity_store import read_events
    from atlas_ai.tools.gateway_activity import _from_events

    data = _from_events(events if events is not None else read_events(tail=6000), max_jobs=200)
    jobs = data["jobs"]  # más reciente primero
    if job_id and job_id != "latest":
        return next((j for j in jobs if j["id"] == job_id), None)
    return next((j for j in jobs if not str(j.get("name", "")).startswith("reporte")), None)


async def export_job_report(
    job: dict[str, Any],
    *,
    formato: str = "pdf",
    template: str = "default",
    output_dir: Path | None = None,
) -> Path:
    """Genera el archivo del reporte. PDF cae a HTML si no hay motor PDF."""
    from atlas_ai.paths import reports_dir

    rb = build_job_report(job, template=template)
    slug = "".join(c if c.isalnum() else "_" for c in str(job.get("name", "job")).lower())[:40].strip("_") or "job"
    dest = (output_dir or reports_dir()) / f"{datetime.now():%Y%m%d_%H%M%S}_{slug}"
    if formato == "html":
        return await rb.export_html(dest)
    try:
        return await rb.export_pdf(dest)
    except ReportingDependencyError:
        return await rb.export_html(dest)


def generate_job_report(job_id: str | None = None, **kw: Any) -> dict[str, Any]:
    """Versión síncrona (WebUI/CLI): {'ok', 'path', 'formato', 'job'} o {'ok': False, 'error'}."""
    job = find_job(job_id)
    if job is None:
        return {"ok": False, "error": f"no se encontró el job '{job_id or 'latest'}' en el registro de eventos"}
    path = asyncio.run(export_job_report(job, **kw))
    return {"ok": True, "path": str(path), "filename": path.name, "formato": path.suffix.lstrip("."), "job": job["name"]}
