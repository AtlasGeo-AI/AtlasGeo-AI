"""Cerebro y conocimiento: buscar lo reutilizable, skills, linaje, documentos y lecturas del grafo."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.knowledge_service import KnowledgeService
from atlasgeo_ai.gateway import lazy_catalog
from atlasgeo_ai.gateway.local_tools.common import _error, _json
from atlasgeo_ai.workspaces import workspace

BRAIN_REUSE_NOTE = ("Ya existe en el cerebro: ejecutalo de frente con `ejecutar`, pasando solo sus `entradas` (rutas, "
                    "fechas, area, umbrales...). No busques en el catalogo ni escribas otro.")
NOT_IN_BRAIN_NOTE = ("No existe en el cerebro. Busca con la herramienta nativa de su programa (matches); si tampoco hay, "
                     "escribelo y, si se va a repetir, guardalo con validate_script(save=true): quedara en el cerebro.")
SIMILAR_NOTE = ("Parecidas, no exactas: usa una solo si de verdad hace lo que pide la tarea (revisa `que_hace`); su "
                "ficha completa con leer_nota_cerebro.")
OTHER_PROGRAM_NOTE = ("No existe en {programa}, pero si en otro programa: usala alli o tomala como base para escribir la "
                      "de {programa} (no la escribas desde cero).")
NO_MATCH_NOTE = ("Nada en el cerebro ni en el catalogo se parece lo suficiente: busca con la herramienta nativa del "
                 "programa (search_geoprocessing_tools, search_arcpy_tools...); si no existe, escribelo y validalo con "
                 "validate_script(save=true).")
NATIVE_NOTE = ("Algoritmos nativos que ya usaste: si uno hace la tarea, ejecutalo con `ejecutar` sin buscarlo en su "
               "programa.")
NATIVE_TOOL_NOTE = ("Lo usas seguido: si siempre es con los mismos parametros, ofrece al usuario guardarlo como tool de "
                    "su caja AtlasGeo-AI.")
GEE_TOOLS_NOTE = ("Si lo escribes en Earth Engine (JavaScript), importa estas tools con su `importar` en vez de "
                  "reescribir mascara, busqueda o mosaico.")
_GEE_HINTS = ("gee earth engine sentinel landsat modis viirs satelite satelital ndvi ndwi mndwi nbr dnbr ndmi evi savi "
              "ndbi ndsi")


def _is_gee_task(query: str) -> bool:
    """La tarea es de imagenes satelitales (sensor o indice): se comparan las palabras ya normalizadas, igual que la
    consulta (el normalizador recorta 'sentinel' a 'senti')."""
    from atlasgeo_ai.core.text import search_tokens

    hints = search_tokens(_GEE_HINTS)
    return any(t.startswith(h) for t in search_tokens(query) for h in hints)


def _brain_candidates(query: str, programa: str | None) -> dict[str, Any]:
    """Lo del cerebro para la tarea (reutilizar y parecidas; si se pidio un programa y no esta en el, la de otro
    programa que la resuelve). Nunca rompe: sin cerebro, find_tool_for_task sigue con el catalogo."""
    try:
        found = references.candidates(query, server=programa)
        if programa and found["reutilizar"] is None:
            elsewhere = references.lookup(query)
            if elsewhere is not None and elsewhere["server"] != programa:
                found["en_otro_programa"] = elsewhere
        return found
    except Exception:  # noqa: BLE001 - el cerebro es una ayuda
        return {"reutilizar": None, "parecidas": []}


# Catalogo nativo (tareas genericas: buffer, reproyectar...): basta la mitad de las palabras (y dos, como en el
# cerebro, si la tarea tiene mas de una), y solo lo que queda cerca de la mejor, para que no entren tools ajenas.
CATALOG_MIN_COVERAGE = 0.5
CATALOG_MARGIN = 0.25


def _catalog_matches(query: str, programa: str | None, limit: int) -> list[dict[str, Any]]:
    """Tareas del catalogo que se parecen a la consulta (cubren CATALOG_MIN_COVERAGE de las palabras que la definen,
    al menos MIN_MATCHED, y quedan a menos de CATALOG_MARGIN de la mejor), cada una con su `relacion`."""
    from atlasgeo_ai.tools.capabilities import entry_text, find_tool_for_task

    wanted = references.wanted_tokens(query)
    if not wanted:
        return []
    need = min(references.MIN_MATCHED, len(wanted))
    shares: dict[int, float] = {}

    def accept(entry: dict[str, Any]) -> bool:
        if programa and entry.get("mcp") != programa:
            return False
        share, matched = references.coverage(wanted, entry_text(entry))
        shares[id(entry)] = share
        return share >= CATALOG_MIN_COVERAGE and matched >= need

    matches = find_tool_for_task(query, limit=limit, accept=accept)
    best = max((shares[id(m)] for m in matches), default=0.0)
    return [{**m, "relacion": f"{round(shares[id(m)] * 100)}%"} for m in matches
            if shares[id(m)] >= best - CATALOG_MARGIN]


def _brain_natives(term: str, programa: str | None) -> list[dict[str, Any]]:
    """Nativos del cerebro que encajan con el termino (en ingles); los que se usan seguido llevan la sugerencia de
    guardarlos como tool. Nunca rompe."""
    try:
        found = references.natives(term, server=programa)
    except Exception:  # noqa: BLE001 - el cerebro es una ayuda
        return []
    return [{**item, "sugerencia": NATIVE_TOOL_NOTE} if item.pop("frecuente") else item for item in found]


def _gee_import_tools(query: str) -> list[dict[str, Any]]:
    try:
        from atlasgeo_ai.tools import gee_brain

        return gee_brain.import_tools(query)
    except Exception:  # noqa: BLE001
        return []


async def _handle_find_tool(args: dict[str, Any], router=None) -> dict[str, Any]:
    query = args["query"]
    programa = (args.get("programa") or "").strip().lower() or None
    found = _brain_candidates(query, programa)
    similar = {"accion": SIMILAR_NOTE, "items": found["parecidas"]} if found["parecidas"] else None
    if found["reutilizar"] is not None:
        # Paso 1, el cerebro: ya existe lo que resuelve la tarea; sin catalogo ni esquemas que lo tapen.
        payload = {"query": query, "reutilizar": {**found["reutilizar"], "accion": BRAIN_REUSE_NOTE}}
        if similar:
            payload["parecidas"] = similar
        return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}
    # Paso 2, la busqueda nativa de cada programa (catalogo); paso 3, escribirlo.
    matches = _catalog_matches(query, programa, int(args.get("limit", 5)))
    if router is not None:
        # El catalogo estatico dice que tool RESUELVE la tarea; aqui se comprueba que su servidor este CARGADO ahora
        # (antes se anunciaban como available tools de servidores que no arrancaron, y el LLM las buscaba en vano).
        loaded = set(getattr(router, "routes", {}))
        for m in matches:
            name = m.get("tool") or ""
            if not name:
                continue
            if name in loaded:
                m["status"] = "available"
            else:
                m["status"] = "unavailable"
                m["hint"] = (
                    (m.get("hint") or "").strip()
                    + " | NO CARGADA: su servidor no esta activo en el gateway ahora; no la llames (atlas_servers dice cuales lo estan)."
                ).strip(" |")
        # Sin esquemas en la respuesta: el LLM pide el de la tool que vaya a usar.
        for m in matches:
            if m.get("status") == "available" and lazy_catalog.is_lazy():
                m["call"] = "directo" if m["tool"] in lazy_catalog.VISIBLE_IN_LAZY else "atlas_call(name, arguments)"
                m["schema"] = f"atlas_describe(name='{m['tool']}') si la vas a usar"
    payload: dict[str, Any] = {"query": query, "cerebro": NOT_IN_BRAIN_NOTE}
    native = _brain_natives(args["nativo"], programa) if (args.get("nativo") or "").strip() else []
    if native:
        payload["nativos"] = {"accion": NATIVE_NOTE, "items": native}
    if found.get("en_otro_programa"):
        payload["en_otro_programa"] = {**found["en_otro_programa"],
                                       "accion": OTHER_PROGRAM_NOTE.format(programa=programa)}
    if similar:
        payload["parecidas"] = similar
    payload["matches"] = matches
    gee_tools = _gee_import_tools(query) if (matches and matches[0].get("mcp") == "gee") or _is_gee_task(query) else []
    if gee_tools:
        # Lo que se escriba en Earth Engine debe importar estas tools (ruta exacta), no reescribirlas.
        payload["tools_gee"] = {"accion": GEE_TOOLS_NOTE, "tools": gee_tools}
    if not matches:
        if not similar and not found.get("en_otro_programa") and not native:
            payload["note"] = NO_MATCH_NOTE
    elif all(m["status"] == "unavailable" for m in matches):
        payload["note"] = "La tool que resuelve esto existe pero su servidor NO esta cargado: dilo al usuario (no programes lo que ya existe)."
    elif all(m["status"] in ("gap", "unavailable") for m in matches):
        payload["note"] = "Ninguna tool cubre esto todavía (gap): escribe el script, valídalo con validate_script(save=true) y quedará registrado."
    elif matches[0]["status"] == "gap":
        payload["note"] = (
            "La coincidencia mas cercana es un gap (no hay tool para esa tarea exacta); las demas son parecidas: usalas solo "
            "si encajan; si no, escribe el script y valídalo con validate_script(save=true)."
        )
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_learning_stats(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools.script_registry import learning_stats

    return {"isError": False, "content": [{"type": "text", "text": json.dumps(learning_stats(), indent=2, ensure_ascii=False)}]}


async def _handle_list_skills(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import skills

    return _json(skills.list_all())


async def _handle_read_skill(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import skills

    result = skills.read(args.get("skill_path", ""))
    return _error(result["error"]) if "error" in result else _json(result)


def _rescan_focus_workspace_sync() -> str:
    """Reescanea el workspace en foco para que el catalogo refleje los archivos que dejo la tarea.

    Best-effort: cualquier fallo (sin workspace, carpeta ausente...) se informa en una linea y NUNCA hace fallar a
    ``log_execution``. Devuelve '' si no hay nada que reescanear."""
    try:
        from atlasgeo_ai.tools import resources

        name = workspace.focus_workspace()
        if not name:
            return ""
        rep = resources.rescan_workspace(name)
        if rep.get("estado") == "no_registrado":
            return ""
        return f"Workspace '{name}' reescaneado: {rep.get('counts', {})}"
    except Exception as exc:  # noqa: BLE001 - el reescaneo es un extra, no puede romper el registro
        return f"(No se pudo reescanear el workspace: {exc})"


async def _handle_log_execution(knowledge: KnowledgeService, args: dict[str, Any]) -> dict[str, Any]:
    try:
        note = knowledge.log_execution(
            task=args["task"],
            status=args.get("status", "ok"),
            summary=args["summary"],
            sources=args.get("sources"),
            params=args.get("params"),
            script=args.get("script"),
            duration_seconds=args.get("duration_seconds"),
            tags=args.get("tags"),
            memory_note=args.get("memory_note"),
            script_id=args.get("script_id"),
            server=args.get("server"),
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] log_execution falló: {exc}")
    text = (
        f"Linaje registrado (REGLA 3.1). Cerebro: {note or 'sin leccion ni error'}."
    )
    # log_execution es lo ULTIMO de cada tarea: aqui se reescanea el workspace para que el catalogo vea lo generado.
    rescan = await asyncio.to_thread(_rescan_focus_workspace_sync)
    if rescan:
        text += f"\n{rescan}"
    return {"isError": False, "content": [{"type": "text", "text": text}]}


async def _handle_ingest_document(knowledge: KnowledgeService, args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools.ingest import IngestError, ingest_file

    try:
        report = await asyncio.to_thread(
            ingest_file,
            args["file_path"],
            destino=args.get("destino", "auto"),
            name=args.get("doc_name"),
            knowledge=knowledge,
        )
    except IngestError as exc:
        return _error(f"[gateway] ingest_document falló: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] ingest_document falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}


async def _handle_distill_document(args: dict[str, Any]) -> dict[str, Any]:
    """Convierte (MarkItDown, local) y se queda solo con lo relevante; por defecto NO guarda (lo revisa el LLM)."""
    from atlasgeo_ai.tools.distill import distill_file
    from atlasgeo_ai.tools.ingest import IngestError

    try:
        res = await asyncio.to_thread(
            distill_file, args["file_path"], focus=str(args.get("focus", "")),
            max_chars=args.get("max_chars"), save=bool(args.get("save", False)),
        )
    except IngestError as exc:
        return _error(f"[gateway] distill_document falló: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] distill_document falló: {exc}")
    res.pop("preview", None)
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}]}


async def _handle_save_to_brain(args: dict[str, Any]) -> dict[str, Any]:
    """Guarda conocimiento curado en el cerebro de APRENDIZAJE (nunca en BASE)."""
    from atlasgeo_ai.brain import get_brain

    title, body = str(args.get("title", "")).strip(), str(args.get("body", "")).strip()
    if not title or not body:
        return _error("[gateway] save_to_brain requiere 'title' y 'body'")
    ntype = str(args.get("type", "note"))
    if ntype not in ("note", "lesson", "doc", "concept"):
        return _error("[gateway] save_to_brain: type debe ser note|lesson|doc|concept")
    brain = get_brain()
    node = brain.add(ntype, title, layer="learning", body=body, summary=body.splitlines()[0][:300],
                     tags=[str(t) for t in args.get("tags") or []], source=str(args.get("source", "")))
    linked = []
    for rid in args.get("related") or []:
        for layer in ("learning", "base"):
            if brain.layer(layer).get_node(str(rid)) is not None:
                brain.link(node["id"], str(rid), "related", layer="learning")
                linked.append(str(rid))
                break
    out = {"id": node["id"], "layer": "learning", "related": linked}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}]}


async def _handle_read_memory(knowledge, args: dict[str, Any]) -> dict[str, Any]:
    """Lo último que AtlasGeo aprendió (lecciones, ejecuciones, scripts) desde el cerebro."""
    result = knowledge.read_recent(int(args.get("limit", 10)))
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}]}


async def _handle_memory_search(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.brain.hooks import search_memory_sync

    try:
        results = await asyncio.to_thread(
            search_memory_sync, args["query"], args.get("sources"), int(args.get("limit", 10))
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] search_memory falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(results, indent=2, ensure_ascii=False)}]}


def _brain_layers(choice: str) -> tuple[str, ...]:
    return {"base": ("base",), "learning": ("learning",)}.get(choice, ("learning", "base"))


# Lo reutilizable pesa mas que la bitacora: un job repite las palabras del script que lo produjo y lo tapaba.
REUSABLE_TYPES = frozenset({"script", "tool", "workflow"})
REUSABLE_BOOST = 2.0


async def _handle_brain_search(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.brain import get_brain
    from atlasgeo_ai.brain.hooks import default_search_types

    limit = int(args.get("limit", 10))
    try:                                    # sin `tipos`, los trabajos (job) no entran: se piden con tipos=['job']
        found = get_brain().search(args["query"], layers=_brain_layers(args.get("brain", "ambos")), limit=limit * 3,
                                   types=args.get("tipos") or default_search_types())
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] buscar_en_cerebro falló: {exc}")
    for node in found:
        if node["type"] in REUSABLE_TYPES:
            node["score"] = round(node["score"] * REUSABLE_BOOST, 2)
    results = sorted(found, key=lambda n: -n["score"])[:limit]
    payload = {
        "resultados": [
            {"id": n["id"], "tipo": n["type"], "capa": n["layer"], "titulo": n["title"],
             "extracto": (n.get("summary") or n.get("body", ""))[:200], "score": n["score"]}
            for n in results
        ],
        "_nota": (
            "EFICIENCIA DE CONTEXTO: esto devuelve solo títulos y extractos. "
            "Usa leer_nota_cerebro(nota=<id>) SOLO para el/los nodo(s) estrictamente relevante(s)."
        ),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_brain_read(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.brain import get_brain

    brain = get_brain()
    key = str(args.get("nota") or args.get("id") or "").strip()  # buscar_en_cerebro devuelve `id`
    if not key:
        return _error("[gateway] leer_nota_cerebro: indica `nota` (el id o el título que devuelve buscar_en_cerebro)")
    layers = _brain_layers(args.get("brain", "ambos"))
    node = None
    for layer in layers:
        node = brain.layer(layer).get_node(key)
        if node:
            break
    if node is None:  # también acepta el título
        hits = brain.search(key, layers=layers, limit=1)
        node = hits[0] if hits else None
    if node is None:
        return _error(f"[gateway] leer_nota_cerebro: no existe el nodo '{key}' (usa buscar_en_cerebro)")
    links = [
        {"rel": e["rel"], "con": e["dst"] if e["src"] == node["id"] else e["src"]}
        for layer in layers
        for e in brain.layer(layer).edges() if node["id"] in (e["src"], e["dst"])
    ]
    payload = {k: node.get(k) for k in ("id", "type", "layer", "title", "summary", "body", "tags", "uses", "updated")}
    payload["enlaces"] = links[:40]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_brain_list(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.brain import get_brain

    brain = get_brain()
    payload: dict[str, Any] = {}
    for layer in _brain_layers(args.get("brain", "ambos")):
        st = brain.layer(layer).stats()
        recent = sorted(brain.layer(layer).nodes(), key=lambda n: -int(n["seq"]))[:15]
        payload[layer] = {"nodos": st["nodes"], "aristas": st["edges"], "por_tipo": st["by_type"],
                          "recientes": [n["id"] for n in recent]}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}
