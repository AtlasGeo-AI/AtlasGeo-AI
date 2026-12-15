"""Referencias de lo reutilizable en el cerebro de APRENDIZAJE, igual para todos los servidores: un nodo por
tool, script, analisis o workflow con lo que hace, lo que necesita (entradas), lo que produce (salidas),
palabras clave y como ejecutarlo (`run_with`); nunca el codigo, que vive en su programa, carpeta o
repositorio. Cada fuente (toolbox de un programa, scripts generados, workflows, repositorios de Earth Engine)
solo convierte lo suyo en `Reference`; aqui se ordena en su arbol (part_of), se olvida, se marca `missing`
cuando desaparece por fuera y se responde la consulta directa: el UNICO reutilizable que resuelve una tarea,
listo para ejecutar."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from atlasgeo_ai.brain.store import slugify
from atlasgeo_ai.core.text import search_tokens

WORKFLOW_KIND = "workflow"
NATIVE_KIND = "native"      # algoritmo nativo de un programa: se busca aparte, en ingles, y nunca compite con lo del usuario
SUMMARY_MAX = 160            # la descripcion que ve el LLM: una frase corta (la completa queda en la ficha)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s")
MISSING_DESCRIPTION = ("Sin descripcion: agrega una frase corta que diga que hace ({where}). Es lo que el LLM lee en "
                       "el cerebro para decidir si lo reutiliza.")
MIN_COVERAGE = 0.75          # fraccion de las palabras que definen la tarea que el reutilizable debe cubrir
MIN_MATCHED = 2              # y al menos dos (una sola palabra en comun no es "lo mismo")
SIMILAR_MIN_COVERAGE = 0.6   # piso de las parecidas (medido: con menos entran tools ajenas que solo comparten "campo")
SIMILAR_LIMIT = 5            # cuantas parecidas se ofrecen como maximo
RUN_VALUE_CHARS = 200        # largo de cada parametro en el trabajo de una corrida
RUN_ERROR_CHARS = 300        # largo del error en su resumen
ERROR_TITLE_CHARS = 60       # lo que distingue un error de otro de la misma referencia (el mismo se repite en su nodo)
# Envolturas que repiten todos los errores de un programa ("Error executing tool run_processing: Processing error:
# ..."): se saltan al titular el error para que lo distinga lo que de verdad paso (el texto completo queda en su nodo).
_ERROR_WRAPPERS = re.compile(r"^(?:\s*(?:error executing tool \S+|processing error|error|exception)\s*:\s*)+", re.I)
RUN_SKIP_PARAMS = frozenset({"code", "reason", "confirm_token"})   # no son parametros del proceso
# Palabras que no definen QUE se hace (pedidos, conectores, fechas, nombres de programa): son la peticion o sus
# parametros, no el contenido del proceso.
_NOT_CONTENT = search_tokens(
    "haz hacer hace calcula calcular calculo genera generar generame quiero necesito dame procesa procesar ejecuta "
    "ejecutar corre correr usa usar usando analisis analizar imagen imagenes area zona capa fecha fechas periodo mes "
    "dia anio año enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre noviembre diciembre "
    "del las los por para con sin sobre cada una uno unos unas que como entre desde hasta este esta esto mis "
    "dos tres varios varias todo todos todas "
    "the and for with from into tool herramienta script flujo workflow proceso "
    "qgis arcgis pro arcpy metashape rustgis envi earth engine gee")


@dataclass(frozen=True)
class Folder:
    """Contenedor del arbol de un servidor (repositorio, carpeta, grupo de la caja, subcarpeta de workflows)."""
    path: str                              # unico dentro del servidor: define el id
    title: str
    summary: str = ""
    tags: tuple[str, ...] = ()
    keep: bool = False                     # no se quita aunque quede vacio (p. ej. un repositorio)
    meta: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Reference:
    """Lo que el LLM necesita para reutilizar algo sin abrir su codigo."""
    server: str                            # programa o fuente: qgis, arcgispro, gee, workflows...
    ref: str                               # identidad dentro del servidor (nombre, ruta o <repo>/<ruta>)
    kind: str                              # tool | script | analisis | workflow | native
    summary: str                           # que hace: el nodo guarda su primera frase; la ficha, el texto completo
    run_with: str                          # como ejecutarlo (o importarlo, si runnable=False)
    runnable: bool = True                  # False: se importa al escribir (no responde una tarea por si solo)
    params: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    uses: tuple[str, ...] = ()             # refs del mismo servidor que importa o llama (arista `uses`)
    folders: tuple[Folder, ...] = ()       # del mas externo al mas interno
    under_mcp: bool = True                 # el arbol cuelga del nodo mcp:<servidor>
    details: tuple[tuple[str, str], ...] = ()   # lineas extra de la ficha: (etiqueta, valor)
    title: str = ""                        # por defecto, ref
    source: str = ""
    meta: Mapping[str, Any] = field(default_factory=dict)


def _brain() -> Any:
    from atlasgeo_ai.brain.brain import get_brain

    return get_brain()


def node_id(server: str, ref: str, kind: str = "") -> str:
    if kind == WORKFLOW_KIND:
        return f"workflow:{slugify(ref)}"
    return f"{_node_type(kind)}:{slugify(f'{server}_{ref}')}"


def folder_id(server: str, path: str) -> str:
    return f"folder:{server}_{slugify(path)}"


def short_summary(text: str) -> str:
    """La primera frase de la descripcion, como maximo SUMMARY_MAX caracteres (cortada en una palabra)."""
    first = _SENTENCE_END.split(" ".join((text or "").split()), maxsplit=1)[0]
    if len(first) <= SUMMARY_MAX:
        return first
    return first[:SUMMARY_MAX - 3].rsplit(" ", 1)[0].rstrip(",;:") + "..."


def description_notice(description: str, where: str) -> str | None:
    """Aviso para quien guarda algo reutilizable sin descripcion (None si la tiene)."""
    return None if (description or "").strip() else MISSING_DESCRIPTION.format(where=where)


def _node_type(kind: str) -> str:
    return {WORKFLOW_KIND: "workflow", NATIVE_KIND: "native"}.get(kind, "script")


def _card(r: Reference) -> str:
    """Ficha corta del nodo: lo justo para decidir y ejecutar."""
    lines = [r.summary, "", f"**Palabras clave:** {', '.join(r.keywords) or '-'}",
             f"**Entradas:** {', '.join(r.params) or '-'}", f"**Salidas:** {', '.join(r.outputs) or '-'}"]
    if r.uses:
        lines.append(f"**Usa:** {', '.join(r.uses)}")
    lines += [f"**{label}:** {value}" for label, value in r.details]
    lines.append(f"**{'Ejecutar' if r.runnable else 'Importar'}:** `{r.run_with}`")
    return "\n".join(lines) + "\n"


def _containers(store: Any, nid: str) -> list[str]:
    return [e["dst"] for e in store.edges() if e["src"] == nid and e["rel"] == "part_of"]


def _set_edges(brain: Any, src: str, rel: str, targets: set[str]) -> list[str]:
    """Deja `src` con exactamente esas aristas `rel`; devuelve los destinos que se quitaron."""
    store = brain.write_store
    removed = [e["dst"] for e in store.edges() if e["src"] == src and e["rel"] == rel and e["dst"] not in targets]
    for dst in removed:
        store.remove_edge(src, dst, rel)
    for dst in targets:
        brain.link(src, dst, rel, accumulate=False)
    return removed


def _prune(brain: Any, container: str) -> None:
    """Quita un contenedor que se quedo vacio (y, en cadena, los de arriba); los marcados `keep` se conservan."""
    store = brain.write_store
    node = store.get_node(container)
    if node is None or node.get("type") != "folder" or (node.get("meta") or {}).get("keep"):
        return
    if any(e["dst"] == container and e["rel"] == "part_of" for e in store.edges()):
        return
    parents = _containers(store, container)
    store.delete_node(container)
    for parent in parents:
        _prune(brain, parent)


def _place(brain: Any, r: Reference) -> str | None:
    """Crea (si falta) la cadena mcp -> carpetas de la referencia y devuelve su contenedor inmediato."""
    parent = brain._ensure(f"mcp:{slugify(r.server)}", "mcp", r.server) if r.under_mcp else None
    for folder in r.folders:
        fid = folder_id(r.server, folder.path)
        brain.add("folder", folder.title, node_id=fid, summary=folder.summary,
                  tags=[r.server, *folder.tags], merge_tags=False,
                  meta={**folder.meta, "server": r.server, "path": folder.path, "keep": folder.keep})
        if parent is not None:
            _set_edges(brain, fid, "part_of", {parent})
        parent = fid
    return parent


def register(r: Reference) -> str:
    """Crea o actualiza la referencia en su arbol y la enlaza (`uses`) a lo que importa y ya esta registrado."""
    brain = _brain()
    store = brain.write_store
    nid = node_id(r.server, r.ref, r.kind)
    brain.add(_node_type(r.kind), r.title or r.ref, node_id=nid, summary=short_summary(r.summary), body=_card(r),
              source=r.source, tags=list(dict.fromkeys([r.server, r.kind, *r.keywords])), merge_tags=False,
              meta={**r.meta, "server": r.server, "ref": r.ref, "kind": r.kind, "run_with": r.run_with,
                    "runnable": r.runnable, "params": list(r.params), "outputs": list(r.outputs), "missing": False})
    container = _place(brain, r)
    for old in _set_edges(brain, nid, "part_of", {container} if container else set()):
        _prune(brain, old)
    targets = {node_id(r.server, u) for u in r.uses}
    _set_edges(brain, nid, "uses", {t for t in targets if store.get_node(t) is not None})
    return nid


def _keep_learned(brain: Any, nid: str) -> None:
    """Lo aprendido de una referencia que se va (lecciones y errores enlazados con `learned_from`) queda conectado a su
    programa (`mcp:<servidor>`) o, si no cuelga de uno (workflows), a lo que la referencia usaba: no queda suelto."""
    store = brain.write_store
    edges = store.edges()
    learned = [e["src"] for e in edges if e["dst"] == nid and e["rel"] == "learned_from"]
    if not learned:
        return
    server = ((store.get_node(nid) or {}).get("meta") or {}).get("server")
    mcp = f"mcp:{slugify(server)}" if server else ""
    targets = [mcp] if mcp and store.get_node(mcp) is not None else \
        [e["dst"] for e in edges if e["src"] == nid and e["rel"] == "uses" and store.get_node(e["dst"]) is not None]
    for src in learned:
        for target in targets:
            brain.link(src, target, "learned_from", accumulate=False)


def _forget_node(brain: Any, nid: str) -> bool:
    store = brain.write_store
    _keep_learned(brain, nid)
    containers = _containers(store, nid)
    gone = store.delete_node(nid)
    for container in containers:
        _prune(brain, container)
    return gone


def forget(server: str, ref: str, kind: str = "") -> bool:
    """Quita la referencia (se borro o se quito con AtlasGeo) y los contenedores que quedan vacios."""
    return _forget_node(_brain(), node_id(server, ref, kind))


def _run_params(params: dict[str, Any] | None) -> dict[str, str]:
    """Parametros de una corrida en una linea cada uno: los anidados ({'parameter': {...}}) se aplanan un nivel y
    cada valor se acorta; nunca entra el codigo."""
    flat: dict[str, Any] = {}
    for key, value in (params or {}).items():
        if isinstance(value, dict):
            flat.update(value)
        elif key not in RUN_SKIP_PARAMS:
            flat[key] = value
    return {str(k): (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))[:RUN_VALUE_CHARS]
            for k, v in flat.items() if v not in (None, "", [], {}) and k not in RUN_SKIP_PARAMS}


def record_run(server: str, ref: str, *, ok: bool, params: dict[str, Any] | None = None,
               error: str | None = None, duration_s: float | None = None, kind: str = "") -> str | None:
    """Se ejecuto una tool, script o analisis del cerebro. Lo escribe el gateway, no el LLM (no cuesta tokens): la
    corrida va al registro de linaje y, si fallo, su error al cerebro conectado a la referencia (el mismo error se
    repite en el mismo nodo). Devuelve el id del error, o None si funciono o no esta en el cerebro."""
    from atlasgeo_ai.brain import lineage

    detail = str(error or "sin detalle")[:RUN_ERROR_CHARS]
    run_params = _run_params(params)
    lineage.record(ref, "ok" if ok else "error", server=server, params=run_params, duration_s=duration_s,
                   error=None if ok else detail)
    brain = _brain()
    subject = node_id(server, ref, kind)
    if ok or brain.write_store.get_node(subject) is None:
        return None
    title = f"Fallo: {ref} ({server}) {_ERROR_WRAPPERS.sub('', detail)[:ERROR_TITLE_CHARS]}"
    return brain.learn("error", title, f"{ref} ({server}): {detail}", about=subject, tags=(server,),
                       status="error")["id"]


def nodes(server: str | None = None, *, kind: str | None = None, include_missing: bool = False,
          where: Callable[[dict[str, Any]], bool] | None = None) -> list[dict[str, Any]]:
    out = []
    for type_ in ((_node_type(NATIVE_KIND),) if kind == NATIVE_KIND else ("script", "workflow")):
        for n in _brain().write_store.nodes(type=type_):
            meta = n.get("meta") or {}
            if "ref" not in meta or (server and meta.get("server") != server) or (kind and meta.get("kind") != kind):
                continue
            if (include_missing or not meta.get("missing")) and (where is None or where(n)):
                out.append(n)
    return out


def reconcile(server: str, present: Iterable[str], *,
              where: Callable[[dict[str, Any]], bool] | None = None) -> tuple[list[str], list[str]]:
    """Contrasta lo registrado de `server` (filtrado por `where`) con lo que existe ahora. Lo borrado por fuera de
    AtlasGeo sale del cerebro con las carpetas que quedan vacias (lo aprendido de ello pasa a su programa). Devuelve
    (refs nuevos sin registrar, refs quitados)."""
    brain = _brain()
    store = brain.write_store
    present = list(present)
    existing = set(present)
    known = {n["meta"]["ref"]: n for n in nodes(server, include_missing=True, where=where)}
    removed: list[str] = []
    for ref, node in known.items():
        if ref not in existing:
            _forget_node(brain, node["id"])
            removed.append(ref)
        elif node["meta"].get("missing"):        # marca de versiones anteriores: reaparecio, se vuelve a ofrecer
            store.upsert_node(type=node["type"], title=node["title"], node_id=node["id"], summary=node["summary"],
                              body=node["body"], tags=node["tags"], source=node["source"], meta={"missing": False})
    return [ref for ref in present if ref not in known], removed


def wanted_tokens(query: str) -> set[str]:
    """Las palabras que definen QUE se hace (sin pedidos, conectores, fechas, numeros ni nombres de programa)."""
    return {t for t in search_tokens(query) - _NOT_CONTENT if not t.isdigit()}


def coverage(wanted: set[str], text: str) -> tuple[float, int]:
    """(fraccion de `wanted` que aparece en `text`, cuantas aparecen)."""
    matched = len(wanted & search_tokens(text))
    return (matched / len(wanted) if wanted else 0.0), matched


def _searchable(node: dict[str, Any]) -> str:
    """Texto en que se busca una referencia. El nombre va con sus partes separadas (`densidad_por_km2`,
    `Carpeta/analisis`): el tokenizador no corta en `_` y una palabra como `km2` solo aparece ahi."""
    name = re.sub(r"[_/\\]+", " ", f"{node['title']} {node['meta'].get('ref', '')}")
    return f"{name} {node['summary']} {node['body']}"


def rank(query: str, *, server: str | None = None, floor: float = SIMILAR_MIN_COVERAGE,
         kind: str | None = None) -> list[tuple[float, dict[str, Any]]]:
    """Reutilizables ejecutables que se parecen a la tarea, de mas a menos: [(cobertura, nodo)]. Entra el que cubre al
    menos `floor` de las palabras que la definen y al menos MIN_MATCHED; empate: por programa y nombre. Sin red ni LLM.
    Los nativos solo con kind=NATIVE_KIND (no se mezclan con lo del usuario)."""
    wanted = wanted_tokens(query)
    if not wanted:
        return []
    need = min(MIN_MATCHED, len(wanted))
    scored = []
    for node in nodes(server, kind=kind, where=lambda n: bool(n["meta"].get("runnable", True))):
        share, matched = coverage(wanted, _searchable(node))
        if matched >= need and share >= floor:
            scored.append((share, node))
    return sorted(scored, key=lambda pair: (-pair[0], pair[1]["meta"]["server"], pair[1]["title"]))


def card(node: dict[str, Any]) -> dict[str, Any]:
    """Lo necesario para ejecutar el reutilizable sin abrir su codigo."""
    meta = node["meta"]
    return {"ref": meta["ref"], "server": meta["server"], "kind": meta["kind"], "que_hace": node["summary"],
            "ejecutar": meta.get("run_with", ""), "entradas": meta.get("params", []),
            "salidas": meta.get("outputs", [])}


def brief(share: float, node: dict[str, Any]) -> dict[str, Any]:
    """Una parecida en pocas palabras: que es, de que programa, cuanto se parece y como ejecutarla."""
    meta = node["meta"]
    return {"ref": meta["ref"], "server": meta["server"], "kind": meta["kind"], "relacion": f"{round(share * 100)}%",
            "que_hace": node["summary"], "ejecutar": meta.get("run_with", "")}


def lookup(query: str, *, server: str | None = None) -> dict[str, Any] | None:
    """El UNICO reutilizable que resuelve la tarea (cubre MIN_COVERAGE de las palabras que la definen), o None."""
    ranked = rank(query, server=server, floor=MIN_COVERAGE)
    return card(ranked[0][1]) if ranked else None


def candidates(query: str, *, server: str | None = None, limit: int = SIMILAR_LIMIT) -> dict[str, Any]:
    """Lo del cerebro para la tarea: `reutilizar` (el que la resuelve, o None) y hasta `limit` `parecidas` (sobre el
    piso, sin el anterior). Con `server`, solo de ese programa."""
    ranked = rank(query, server=server)
    hit = card(ranked[0][1]) if ranked and ranked[0][0] >= MIN_COVERAGE else None
    rest = ranked[1:] if hit else ranked
    return {"reutilizar": hit, "parecidas": [brief(share, node) for share, node in rest[:limit]]}


def natives(query: str, *, server: str | None = None, limit: int = SIMILAR_LIMIT) -> list[dict[str, Any]]:
    """Algoritmos nativos del cerebro que se parecen a la busqueda (en ingles, como se llaman), con como ejecutarlos."""
    return [{**card(node), "relacion": f"{round(share * 100)}%", "frecuente": bool(node["meta"].get("suggest_tool"))}
            for share, node in rank(query, server=server, kind=NATIVE_KIND)[:limit]]


def related(query: str, *, server: str, kind: str, limit: int) -> list[dict[str, Any]]:
    """Referencias de un tipo ordenadas por parecido con la tarea (p. ej. las tools que se importan al escribir)."""
    wanted = wanted_tokens(query)
    ranked = sorted(nodes(server, kind=kind),
                    key=lambda n: (-len(wanted & search_tokens(f"{n['summary']} {n['body']}")), n["title"]))
    return ranked[:limit]
