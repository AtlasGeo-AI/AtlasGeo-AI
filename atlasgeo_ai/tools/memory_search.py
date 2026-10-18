# ==============================================================================
# SCRIPT_ID: tools_memory_search
# DESCRIPTION: Busqueda lexica multi-fuente sobre la memoria de AtlasGeo AI (Fase 8.2).
#   Recorre las notas .md de los DOS cerebros (BASE en obsidian/AtlasGeo AI/ y
#   APRENDIZAJE en ~/.atlasgeo/brain_learning/) agrupadas por fuente logica
#   (scripts/logs/memoria/docs/learning), calcula un score lexico simple
#   (ocurrencias de los terminos de la consulta, con bonus en titulo/nombre de
#   archivo) y devuelve los mejores resultados con un snippet de contexto.
#   Complementa (NO reemplaza) knowledge.search_brain(): esa funcion busca
#   dentro de un solo cerebro completo (base/learning/ambos) sin distinguir
#   subcarpetas; esta agrega ranking multi-fuente explicito (elegir
#   scripts/logs/memoria/docs/learning en una sola consulta) con snippet mas
#   largo. Sin LLM ni embeddings: busqueda lexica en caliente sobre archivos
#   de texto, sin indexacion persistente.
# INPUTS: {"query": "str", "sources": "list[str] opcional", "limit": "int"}
# OUTPUTS: {"list[dict]": "source/path/title/snippet/score, orden por score desc"}
# DEPENDENCIES: [re, pathlib, atlasgeo_ai.paths, atlasgeo_ai.tools.knowledge]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# Fuentes logicas soportadas y su carpeta fisica asociada.
SOURCE_KEYS: tuple[str, ...] = ("scripts", "logs", "memoria", "docs", "learning")

_SNIPPET_LEN = 200
_MIN_TOKEN_LEN = 2
_TITLE_BONUS = 5
_FILENAME_BONUS = 2


def _source_dirs(source: str) -> list[Path]:
    """Carpetas fisicas asociadas a una fuente logica de busqueda.

    "scripts"/"logs"/"memoria"/"docs" viven en el cerebro BASE (bóveda
    Obsidian versionada). "learning" vive en el cerebro de APRENDIZAJE
    (~/.atlasgeo/brain_learning/, no versionado, puede no existir todavia).
    """
    from atlasgeo_ai.paths import brain_learning_dir
    from atlasgeo_ai.tools.knowledge import brain_base_dir

    base = brain_base_dir()
    learning = brain_learning_dir()
    mapping: dict[str, list[Path]] = {
        "scripts": [base / "Scripts"],
        "logs": [base / "Logs"],
        "memoria": [base / "Memoria"],
        "docs": [base / "Docs"],
        "learning": [learning / "scripts", learning / "memoria", learning / "docs"],
    }
    return mapping.get(source, [])


def _iter_notes(source: str) -> list[Path]:
    """Notas .md de una fuente (recursivo, excluye indices `_...`).

    Nunca lanza si la carpeta no existe (p. ej. el cerebro de aprendizaje
    todavia no fue inicializado con `ensure_brains()`): simplemente se omite.
    """
    notes: list[Path] = []
    for root in _source_dirs(source):
        if not root.is_dir():
            continue
        for p in root.rglob("*.md"):
            if p.is_file() and not p.name.startswith("_"):
                notes.append(p)
    return notes


def _title_of(path: Path, content: str) -> str:
    """Primer heading Markdown de la nota, o el nombre de archivo si no hay."""
    for line in content.splitlines():
        m = re.match(r"^#{1,6}\s+(.*)$", line)
        if m:
            return m.group(1).strip()
    return path.stem


def _snippet_of(content: str, tokens: list[str]) -> str:
    """Linea/parrafo donde aparece un termino de la consulta, recortado."""
    for line in content.splitlines():
        stripped = line.strip()
        if stripped and any(tok in stripped.lower() for tok in tokens):
            return stripped[:_SNIPPET_LEN] + ("…" if len(stripped) > _SNIPPET_LEN else "")
    text = " ".join(content.split())
    return text[:_SNIPPET_LEN] + ("…" if len(text) > _SNIPPET_LEN else "")


def _score(path: Path, content: str, title: str, tokens: list[str]) -> int:
    content_low = content.lower()
    title_low = title.lower()
    name_low = path.stem.lower()
    score = 0
    for tok in tokens:
        score += content_low.count(tok)
        if tok in title_low:
            score += _TITLE_BONUS
        if tok in name_low:
            score += _FILENAME_BONUS
    return score


async def search_memory(
    query: str,
    sources: list[str] | None = None,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Busca `query` en las notas .md de la memoria de AtlasGeo AI.

    Busqueda lexica determinista (sin LLM/embeddings, sin indice persistente):
    cuenta ocurrencias (normalizadas a minusculas) de los terminos de `query`
    en cada nota, con bonus si aparecen en el titulo (heading `# ...`) o en el
    nombre de archivo. Complementa a `atlasgeo_ai.tools.knowledge.search_brain()`
    (que busca dentro de un cerebro completo: base/learning/ambos, sin
    distinguir subcarpetas) agregando ranking multi-fuente explicito en una
    sola consulta y un snippet de contexto mas largo (~200 chars).

    Args:
        query: texto a buscar.
        sources: subconjunto de {"scripts","logs","memoria","docs","learning"}.
            None (default) busca en todas.
        limit: numero maximo de resultados (los de mayor score).

    Returns:
        Lista de dicts {"source", "path", "title", "snippet", "score"}
        ordenada por score descendente (score > 0 unicamente). Carpetas
        inexistentes (p. ej. el cerebro de aprendizaje nunca inicializado) se
        omiten sin lanzar excepcion.
    """
    tokens = [t for t in re.findall(r"\w+", query.lower()) if len(t) >= _MIN_TOKEN_LEN]
    if not tokens:
        return []

    targets = [s for s in (sources or list(SOURCE_KEYS)) if s in SOURCE_KEYS]

    results: list[dict[str, Any]] = []
    for source in targets:
        for path in _iter_notes(source):
            try:
                content = path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            title = _title_of(path, content)
            score = _score(path, content, title, tokens)
            if score <= 0:
                continue
            results.append({
                "source": source,
                "path": str(path),
                "title": title,
                "snippet": _snippet_of(content, tokens),
                "score": score,
            })

    results.sort(key=lambda r: r["score"], reverse=True)
    return results[:limit]


__all__ = ["search_memory", "SOURCE_KEYS"]
