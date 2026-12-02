# ==============================================================================
# SCRIPT_ID: tools_gee_brain
# DESCRIPTION: Referencias de Earth Engine en el cerebro de APRENDIZAJE: un nodo `script` por tool del repositorio de
#   tools de AtlasGeo-AI y por analisis de los demas repositorios del usuario y de los que sigue, con su ruta
#   (<repo>/<carpeta>/<nombre> o users/<u>/<repo>:<ruta>), si es tool o analisis, una descripcion, palabras clave
#   (las del usuario y las deducidas del codigo), sus PARAMS, sus salidas (claves de EXPORT) y las tools que importa
#   (enlace `uses`); nunca el codigo, que vive en el Code Editor. Asi find_tool_for_task responde que existe un script
#   que sirve sin listar cada repositorio. Se actualiza al guardar, mover, borrar, listar y con el rastreo automatico
#   (gee_tracker); lo que ya no esta en el Code Editor queda marcado `missing`.
# INPUTS: {"ref": "str <repo>/<carpeta>/<nombre>", "code": "str script JS"}
# OUTPUTS: {"nodo": "script:<ref> en el cerebro de aprendizaje"}
# DEPENDENCIES: [brain, tools.gee_recipes, tools.gee_lib, tools.gee_keywords]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from typing import Any

from atlasgeo_ai.brain.store import slugify

SERVER = "gee"
_SKIP_LINE = re.compile(r"^(Valores para el Code Editor|Dibuja tu area|Uso:|\s*var |\s*$|(tags|palabras clave|keywords)\s*:)",
                        re.IGNORECASE)
_TOOL_CODE = re.compile(r"^\s*exports\.\w+\s*=", re.MULTILINE)
_EXPORT_VAR = re.compile(r"\bvar\s+EXPORT\b|^\s*EXPORT\s*=", re.MULTILINE)
_PORTABLE_VAR = re.compile(r"^var (AOI|PARAMS) = \(typeof ")
_PARENTHESIS = re.compile(r"\s*\(lo mantiene AtlasGeo[^)]*\)\s*\.?")


def node_id(ref: str) -> str:
    return f"script:{slugify(ref)}"


def describe(code: str) -> str:
    """Descripcion del script: su primer comentario `//` del encabezado (sin las lineas que pone AtlasGeo)."""
    for line in (code or "").splitlines()[:30]:
        text = line.strip()
        if _PORTABLE_VAR.match(text):         # lineas de AOI/PARAMS que AtlasGeo antepone al subir
            continue
        if not text.startswith("//"):
            if text:
                break
            continue
        text = text.lstrip("/").strip()
        if text and not _SKIP_LINE.match(text):
            return _PARENTHESIS.sub("", text.removeprefix("AtlasGeo-AI:").strip()).strip()
    return ""


def is_tool_code(code: str) -> bool:
    """Un modulo para require (exports.x = ...) y no un analisis (EXPORT): una tool, este en el repositorio que este."""
    return bool(_TOOL_CODE.search(code or "")) and not _EXPORT_VAR.search(code or "")


def split_ref(ref: str) -> tuple[str, str]:
    """(repositorio, ruta) de `<repo>/<ruta>` o `users/<u>/<repo>:<ruta>`."""
    if ":" in ref:
        repo, _, rest = ref.partition(":")
        return repo, rest
    repo, _, rest = ref.partition("/")
    return repo, rest


def _brain() -> Any:
    from atlasgeo_ai.brain.brain import get_brain

    return get_brain()


def folder_id(path: str) -> str:
    return f"folder:{SERVER}_{slugify(path)}"


_ROLES = {"tools": "Repositorio de tools de AtlasGeo-AI", "analisis": "Repositorio de analisis",
          "seguido": "Repositorio que sigues (de otro usuario, solo lectura)"}


def _place(brain: Any, ref: str, tools: bool, role: str) -> str:
    """Contenedor del script en el arbol gee -> repositorio -> carpeta de primer nivel (lo crea si falta)."""
    repo, rest = split_ref(ref)
    mcp = brain._ensure(f"mcp:{SERVER}", "mcp", SERVER)
    repo_id = folder_id(repo)
    brain.add("folder", repo, node_id=repo_id, tags=[SERVER, "repositorio", role],
              summary=f"{_ROLES[role]} en el Code Editor: {repo}", meta={"server": SERVER, "kind": "repo", "role": role})
    brain.link(repo_id, mcp, "part_of", accumulate=False)
    if "/" not in rest:                      # script suelto en la raiz del repositorio
        return repo_id
    sep = ":" if ":" in ref else "/"
    folder = f"{repo}{sep}{rest.split('/', 1)[0]}"
    fid = folder_id(folder)
    group = tools and role == "tools"
    brain.add("folder", folder, node_id=fid, tags=[SERVER, "grupo" if group else "carpeta"],
              summary=f"{'Grupo de tools' if group else 'Carpeta'} {folder}",
              meta={"server": SERVER, "kind": "group" if group else "folder"})
    brain.link(fid, repo_id, "part_of", accumulate=False)
    return fid


def _set_edges(brain: Any, src: str, rel: str, targets: set[str]) -> None:
    """Deja `src` con exactamente esas aristas `rel` (quita las viejas: carpeta anterior o tool que ya no importa)."""
    store = brain.write_store
    for edge in [e for e in store.edges() if e["src"] == src and e["rel"] == rel and e["dst"] not in targets]:
        store.remove_edge(edge["src"], edge["dst"], rel)
    for dst in targets:
        brain.link(src, dst, rel, accumulate=False)


def _prune(brain: Any, container: str) -> None:
    """Quita una carpeta que se quedo vacia (el repositorio se conserva)."""
    store = brain.write_store
    node = store.get_node(container)
    if node is None or (node.get("meta") or {}).get("kind") == "repo":
        return
    if not any(e["dst"] == container and e["rel"] == "part_of" for e in store.edges()):
        store.delete_node(container)


def _role(ref: str) -> str:
    from atlasgeo_ai.tools import gee_scripts_repo

    repo = split_ref(ref)[0]
    if repo.startswith("users/"):
        return "seguido"
    tools = gee_scripts_repo.tools_repo()
    return "tools" if tools and repo == tools.rsplit("/", 1)[1] else "analisis"


def _upsert(ref: str, *, tools: bool, summary: str, body: str, meta: dict[str, Any],
            tags: list[str] | None = None) -> tuple[Any, str]:
    brain = _brain()
    nid = node_id(ref)
    node = brain.add("script", ref, node_id=nid, summary=summary, body=body, source=ref,
                     tags=list(dict.fromkeys([SERVER, "tool" if tools else "analisis", *(tags or [])])),
                     meta={"server": SERVER, "path": ref, "kind": "tool" if tools else "analisis", "missing": False,
                           **meta})
    _set_edges(brain, nid, "part_of", {_place(brain, ref, tools, _role(ref))})
    return brain, node["id"]


def _used_ref(path: str) -> str:
    """Referencia de un require: `<repo>/<ruta>` si el modulo es del usuario, completa si es de otro usuario."""
    from atlasgeo_ai.tools import gee_scripts_repo

    repo, _, rel = path.partition(":")
    try:
        return gee_scripts_repo.ref_of(repo, rel)
    except Exception:  # noqa: BLE001 - sin repositorio de tools configurado no se sabe el dueño: forma completa
        return f"{repo}:{rel}"


def register(ref: str, code: str, *, tool: bool, repo: str = "") -> None:
    """Crea o actualiza la referencia del script/tool `ref` en su repositorio y carpeta, y la enlaza (`uses`) solo a
    las tools que importa con require. La descripcion y las palabras clave las da el usuario en el encabezado; lo que
    falte se deduce del codigo (sin LLM)."""
    from atlasgeo_ai.tools import gee_keywords, gee_lib
    from atlasgeo_ai.tools.gee_recipes import export_dict_keys, recipe_params

    params = [p["name"] for p in recipe_params(code)]
    used = [_used_ref(path) for path in gee_lib.required(code)]
    outputs = ", ".join(export_dict_keys(code)) or "EXPORT"
    words = gee_keywords.keywords(code)
    written = describe(code)
    what = "Tool" if tool else "Analisis"
    summary = written or (f"{what} de Earth Engine: {', '.join(words[:8])}" if words else f"{what} de Earth Engine en {ref}")
    how = (f"require('{repo}:{split_ref(ref)[1]}')" if tool and repo
           else f"gee_run_code(script_id='{ref}', params=...)")
    body = (f"{summary}\n\n**Palabras clave:** {', '.join(words) or '-'}\n**Entradas (PARAMS):** {', '.join(params) or '-'}"
            f"\n**Salidas (EXPORT):** {outputs}\n**Usa:** {', '.join(used) or '-'}\n"
            f"**{'Importar' if tool else 'Ejecutar'}:** `{how}`\n")
    brain, nid = _upsert(ref, tools=tool, summary=summary, body=body, tags=words,
                         meta={"run_with": how, "description": "usuario" if written else "deducida del codigo"})
    _set_edges(brain, nid, "uses", {node_id(u) for u in used if brain.write_store.get_node(node_id(u)) is not None})


def forget(ref: str) -> None:
    brain = _brain()
    store = brain.write_store
    containers = [e["dst"] for e in store.edges() if e["src"] == node_id(ref) and e["rel"] == "part_of"]
    store.delete_node(node_id(ref))
    for container in containers:
        _prune(brain, container)


def forget_repo(repo_label: str) -> None:
    """Quita todas las referencias de un repositorio (al dejar de seguirlo) y su carpeta."""
    for node in _in_repo(repo_label):
        forget(node["meta"]["path"])
    _brain().write_store.delete_node(folder_id(repo_label))


def used(ref: str) -> None:
    _brain().script_used(ref)


def _in_repo(repo_label: str) -> list[dict[str, Any]]:
    prefix = f"{repo_label}:" if repo_label.startswith("users/") else f"{repo_label}/"
    return [n for n in _brain().write_store.nodes(type="script")
            if (n.get("meta") or {}).get("server") == SERVER and str(n["meta"].get("path", "")).startswith(prefix)]


def reconcile(repo_label: str, present: list[str], *, tools: bool) -> None:
    """Al listar un repositorio: lo que ya no esta queda `missing`; lo nuevo (agregado a mano en el Code Editor) se
    registra con su ruta (el rastreo automatico lee su descripcion y palabras clave)."""
    store = _brain().write_store
    known = {n["meta"].get("path"): n for n in _in_repo(repo_label)}
    for ref, node in known.items():
        gone = ref not in present
        if bool(node["meta"].get("missing")) != gone:
            store.upsert_node(type="script", title=node["title"], node_id=node["id"], summary=node["summary"],
                              body=node["body"], tags=node["tags"], source=node["source"], meta={"missing": gone})
    for ref in present:
        if ref not in known:
            summary = f"{'Tool' if tools else 'Analisis'} de Earth Engine en {ref} (sin leer)"
            _upsert(ref, tools=tools, summary=summary, body=summary, meta={})


# ------------------------------------------------------------------------------ consulta directa (find_tool_for_task)

MIN_COVERAGE = 0.75          # fraccion de las palabras que definen la tarea que el analisis debe cumplir
MIN_MATCHED = 2              # y al menos dos (una sola palabra en comun no es "el mismo analisis")
MAX_TOOLS = 15
# Palabras que no definen QUE analisis es (acciones, fechas, meses): son peticion o parametros, no contenido.
_NOT_CONTENT = ("haz hacer hace calcula calcular calculo genera generar generame quiero necesito dame procesa procesar "
                "usa usar usando analisis analizar imagen imagenes area zona fecha fechas periodo mes dia anio año "
                "enero febrero marzo abril mayo junio julio agosto septiembre setiembre octubre noviembre diciembre "
                "earth engine gee")


def _gee_nodes(kind: str) -> list[dict[str, Any]]:
    return [n for n in _brain().write_store.nodes(type="script")
            if (n.get("meta") or {}).get("server") == SERVER and n["meta"].get("kind") == kind
            and not n["meta"].get("missing")]


def lookup(query: str) -> dict[str, Any]:
    """Respuesta directa para una tarea: el analisis que ya la resuelve (uno solo, si de verdad coincide) o, si no hay,
    las tools disponibles con su ruta para importarlas. Sin red: lee las referencias del cerebro."""
    from atlasgeo_ai.tools.capabilities import search_tokens
    from atlasgeo_ai.tools.tool_registry import STOPWORDS

    wanted = {t for t in search_tokens(query) - STOPWORDS - search_tokens(_NOT_CONTENT) if not t.isdigit()}
    best, best_key = None, (0.0, 0)
    for node in _gee_nodes("analisis") if wanted else []:
        have = search_tokens(f"{node['title']} {node['summary']} {node['body']}")
        matched = len(wanted & have)
        coverage = matched / len(wanted)
        key = (coverage, int(node.get("uses", 0)))
        if matched >= MIN_MATCHED and coverage >= MIN_COVERAGE and key > best_key:
            best, best_key = node, key
    if best is not None:
        return {"analisis": {"script_id": best["title"], "que_hace": best["summary"],
                             "ejecutar": best["meta"].get("run_with", ""), "detalle": best["body"]}}
    # Las tools que mas se parecen a la tarea primero (las de AtlasGeo y las del usuario o sus colegas).
    tools = sorted(_gee_nodes("tool"), key=lambda n: (-len(wanted & search_tokens(f"{n['summary']} {n['body']}")),
                                                     n["title"]))[:MAX_TOOLS]
    return {"tools": [{"tool": n["title"], "que_hace": n["summary"], "importar": n["meta"].get("run_with", "")}
                      for n in tools]}
