# ==============================================================================
# SCRIPT_ID: brain_importer
# DESCRIPTION: Migra notas Markdown (p. ej. una boveda de Obsidian) al cerebro
#   propio. Cada .md pasa a ser un nodo (tipo segun la carpeta: Memoria ->
#   leccion, Scripts -> script, Docs -> doc, Logs -> job), las etiquetas y el
#   front matter se conservan y los [[wikilinks]] se convierten en aristas
#   `related`. errores_frecuentes.md se parte en un nodo `error` por entrada
#   fechada. Idempotente (ids estables por titulo): se puede repetir sin duplicar.
#   Es el camino para que el conocimiento previo del desarrollador viva en el
#   cerebro BASE sin depender de Obsidian.
# INPUTS: {"root": "carpeta con .md", "layer": "base|learning"}
# OUTPUTS: {"dict": "nodos y aristas importados por tipo"}
# DEPENDENCIES: [re, brain.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain.brain import Brain
from atlasgeo_ai.brain.store import slugify

_FOLDER_TYPES = {"memoria": "lesson", "scripts": "script", "docs": "doc", "logs": "job"}
WIKILINK = re.compile(r"\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]")
_FRONT = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
MAX_FILE = 400_000
MAX_FILES = 20_000         # tope de archivos por importacion (carpeta enorme o con bucles)
# Carpetas de primer nivel que NO se importan por defecto (bitacoras de ejecucion del desarrollador).
# Ademas se ignora toda carpeta o archivo oculto (.obsidian, .git, .trash...) y los que empiezan con "_".
_SKIP_FOLDERS = {"logs"}


def front_matter(text: str) -> tuple[dict[str, str], str]:
    """Cabecera `---` simple (clave: valor) y el cuerpo sin ella; sin cabecera devuelve ({}, texto)."""
    m = _FRONT.match(text)
    if not m:
        return {}, text
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    return meta, text[m.end():]


def _title(path: Path, meta: dict[str, str], body: str) -> str:
    if meta.get("tarea"):
        return meta["tarea"]
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return path.stem.replace("_", " ")


def _split_errores(text: str) -> list[tuple[str, str]]:
    """errores_frecuentes.md -> [(titulo, cuerpo)] por cada entrada '**AAAA-MM-DD — titulo.**'."""
    marks = list(re.finditer(r"^\*\*(\d{4}-\d{2}-\d{2}) — (.+?)\*\*", text, re.MULTILINE))
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        out.append((f"{m.group(2).strip().rstrip('.')} ({m.group(1)})", text[m.end():end].strip()))
    return out


def import_markdown(
    root: str | Path, *, layer: str = "learning", brain: Brain | None = None,
    include: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Importa los .md de `root` al cerebro de APRENDIZAJE.

    Por defecto entra TODA la boveda (cualquier carpeta del usuario) salvo carpetas ocultas y `Logs`;
    `include` permite limitar a ciertas carpetas de primer nivel (ej. ("Memoria", "Docs")).
    Las notas del usuario nunca van al BASE: crea lecciones, scripts y errores, que el BASE no admite
    (los documentos del desarrollador entran al BASE con `atlasgeo ingest --base`).
    """
    if layer != "learning":
        return {"error": "las notas solo se importan al cerebro de aprendizaje (el BASE solo guarda skills y "
                         "documentos: usa `atlasgeo ingest --base <archivo>`)"}
    brain = brain or Brain()
    store = brain.layer(layer)
    if not store.writable:
        return {"error": f"la capa '{layer}' es de solo lectura (el BASE solo se escribe desde un checkout del código)"}
    root = Path(root).expanduser()
    if not root.is_dir():
        return {"error": f"no existe la carpeta: {root}"}

    wanted = {i.lower() for i in include} if include else None
    by_key: dict[str, str] = {}
    pending_links: list[tuple[str, str]] = []
    counts: dict[str, int] = {}

    def _put(ntype: str, title: str, body: str, tags: list[str], source: str) -> dict[str, Any]:
        summary = next((ln.strip() for ln in body.splitlines() if ln.strip() and not ln.startswith(("#", ">", "-", "|"))), "")
        node = store.upsert_node(type=ntype, title=title, body=body, summary=summary[:300], tags=tags, source=source)
        counts[ntype] = counts.get(ntype, 0) + 1
        return node

    root_real = root.resolve()
    seen = 0
    for path in sorted(root.rglob("*.md")):
        rel = path.relative_to(root)
        parts = [p.lower() for p in rel.parts]
        if path.name.startswith("_") or any(p.startswith(".") for p in parts):
            continue
        folder = parts[0] if len(parts) > 1 else ""
        if folder and (folder in _SKIP_FOLDERS if wanted is None else folder not in wanted):
            continue
        try:
            # Un enlace simbolico que apunta FUERA de la carpeta no se sigue (exfiltraria archivos ajenos
            # al cerebro); un enlace roto o ilegible se omite en vez de abortar toda la importacion.
            path.resolve(strict=True).relative_to(root_real)
            if not path.is_file() or path.stat().st_size > MAX_FILE:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except (OSError, ValueError, RuntimeError):
            continue
        seen += 1
        if seen > MAX_FILES:
            break
        meta, body = front_matter(text)
        tags = [t.strip() for t in re.split(r"[,\[\]]", meta.get("tags", "")) if t.strip()]
        ntype = _FOLDER_TYPES.get(folder, "note")

        if path.stem == "errores_frecuentes":
            for title, entry_body in _split_errores(body):
                node = _put("error", title, entry_body, ["error", "errores_frecuentes"], str(rel))
                by_key[slugify(title)] = node["id"]
            continue

        title = _title(path, meta, body)
        node = _put(ntype, title, body, tags, str(rel))
        by_key[slugify(title)] = node["id"]
        by_key[slugify(path.stem)] = node["id"]
        for target in WIKILINK.findall(body):
            pending_links.append((node["id"], target.strip()))

    edges = 0
    for src, target in pending_links:
        dst = by_key.get(slugify(target.split("/")[-1]))
        if dst and dst != src:
            store.add_edge(src, dst, "related", accumulate=False)
            edges += 1
    return {"layer": layer, "nodos": sum(counts.values()), "por_tipo": counts, "aristas": edges}
