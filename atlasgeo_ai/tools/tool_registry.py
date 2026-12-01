# ==============================================================================
# SCRIPT_ID: tools_tool_registry
# DESCRIPTION: Registro de las tools reutilizables de AtlasGeo (~/.atlasgeo/tools/<servidor>/): las lee de sus
#   fichas <nombre>.json (las escribe el servidor al validar la tool), para listarlas y buscarlas sin abrir el
#   programa. Cada tool vive en el toolbox "AtlasGeo-AI" de su programa y se ejecuta con la herramienta nativa
#   que indica su ficha (`run_with`).
# INPUTS: {"server": "str|None", "query": "str"}
# OUTPUTS: {"list[dict]": "fichas de tools con su servidor"}
# DEPENDENCIES: [paths, tools.capabilities]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import user_home
from atlasgeo_ai.tools.capabilities import search_tokens

CARD_SUFFIX = ".json"
TOOLS_ROOT_NAME = "tools"
# Grupo de una tool: un solo nivel dentro de la caja (AtlasGeo-AI > Grupo) en todos los programas. Cada uno lo
# traduce a su forma: group() en QGIS, category en ArcGIS Pro, submenu en Metashape, toolbox en RustGIS.
GROUP_MAX_CHARS = 40
_GROUP_FORBIDDEN = re.compile(r"[\\/>|›]")     # separadores de nivel de los programas: crearian otro nivel
# Peso de cada campo de la ficha al buscar: el nombre y el titulo cuentan mas que los parametros.
_SEARCH_WEIGHTS = (("name", 3), ("display_name", 3), ("description", 2), ("parameters", 1))
# Palabras sin contenido: no cuentan para decidir si una tool encaja (con ellas "por" bastaba para anteponerla).
_STOPWORDS = search_tokens("del las los por para con sin sobre cada una uno unos unas que como entre desde hasta "
                           "the and for with from into")
MIN_COVERAGE = 0.5      # fraccion de las palabras de la consulta que deben aparecer en la ficha de la tool


def tools_root() -> Path:
    return user_home() / TOOLS_ROOT_NAME


def _read_card(path: Path) -> dict[str, Any] | None:
    try:
        card = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(card, dict) or not card.get("tool_id") or not path.with_suffix(".py").is_file():
        return None                    # ficha sin su codigo (o rota): la tool no esta instalada
    card.setdefault("server", path.parent.name)
    card["path"] = str(path.with_suffix(".py"))
    return card


def iter_tools(server: str | None = None) -> list[dict[str, Any]]:
    """Fichas de las tools instaladas (de un servidor o de todos)."""
    root = tools_root()
    if not root.is_dir():
        return []
    folders = [root / server] if server else sorted(p for p in root.iterdir() if p.is_dir())
    cards = []
    for folder in folders:
        if folder.is_dir() and not folder.name.startswith("_"):
            cards += [c for c in (_read_card(p) for p in sorted(folder.glob(f"*{CARD_SUFFIX}"))) if c]
    return cards


def find(name_or_id: str, server: str | None = None) -> dict[str, Any] | None:
    """La tool por su nombre (`area_poligonos`) o su id de ejecucion (`atlasgeoai:area_poligonos`)."""
    return next((c for c in iter_tools(server) if name_or_id in (c.get("name"), c.get("tool_id"))), None)


def search(query: str, server: str | None = None) -> list[tuple[int, dict[str, Any]]]:
    """Tools que encajan con `query` (mismo criterio de palabras que find_tool_for_task), de mayor a menor
    coincidencia: [(puntaje, ficha)]. Encaja si al menos MIN_COVERAGE de sus palabras con contenido aparecen en la
    ficha: una coincidencia suelta no antepone una tool ajena a la tarea."""
    wanted = search_tokens(query) - _STOPWORDS
    if not wanted:
        return []
    scored = []
    for card in iter_tools(server):
        fields = {f: search_tokens(json.dumps(card.get(f, ""), ensure_ascii=False)) for f, _ in _SEARCH_WEIGHTS}
        matched = wanted & set().union(*fields.values())
        if len(matched) / len(wanted) < MIN_COVERAGE:
            continue
        scored.append((sum(weight * len(wanted & fields[f]) for f, weight in _SEARCH_WEIGHTS), card))
    return sorted(scored, key=lambda pair: -pair[0])


def group_problem(group: Any) -> str | None:
    """Por que el grupo declarado no vale (None si vale o si la tool no tiene grupo)."""
    if group in (None, ""):
        return None
    if not isinstance(group, str) or not group.strip():
        return "el grupo de la tool es un nombre, p. ej. 'Hidrologia'"
    if _GROUP_FORBIDDEN.search(group):
        return (f"grupo {group!r}: es un solo nivel dentro de AtlasGeo-AI (AtlasGeo-AI > {group.split('/')[0].strip()}),"
                " sin '/', barra invertida, '>', '›' ni '|'")
    if len(group.strip()) > GROUP_MAX_CHARS:
        return f"grupo {group!r}: hasta {GROUP_MAX_CHARS} caracteres"
    return None


def summary(card: dict[str, Any]) -> dict[str, Any]:
    """Lo que necesita el LLM para reutilizar la tool, sin abrir su codigo."""
    return {
        "tool_id": card["tool_id"], "server": card.get("server"), "group": card.get("group") or "",
        "display_name": card.get("display_name"),
        "description": card.get("description", ""), "run_tool": card.get("run_tool", ""),
        "run_with": card.get("run_with", ""),
        "parameters": [{k: p.get(k) for k in ("name", "description", "type", "optional")}
                       for p in card.get("parameters", [])],
    }


def remove(name_or_id: str, server: str | None = None) -> dict[str, Any]:
    """Quita una tool del toolbox AtlasGeo-AI: su codigo se archiva en `_versions/` (como al reemplazarla) y su ficha
    se borra. El programa deja de mostrarla al recargar su toolbox."""
    from atlasgeo_ai.tools.script_registry import archive_previous

    card = find(name_or_id, server)
    if card is None:
        return {"error": f"No existe la tool '{name_or_id}' (atlasgeo tools list)."}
    code = Path(card["path"])
    archived = archive_previous(code, "")
    code.unlink()
    code.with_suffix(CARD_SUFFIX).unlink(missing_ok=True)
    out = {"removed": card["tool_id"], "server": card.get("server"), "archived": str(archived)}
    refreshed = _refresh_toolbox(card.get("server"), code.parent)
    if refreshed is not None:
        out["toolbox"] = refreshed
    return out


def _refresh_toolbox(server: str | None, folder: Path) -> dict[str, Any] | None:
    """Programas cuya caja se describe en un archivo generado (RustGIS: plugin.json) lo regeneran al quitar una tool;
    los demas releen su carpeta solos."""
    if server == "rustgis":
        from atlasgeo_ai.builtin_mcps.rustgis.toolbox import plugin

        return plugin.write_plugin_isolated(folder)
    return None
