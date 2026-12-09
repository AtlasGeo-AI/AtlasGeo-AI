# ==============================================================================
# SCRIPT_ID: brain_hooks
# DESCRIPTION: Ganchos "fire and forget" para que el cerebro crezca solo cuando
#   ocurre algo aprendible fuera del gateway (instalar una skill, convertir
#   un documento). NUNCA lanzan: aprender es un extra, no debe romper la accion
#   principal. Escriben en la capa de escritura segun el modo.
# INPUTS: {"kind": "skill", "name": "str"}
# OUTPUTS: {"str|None": "id del nodo creado"}
# DEPENDENCIES: [brain.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import contextlib
from typing import Any

# Fuentes logicas de search_memory -> tipos de nodo (compatibilidad con la API anterior).
SOURCE_TYPES: dict[str, list[str]] = {
    "scripts": ["script"],
    "logs": ["job", "report"],
    "memoria": ["lesson", "error", "note", "concept"],
    "docs": ["doc", "note"],
    "skills": ["skill"],
    # "learning" NO es una familia de tipos sino un selector de origen:
    #   learning -> restringe la busqueda a la capa APRENDIZAJE (sin BASE); sin otras fuentes, todos los tipos.
    "learning": [
        "script",
        "job",
        "report",
        "lesson",
        "error",
        "note",
        "concept",
        "doc",
        "skill",
    ],
}
# Fuentes que se consultan cuando `sources` no se indica: sin los trabajos (`logs`), que son historial y taparian a
# las lecciones; se piden con sources=['logs'].
DEFAULT_SOURCES = ("scripts", "memoria", "docs", "skills")
_ORIGIN_SOURCES = ("learning",)
HISTORY_TYPES = frozenset(SOURCE_TYPES["logs"])


def default_search_types() -> list[str]:
    """Tipos de nodo de una busqueda sin tipos pedidos: todos menos el historial de trabajos."""
    from atlasgeo_ai.brain.store import NODE_TYPES

    return [t for t in NODE_TYPES if t not in HISTORY_TYPES]


def learn_installed(
    kind: str, name: str, *, source: str = "", description: str = "", body: str = ""
) -> str | None:
    """Registra una skill instalada como nodo del cerebro."""
    with contextlib.suppress(Exception):
        from atlasgeo_ai.brain import get_brain
        from atlasgeo_ai.brain.store import slugify

        # MISMO slugify que skill_kb/learn_script: "my-skill" y "my_skill" no deben ser dos nodos.
        node = get_brain().add(
            kind,
            name,
            node_id=f"{kind}:{slugify(name)}",
            summary=description or f"{kind} instalado",
            body=body or f"{kind} '{name}' instalado desde {source or 'ruta local'}.",
            tags=[kind, "instalado"],
            source=source,
        )
        return node["id"]
    return None


def forget_installed(kind: str, name: str) -> bool:
    """Borra del cerebro de APRENDIZAJE el nodo que creó `learn_installed` (el BASE no se toca)."""
    with contextlib.suppress(Exception):
        from atlasgeo_ai.brain import get_brain
        from atlasgeo_ai.brain.store import slugify

        return get_brain().layer("learning").delete_node(f"{kind}:{slugify(name)}")
    return False


def search_memory_sync(
    query: str, sources: list[str] | None = None, limit: int = 10
) -> list[dict[str, Any]]:
    """search_memory sobre el cerebro: mismas fuentes logicas de antes, ahora nodos del grafo.

    `sources=None` busca en las familias de `DEFAULT_SOURCES` (capas BASE + APRENDIZAJE, SIN notas
    externas). Una fuente desconocida lanza `ValueError` (antes se ignoraba y buscaba en todo).
    """
    from atlasgeo_ai.brain import get_brain

    wanted = list(sources) if sources else list(DEFAULT_SOURCES)
    unknown = [s for s in wanted if s not in SOURCE_TYPES]
    if unknown:
        raise ValueError(
            f"fuentes desconocidas: {', '.join(map(str, unknown))} (validas: {', '.join(SOURCE_TYPES)})"
        )
    type_sources = [s for s in wanted if s not in _ORIGIN_SOURCES]
    types = {t for s in type_sources for t in SOURCE_TYPES[s]} or set(
        default_search_types()
    )
    layers = ("learning",) if "learning" in wanted else ("learning", "base")
    results: list[dict[str, Any]] = []
    if type_sources or "learning" in wanted:
        results = get_brain().search(query, layers=layers, limit=limit, types=types)
    return [
        {
            "source": n["type"],
            "layer": n["layer"],
            "id": n["id"],
            "path": n["id"],
            "title": n["title"],
            "snippet": (n.get("summary") or n.get("body", ""))[:200],
            "score": n["score"],
        }
        for n in results
    ]
