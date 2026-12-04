# ==============================================================================
# SCRIPT_ID: views_webui_routes_documents
# DESCRIPTION: Subida de documentos (Word/PDF/Excel/PowerPoint/HTML...) SIN workspace:
#   se convierten a Markdown en local con MarkItDown (cero tokens de LLM) y, segun
#   el modo, solo se guardan como .md o entran al cerebro (docs/skill). Sin LLM.
# INPUTS: {"files": "multipart", "modo": "convertir|cerebro", "destino": "auto|docs|skill"}
# OUTPUTS: {"results": "list[dict]"}
# DEPENDENCIES: [fastapi, tools.ingest]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse

router = APIRouter()

MAX_BYTES = 200 * 1024 * 1024   # tope por archivo (criterio practico)


def documents_dir() -> Path:
    from atlasgeo_ai.paths import documents_dir as profile_documents_dir

    return profile_documents_dir()


@router.post("/api/documents/upload")
async def api_documents_upload(
    files: list[UploadFile] = File(...),
    modo: str = Form("cerebro"),
    destino: str = Form("auto"),
    foco: str = Form(""),
) -> JSONResponse:
    """Convierte los archivos subidos a Markdown (local, sin LLM).

    - modo `convertir`: guarda el .md en ~/.atlasgeo/biblioteca/documentos/ y devuelve ruta + vista previa.
    - modo `cerebro`: lo ingiere (docs del cerebro o skill segun `destino`).
    - modo `destilar`: conserva SOLO lo relevante (cifras, requisitos, definiciones, procedimientos;
      `foco` = temas de interes) y lo vuelca al cerebro de APRENDIZAJE."""
    from atlasgeo_ai.tools.distill import distill_file
    from atlasgeo_ai.tools.ingest import IngestError, convert_to_markdown, ingest_file, is_ingestible

    if modo not in ("convertir", "cerebro", "destilar"):
        return JSONResponse({"error": "modo invalido (convertir|cerebro|destilar)"}, status_code=400)
    tmp = Path(tempfile.mkdtemp(prefix="atlasgeo_doc_"))
    results: list[dict[str, Any]] = []
    try:
        for f in files:
            name = Path((f.filename or "documento").replace("\\", "/")).name
            if not is_ingestible(name):
                results.append({"ok": False, "file": name, "error": f"formato '{Path(name).suffix}' no soportado"})
                continue
            dest = tmp / name
            size = 0
            with dest.open("wb") as out:
                while chunk := await f.read(1024 * 1024):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        break
                    out.write(chunk)
            if size > MAX_BYTES:
                results.append({"ok": False, "file": name, "error": "archivo demasiado grande (> 200 MB)"})
                continue
            try:
                if modo == "convertir":
                    r = await asyncio.to_thread(convert_to_markdown, dest, documents_dir())
                elif modo == "destilar":
                    r = await asyncio.to_thread(distill_file, dest, focus=foco)
                else:
                    r = await asyncio.to_thread(ingest_file, dest, destino=destino)
                    r["tokens_aprox"] = int(r.get("caracteres", 0)) // 4
                results.append({"ok": True, **r})
            except IngestError as exc:
                results.append({"ok": False, "file": name, "error": str(exc)})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return JSONResponse({"results": results, "ok": all(r.get("ok") for r in results), "modo": modo})


@router.get("/api/documents")
async def api_documents_list() -> JSONResponse:
    d = documents_dir()
    items = sorted((p for p in d.glob("*.md")), key=lambda p: p.stat().st_mtime, reverse=True) if d.is_dir() else []
    return JSONResponse({"documents": [
        {"filename": p.name, "size": p.stat().st_size, "path": str(p)} for p in items]})


@router.get("/api/documents/{filename}", response_model=None)
async def api_documents_get(filename: str) -> FileResponse | JSONResponse:
    path = documents_dir() / Path(filename).name   # sin componentes de ruta
    if not path.is_file() or path.suffix.lower() != ".md":
        return JSONResponse({"error": "documento no encontrado"}, status_code=404)
    return FileResponse(str(path), media_type="text/markdown; charset=utf-8", filename=path.name,
                        content_disposition_type="inline",
                        headers={"Content-Security-Policy": "sandbox; default-src 'none'"})
