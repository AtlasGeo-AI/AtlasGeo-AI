# ==============================================================================
# SCRIPT_ID: tools_gee_brain
# DESCRIPTION: Referencias de Earth Engine en el cerebro de APRENDIZAJE: un nodo `script` por tool del repositorio de
#   tools de AtlasGeo-AI y por analisis de los demas repositorios del usuario y de los que sigue, con su ruta
#   (<repo>/<carpeta>/<nombre> o users/<u>/<repo>:<ruta>), si es tool o analisis, una descripcion, palabras clave
#   (las del usuario y las deducidas del codigo), sus PARAMS, sus salidas (claves de EXPORT) y las tools que importa
#   (enlace `uses`); nunca el codigo, que vive en el Code Editor. Asi find_tool_for_task responde que existe un script
#   que sirve sin listar cada repositorio (brain.references.lookup). Se actualiza al guardar, mover, borrar, listar y con el rastreo automatico
#   (gee_tracker); lo que ya no esta en el Code Editor queda marcado `missing`.
# INPUTS: {"ref": "str <repo>/<carpeta>/<nombre>", "code": "str script JS"}
# OUTPUTS: {"nodo": "script:<ref> en el cerebro de aprendizaje"}
# DEPENDENCIES: [brain.references, tools.gee_recipes, tools.gee_lib, tools.gee_keywords]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.references import Folder, Reference

SERVER = "gee"
_SKIP_LINE = re.compile(r"^(Valores para el Code Editor|Dibuja tu area|Uso:|\s*var |\s*$|(tags|palabras clave|keywords)\s*:)",
                        re.IGNORECASE)
_TOOL_CODE = re.compile(r"^\s*exports\.\w+\s*=", re.MULTILINE)
_EXPORT_VAR = re.compile(r"\bvar\s+EXPORT\b|^\s*EXPORT\s*=", re.MULTILINE)
_PORTABLE_VAR = re.compile(r"^var (AOI|PARAMS) = \(typeof ")
_PARENTHESIS = re.compile(r"\s*\(lo mantiene AtlasGeo[^)]*\)\s*\.?")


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


def description_notice(code: str) -> str | None:
    """Aviso si el script no dice que hace en su primer comentario `//`."""
    return references.description_notice(describe(code), "primer comentario `//` del script")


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


def node_id(ref: str) -> str:
    return references.node_id(SERVER, ref)


def folder_id(path: str) -> str:
    return references.folder_id(SERVER, path)


_ROLES = {"tools": "Repositorio de tools de AtlasGeo-AI", "analisis": "Repositorio de analisis",
          "seguido": "Repositorio que sigues (de otro usuario, solo lectura)"}


def _role(ref: str) -> str:
    from atlasgeo_ai.tools import gee_scripts_repo

    repo = split_ref(ref)[0]
    if repo.startswith("users/"):
        return "seguido"
    tools = gee_scripts_repo.tools_repo()
    return "tools" if tools and repo == tools.rsplit("/", 1)[1] else "analisis"


def _folders(ref: str, tools: bool) -> tuple[Folder, ...]:
    """Arbol gee -> repositorio -> carpeta de primer nivel (un script suelto cuelga del repositorio)."""
    repo, rest = split_ref(ref)
    role = _role(ref)
    chain = [Folder(repo, repo, summary=f"{_ROLES[role]} en el Code Editor: {repo}", tags=("repositorio", role),
                    keep=True, meta={"kind": "repo", "role": role})]
    if "/" in rest:
        folder = f"{repo}{':' if ':' in ref else '/'}{rest.split('/', 1)[0]}"
        group = tools and role == "tools"
        chain.append(Folder(folder, folder, summary=f"{'Grupo de tools' if group else 'Carpeta'} {folder}",
                            tags=("grupo" if group else "carpeta",), meta={"kind": "group" if group else "folder"}))
    return tuple(chain)


def _used_ref(path: str) -> str:
    """Referencia de un require: `<repo>/<ruta>` si el modulo es del usuario, completa si es de otro usuario."""
    from atlasgeo_ai.tools import gee_scripts_repo

    repo, _, rel = path.partition(":")
    try:
        return gee_scripts_repo.ref_of(repo, rel)
    except Exception:  # noqa: BLE001 - sin repositorio de tools configurado no se sabe el dueño: forma completa
        return f"{repo}:{rel}"


def run_with(ref: str, *, tool: bool, repo: str = "") -> str:
    if tool and repo:
        return f"require('{repo}:{split_ref(ref)[1]}')"
    return f"gee_run_code(script_id='{ref}', params=...)"


def register(ref: str, code: str, *, tool: bool, repo: str = "") -> None:
    """Crea o actualiza la referencia del script/tool `ref` en su repositorio y carpeta, y la enlaza (`uses`) solo a
    las tools que importa con require. La descripcion y las palabras clave las da el usuario en el encabezado; lo que
    falte se deduce del codigo (sin LLM)."""
    from atlasgeo_ai.tools import gee_keywords, gee_lib
    from atlasgeo_ai.tools.gee_recipes import export_dict_keys, recipe_params

    words = gee_keywords.keywords(code)
    written = describe(code)
    what = "Tool" if tool else "Analisis"
    summary = written or (f"{what} de Earth Engine: {', '.join(words[:8])}" if words else f"{what} de Earth Engine en {ref}")
    references.register(Reference(
        server=SERVER, ref=ref, kind="tool" if tool else "analisis", summary=summary,
        run_with=run_with(ref, tool=tool, repo=repo), runnable=not tool,
        params=tuple(p["name"] for p in recipe_params(code)), outputs=tuple(export_dict_keys(code)) or ("EXPORT",),
        keywords=tuple(words), uses=tuple(_used_ref(path) for path in gee_lib.required(code)),
        folders=_folders(ref, tool), source=ref,
        meta={"read": True, "description": "usuario" if written else "deducida del codigo"}))


def is_read(ref: str) -> bool:
    """Ya se leyo su codigo (las que se descubren al listar quedan registradas "sin leer" hasta el rastreo)."""
    node = _brain().write_store.get_node(node_id(ref))
    return node is not None and bool((node.get("meta") or {}).get("read"))


def forget(ref: str) -> None:
    references.forget(SERVER, ref)


def _in_repo(repo_label: str) -> Callable[[dict[str, Any]], bool]:
    prefix = f"{repo_label}:" if repo_label.startswith("users/") else f"{repo_label}/"
    return lambda n: str(n["meta"]["ref"]).startswith(prefix)


def forget_repo(repo_label: str) -> None:
    """Quita todas las referencias de un repositorio (al dejar de seguirlo) y su carpeta."""
    for node in references.nodes(SERVER, include_missing=True, where=_in_repo(repo_label)):
        forget(node["meta"]["ref"])
    _brain().write_store.delete_node(folder_id(repo_label))


def repo_labels() -> set[str]:
    """Repositorios del Code Editor que tienen carpeta en el cerebro."""
    return {n["meta"]["path"] for n in _brain().write_store.nodes(type="folder")
            if (n.get("meta") or {}).get("server") == SERVER and n["meta"].get("kind") == "repo"}


def forget_repos_except(current: set[str]) -> list[str]:
    """Quita del cerebro los repositorios que ya no existen o que se dejaron de seguir; devuelve cuales."""
    gone = sorted(repo_labels() - current)
    for label in gone:
        forget_repo(label)
    return gone


def record_run(ref: str, **run: Any) -> str | None:
    """Corrida de un analisis del Code Editor: linaje al registro y, si fallo, su error al cerebro
    (ver references.record_run)."""
    return references.record_run(SERVER, ref, **run)


def reconcile(repo_label: str, present: list[str], *, tools: bool) -> None:
    """Al listar un repositorio: lo que ya no esta (borrado en el Code Editor) sale del cerebro con las carpetas que
    quedan vacias; lo nuevo (agregado a mano) se registra con su ruta y sin leer (el rastreo automatico lee su
    descripcion y palabras clave)."""
    for ref in references.reconcile(SERVER, present, where=_in_repo(repo_label), prune=True):
        what = "Tool" if tools else "Analisis"
        references.register(Reference(
            server=SERVER, ref=ref, kind="tool" if tools else "analisis", runnable=False,
            summary=f"{what} de Earth Engine en {ref} (sin leer)", run_with=run_with(ref, tool=False),
            folders=_folders(ref, tools), source=ref, meta={"read": False}))


# ------------------------------------------------------------------------------ tools para escribir un analisis

MAX_TOOLS = 15


def import_tools(query: str) -> list[dict[str, Any]]:
    """Tools de Earth Engine que se importan con require al ESCRIBIR un analisis nuevo (las mas parecidas a la tarea
    primero). El analisis que ya resuelve una tarea lo responde brain.references.lookup."""
    return [{"tool": n["title"], "que_hace": n["summary"], "importar": n["meta"].get("run_with", "")}
            for n in references.related(query, server=SERVER, kind="tool", limit=MAX_TOOLS)]
