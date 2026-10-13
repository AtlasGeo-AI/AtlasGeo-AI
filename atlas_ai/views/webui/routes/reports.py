# ==============================================================================
# SCRIPT_ID: views_webui_routes_reports
# DESCRIPTION: Listado y descarga de reportes generados (extraido de views/webui/server.py; mismo comportamiento).
# INPUTS: {"request": "HTTP"}
# OUTPUTS: {"response": "JSON/archivo"}
# DEPENDENCIES: [fastapi]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse


router = APIRouter()


@router.get("/api/reports")
async def api_reports() -> JSONResponse:
    from atlas_ai.paths import reports_dir

    d = reports_dir()
    if not d.exists():
        return JSONResponse({"reports": []})
    items = sorted(
        (p for p in d.iterdir() if p.is_file() and p.suffix.lower() in (".pdf", ".html")),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    return JSONResponse({
        "reports": [
            {"filename": p.name, "size": p.stat().st_size, "modified": p.stat().st_mtime}
            for p in items
        ]
    })


@router.get("/api/reports/{filename}", response_model=None)
async def api_report_download(filename: str, inline: int = 0) -> FileResponse | JSONResponse:
    from atlas_ai.paths import reports_dir

    safe_name = Path(filename).name  # descarta cualquier componente de ruta (path traversal)
    path = reports_dir() / safe_name
    if not path.is_file():
        return JSONResponse({"error": "reporte no encontrado"}, status_code=404)
    media_type = "application/pdf" if path.suffix.lower() == ".pdf" else "text/html"
    from atlas_ai.views.webui.security import CSP_REPORT

    # HTML inline: sandbox + sin red ni scripts (un reporte con <script> no debe ejecutarse en el origen de la WebUI).
    return FileResponse(
        str(path), media_type=media_type, filename=safe_name,
        content_disposition_type="inline" if inline else "attachment",
        headers={"Content-Security-Policy": CSP_REPORT},
    )


@router.post("/api/reports/job")
async def api_report_from_job(payload: dict[str, Any]) -> JSONResponse:
    """Genera el reporte profesional automático de un job (sin LLM)."""
    from atlas_ai.reporting.job_report import generate_job_report

    formato = payload.get("formato", "pdf")
    if formato not in ("pdf", "html"):
        return JSONResponse({"error": "formato inválido (pdf|html)"}, status_code=400)
    res = await asyncio.to_thread(
        generate_job_report, payload.get("job_id"),
        formato=formato, template=payload.get("template", "default"),
    )
    return JSONResponse(res, status_code=200 if res.get("ok") else 404)
