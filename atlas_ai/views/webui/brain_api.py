# ==============================================================================
# SCRIPT_ID: views_webui_brain_api
# DESCRIPTION: API de la vista "Cerebro" (grafo 3D en tiempo real). Solo lee el
#   cerebro que Atlas esta ENTRENANDO: el de APRENDIZAJE (en produccion) — la
#   capa BASE no se dibuja nunca en produccion (existe y Atlas la consulta, pero
#   no es visible). El gateway y la WebUI son procesos distintos: la vista se
#   actualiza leyendo lo nuevo del JSONL (changes?since=), sin canal push.
# INPUTS: {"since": "int seq", "id": "str nodo", "q": "str busqueda"}
# OUTPUTS: {"json": "grafo compacto, cambios, detalle de nodo, busqueda"}
# DEPENDENCIES: [fastapi, atlas_ai.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from atlas_ai.brain import Brain, GraphStore, get_brain

router = APIRouter(prefix="/api/brain")

MAX_NODES = 4000
_COMPACT = ("id", "type", "title", "summary", "tags", "uses", "created", "updated", "seq", "layer")


def viewed_store(brain: Brain | None = None) -> GraphStore:
    """Capa que se dibuja: la que Atlas esta entrenando (APRENDIZAJE en produccion)."""
    return (brain or get_brain()).write_store


def _compact(node: dict[str, Any]) -> dict[str, Any]:
    out = {k: node.get(k) for k in _COMPACT}
    out["summary"] = (out.get("summary") or "")[:160]
    return out


@router.get("/graph")
async def brain_graph() -> JSONResponse:
    brain = get_brain()
    store = viewed_store(brain)
    nodes = sorted(store.nodes(), key=lambda n: -int(n.get("seq", 0)))[:MAX_NODES]
    ids = {n["id"] for n in nodes}
    edges = [e for e in store.edges() if e["src"] in ids and e["dst"] in ids]
    st = store.stats()
    return JSONResponse({
        "layer": store.layer,
        "mode": brain.mode,
        "seq": store.changes(0)["seq"],
        "stats": st,
        "nodes": [_compact(n) for n in nodes],
        "edges": [{"src": e["src"], "dst": e["dst"], "rel": e["rel"], "weight": e.get("weight", 1)} for e in edges],
    })


@router.get("/changes")
async def brain_changes(since: int = 0) -> JSONResponse:
    store = viewed_store()
    ch = store.changes(int(since))
    return JSONResponse({
        "seq": ch["seq"],
        "nodes": [_compact(n) for n in ch["nodes"][:500]],
        "edges": [{"src": e["src"], "dst": e["dst"], "rel": e["rel"], "weight": e.get("weight", 1)} for e in ch["edges"][:1000]],
        "stats": store.stats(),
    })


@router.get("/node", response_model=None)
async def brain_node(id: str) -> JSONResponse:
    store = viewed_store()
    node = store.get_node(id)
    if node is None:
        return JSONResponse({"error": "nodo no encontrado"}, status_code=404)
    links = [
        {"rel": e["rel"], "dir": "out" if e["src"] == id else "in", "id": e["dst"] if e["src"] == id else e["src"]}
        for e in store.edges() if id in (e["src"], e["dst"])
    ]
    for link in links:
        other = store.get_node(link["id"])
        link["title"] = other["title"] if other else link["id"]
        link["type"] = other["type"] if other else "?"
    return JSONResponse({**{k: node.get(k) for k in (*_COMPACT, "body", "source", "meta")}, "links": links[:60]})


@router.get("/search")
async def brain_search(q: str = "", limit: int = 15) -> JSONResponse:
    if not q.strip():
        return JSONResponse({"results": []})
    res = viewed_store().search(q, limit=min(int(limit), 50))
    return JSONResponse({"results": [{**_compact(n), "score": n["score"]} for n in res]})
