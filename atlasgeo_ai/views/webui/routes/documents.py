# ==============================================================================
# SCRIPT_ID: views_webui_routes_documents
# DESCRIPTION: Subida de documentos (Word/PDF/Excel/PowerPoint/HTML...) SIN workspace:
#   se convierten a Markdown en local con MarkItDown (cero tokens de LLM) y, segun
#   el modo, solo se guardan como .md o entran al cerebro (docs/skill). Sin LLM.
# INPUTS: {"files": "multipart (sueltos o una carpeta)", "modo": "convertir|cerebro|destilar", "destino": "auto|docs|skill", "allow_risky": "bool"}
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


def _safe_relpath(filename: str) -> Path | None:
    """Ruta relativa segura de un archivo subido (de una carpeta conserva sus subcarpetas).

    Se descartan los componentes vacíos, `.`/`..` y los ocultos (`.obsidian`, `.git`, `.trash`): un
    archivo dentro de una carpeta oculta no se sube."""
    parts = [p for p in filename.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or p.startswith(".") for p in parts):
        return None
    return Path(*parts)


async def _save_upload(f: UploadFile, dest: Path) -> bool:
    """Copia el archivo subido a `dest` por bloques; False si supera MAX_BYTES (se borra lo copiado)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    size = 0
    with dest.open("wb") as out:
        while chunk := await f.read(1024 * 1024):
            size += len(chunk)
            if size > MAX_BYTES:
                break
            out.write(chunk)
    if size > MAX_BYTES:
        dest.unlink(missing_ok=True)
        return False
    return True


@router.post("/api/documents/upload")
async def api_documents_upload(
    files: list[UploadFile] = File(...),
    modo: str = Form("cerebro"),
    destino: str = Form("auto"),
    foco: str = Form(""),
    allow_risky: bool = Form(False),
) -> JSONResponse:
    """Convierte los archivos subidos (sueltos o una carpeta entera) a Markdown, local y sin LLM.

    - modo `convertir`: guarda el .md en ~/.atlasgeo/biblioteca/documentos/ y devuelve ruta + vista previa.
    - modo `cerebro`: lo ingiere (docs del cerebro o skill segun `destino`); los [[enlaces]] entre los
      documentos de la tanda quedan como conexiones del cerebro.
    - modo `destilar`: conserva SOLO lo relevante (cifras, requisitos, definiciones, procedimientos;
      `foco` = temas de interes) y lo vuelca al cerebro de APRENDIZAJE.
    Todo texto pasa por la revisión de prompt-injection; `allow_risky` lo decide el usuario en la WebUI."""
    from atlasgeo_ai.tools.distill import distill_file
    from atlasgeo_ai.tools.ingest import IngestError, convert_to_markdown, ingest_many, is_ingestible, unique_names

    if modo not in ("convertir", "cerebro", "destilar"):
        return JSONResponse({"error": "modo invalido (convertir|cerebro|destilar)"}, status_code=400)
    tmp = Path(tempfile.mkdtemp(prefix="atlasgeo_doc_"))
    results: list[dict[str, Any]] = []
    saved: list[Path] = []
    try:
        for f in files:
            rel = _safe_relpath(f.filename or "documento")
            if rel is None:
                results.append({"ok": False, "file": f.filename or "", "error": "ruta no válida o dentro de una carpeta oculta"})
                continue
            if not is_ingestible(rel):
                results.append({"ok": False, "file": rel.as_posix(), "error": f"formato '{rel.suffix}' no soportado"})
                continue
            if not await _save_upload(f, tmp / rel):
                results.append({"ok": False, "file": rel.as_posix(), "error": "archivo demasiado grande (> 200 MB)"})
                continue
            saved.append(tmp / rel)

        if modo == "cerebro":
            ingested = await asyncio.to_thread(ingest_many, saved, destino=destino, allow_risky=allow_risky)
            for r in ingested:
                r["tokens_aprox"] = int(r.get("caracteres", 0)) // 4
            results.extend(ingested)
        else:
            for path, name in zip(saved, unique_names(saved)):
                try:
                    if modo == "convertir":
                        r = await asyncio.to_thread(convert_to_markdown, path, documents_dir(), name=name,
                                                    allow_risky=allow_risky)
                    else:
                        r = await asyncio.to_thread(distill_file, path, focus=foco, allow_risky=allow_risky)
                    results.append({"ok": True, **r})
                except IngestError as exc:
                    results.append({"ok": False, "file": path.name, "error": str(exc),
                                    "revision_lines": exc.revision_lines})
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
