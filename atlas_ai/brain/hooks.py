# ==============================================================================
# SCRIPT_ID: brain_hooks
# DESCRIPTION: Ganchos "fire and forget" para que el cerebro crezca solo cuando
#   ocurre algo aprendible fuera del gateway (instalar un MCP o una skill, convertir
#   un documento). NUNCA lanzan: aprender es un extra, no debe romper la accion
#   principal. Escriben en la capa de escritura segun el modo.
# INPUTS: {"kind": "mcp|skill", "name": "str"}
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
    "learning": [],
    "external": [],
}


def learn_installed(kind: str, name: str, *, source: str = "", description: str = "", body: str = "") -> str | None:
    """Registra un MCP o una skill instalados como nodo del cerebro."""
    with contextlib.suppress(Exception):
        from atlas_ai.brain import get_brain

        node = get_brain().add(
            kind, name, node_id=f"{kind}:{name.lower()}", summary=description or f"{kind} instalado",
            body=body or f"{kind} '{name}' instalado desde {source or 'ruta local'}.",
            tags=[kind, "instalado"], source=source,
        )
        return node["id"]
    return None


def search_memory_sync(query: str, sources: list[str] | None = None, limit: int = 10) -> list[dict[str, Any]]:
    """search_memory sobre el cerebro: mismas fuentes logicas de antes, ahora nodos del grafo."""
    from atlas_ai.brain import get_brain

    brain = get_brain()
    wanted = sources or list(SOURCE_TYPES)
    types: set[str] = set()
    only_learning = False
    for s in wanted:
        if s == "learning":
            only_learning = len(wanted) == 1
            types.update(t for ts in SOURCE_TYPES.values() for t in ts)
        else:
            types.update(SOURCE_TYPES.get(s, []))
    layers = ("learning",) if only_learning else ("learning", "base")
    results = [] if wanted == ["external"] else brain.search(query, layers=layers, limit=limit, types=types or None)
    if "external" in wanted or sources is None:
        from atlas_ai.brain.external import search_external

        results = sorted([*results, *search_external(query, limit=limit)], key=lambda n: -n["score"])[:limit]
    return [
        {"source": n["type"], "layer": n["layer"], "id": n["id"], "path": n["id"], "title": n["title"],
         "snippet": (n.get("summary") or n.get("body", ""))[:200], "score": n["score"]}
        for n in results
    ]
