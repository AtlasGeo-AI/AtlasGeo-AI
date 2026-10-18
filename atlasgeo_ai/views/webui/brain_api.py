# ==============================================================================
# SCRIPT_ID: views_webui_brain_api
# DESCRIPTION: API de la vista "Cerebro" (grafo 3D en tiempo real). Solo lee el
#   cerebro segun el modo: en DESARROLLO se ven la capa BASE y la de APRENDIZAJE;
#   en PRODUCCION solo la de APRENDIZAJE (la BASE existe y AtlasGeo la consulta,
#   pero no se dibuja). El gateway y la WebUI son procesos distintos: la vista se
#   actualiza leyendo lo nuevo del JSONL (changes?since=), sin canal push.
# INPUTS: {"since": "int seq", "id": "str nodo", "q": "str busqueda"}
# OUTPUTS: {"json": "grafo compacto, cambios, detalle de nodo, busqueda"}
# DEPENDENCIES: [fastapi, atlasgeo_ai.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlasgeo_ai.brain import Brain, GraphStore, get_brain

router = APIRouter(prefix="/api/brain")

MAX_NODES = 4000
_COMPACT = ("id", "type", "title", "summary", "tags", "uses", "created", "updated", "seq", "layer")


def viewed_stores(brain: Brain | None = None) -> list[GraphStore]:
    """Capas que se dibujan: el aprendizaje y, si el BASE es escribible (checkout del código), también la BASE."""
    b = brain or get_brain()
    return [b.base, b.learning] if b.base.writable else [b.learning]


def viewed_store(brain: Brain | None = None) -> GraphStore:
    """Capa donde AtlasGeo escribe ahora (compatibilidad con quien pide una sola)."""
    return (brain or get_brain()).write_store


def _merged_nodes(stores: list[GraphStore]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for store in stores:                       # el aprendizaje va al final y prevalece ante ids repetidos
        for n in store.nodes():
            out[n["id"]] = {**n, "layer": store.layer}
    return out


def _merged_stats(stores: list[GraphStore]) -> dict[str, Any]:
    per = {s.layer: s.stats() for s in stores}
    return {"nodes": sum(v["nodes"] for v in per.values()), "edges": sum(v["edges"] for v in per.values()),
            "layers": {k: v["nodes"] for k, v in per.items()}}


def _compact(node: dict[str, Any]) -> dict[str, Any]:
    out = {k: node.get(k) for k in _COMPACT}
    out["summary"] = (out.get("summary") or "")[:160]
    return out


@router.get("/graph")
async def brain_graph() -> JSONResponse:
    brain = get_brain()
    stores = viewed_stores(brain)
    nodes = sorted(_merged_nodes(stores).values(), key=lambda n: -int(n.get("seq") or 0))[:MAX_NODES]
    ids = {n["id"] for n in nodes}
    seen: set[tuple[str, str, str]] = set()
    edges = []
    for store in stores:
        for e in store.edges():
            k = (e["src"], e["dst"], e["rel"])
            if e["src"] in ids and e["dst"] in ids and k not in seen:
                seen.add(k)
                edges.append(e)
    return JSONResponse({
        "layer": "+".join(s.layer for s in stores),
        "base_writable": brain.base.writable,
        "seq": max(s.changes(0)["seq"] for s in stores),
        "stats": _merged_stats(stores),
        "nodes": [_compact(n) for n in nodes],
        "edges": [{"src": e["src"], "dst": e["dst"], "rel": e["rel"], "weight": e.get("weight", 1)} for e in edges],
    })


@router.get("/changes")
async def brain_changes(since: int = 0) -> JSONResponse:
    stores = viewed_stores()
    seq, nodes, edges = 0, [], []
    for store in stores:
        ch = store.changes(int(since))
        seq = max(seq, ch["seq"])
        nodes += [{**n, "layer": store.layer} for n in ch["nodes"]]
        edges += ch["edges"]
    return JSONResponse({
        "seq": seq,
        "nodes": [_compact(n) for n in nodes[:500]],
        "edges": [{"src": e["src"], "dst": e["dst"], "rel": e["rel"], "weight": e.get("weight", 1)} for e in edges[:1000]],
        "stats": _merged_stats(stores),
    })


@router.get("/node", response_model=None)
async def brain_node(id: str) -> JSONResponse:
    stores = viewed_stores()
    merged = _merged_nodes(stores)
    node = merged.get(id)
    if node is None:
        return JSONResponse({"error": "nodo no encontrado"}, status_code=404)
    links = [
        {"rel": e["rel"], "dir": "out" if e["src"] == id else "in", "id": e["dst"] if e["src"] == id else e["src"]}
        for store in stores for e in store.edges() if id in (e["src"], e["dst"])
    ]
    for link in links:
        other = merged.get(link["id"])
        link["title"] = other["title"] if other else link["id"]
        link["type"] = other["type"] if other else "?"
    return JSONResponse({**{k: node.get(k) for k in (*_COMPACT, "body", "source", "meta")}, "links": links[:60]})


@router.get("/search")
async def brain_search(q: str = "", limit: int = 15) -> JSONResponse:
    if not q.strip():
        return JSONResponse({"results": []})
    res = []
    for store in viewed_stores():
        res += [{**n, "layer": store.layer} for n in store.search(q, limit=min(int(limit), 50))]
    res.sort(key=lambda n: -n["score"])
    return JSONResponse({"results": [{**_compact(n), "score": n["score"]} for n in res[:min(int(limit), 50)]]})
