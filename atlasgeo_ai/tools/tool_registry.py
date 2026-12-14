"""Registro de las tools reutilizables de AtlasGeo (~/.atlasgeo/tools/<servidor>/): las lee de sus fichas
<nombre>.json (las escribe el servidor al validar la tool), para listarlas y buscarlas sin abrir el programa.
Cada tool vive en el toolbox "AtlasGeo-AI" de su programa y se ejecuta con la herramienta nativa que indica su
ficha (`run_with`). En el cerebro cada tool es una referencia (nodo sin codigo) bajo mcp:<programa> ->
AtlasGeo-AI -> grupo: se registra al guardarla, se borra al quitarla, queda `missing` si su archivo desaparece
por fuera y suma un uso cada vez que se ejecuta."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.references import Folder, Reference
from atlasgeo_ai.core.text import search_tokens
from atlasgeo_ai.paths import tools_root
from atlasgeo_ai.tools import tool_metadata

CARD_SUFFIX = ".json"
# Nombre de una tool del toolbox AtlasGeo-AI: el mismo en todos los programas (es su id y el nombre del archivo).
NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{2,62}$")
# Grupo de una tool: un solo nivel dentro de la caja (AtlasGeo-AI > Grupo) en todos los programas. Cada uno lo
# traduce a su forma: group() en QGIS, category en ArcGIS Pro, submenu en Metashape, toolbox en RustGIS.
GROUP_MAX_CHARS = 40
_GROUP_FORBIDDEN = re.compile(r"[\\/>|›]")     # separadores de nivel de los programas: crearian otro nivel
# Peso de cada campo de la ficha al buscar: el nombre y el titulo cuentan mas que los parametros.
_SEARCH_WEIGHTS = (("name", 3), ("display_name", 3), ("description", 2), ("parameters", 1))
# Palabras sin contenido: no cuentan para decidir si una tool encaja (con ellas "por" bastaba para anteponerla).
STOPWORDS = search_tokens("del las los por para con sin sobre cada una uno unos unas que como entre desde hasta "
                           "the and for with from into")
MIN_COVERAGE = 0.5      # fraccion de las palabras de la consulta que deben aparecer en la ficha de la tool
TOOLBOX_NAME = "AtlasGeo-AI"
# Herramienta nativa que ejecuta una tool de la caja y el argumento que la nombra (para contar sus usos).
RUN_ARGS = {"run_processing": "algorithm", "run_arcpy_tool": "tool_name", "run_metashape_tool": "tool",
            "run_rustgis_tool": "tool", "colab_run_script": "script_id"}


@dataclass(frozen=True)
class ToolboxServer:
    """Programa con caja de herramientas AtlasGeo-AI: como se reconoce una tool en el codigo, que tool del servidor
    la valida e instala, cual da su plantilla y cual ejecuta el codigo que no es una tool (None: el programa no
    ejecuta codigo suelto y ese codigo se prueba en el sandbox local)."""

    label: str
    tool_mark: str
    tool_shape: str
    save_tool: str
    template_tool: str
    run_code_tool: str | None
    code_takes_reason: bool = True     # la tool de codigo exige `reason` (QGIS, ArcGIS); la de Metashape no lo tiene
    description_hint: str = "atributo `description` de la clase"   # donde declara la tool que hace


TOOLBOX_SERVERS = {
    "qgis": ToolboxServer("QGIS", "QgsProcessingAlgorithm", "una clase QgsProcessingAlgorithm", "save_atlasgeo_tool",
                          "atlasgeo_tool_template", "run_qgis_code", description_hint="`shortHelpString()` de la tool"),
    "arcgispro": ToolboxServer("ArcGIS Pro", "def getParameterInfo", "una clase con getParameterInfo y execute",
                               "save_atlasgeo_tool_arcgis", "atlasgeo_tool_template_arcgis", "run_arcpy_code",
                               description_hint="`self.description` en `__init__`"),
    "metashape": ToolboxServer("Metashape", "def execute(self, ctx", "una clase con parameters y execute(self, ctx, "
                               "params)", "save_atlasgeo_tool_metashape", "atlasgeo_tool_template_metashape",
                               "run_metashape_code", code_takes_reason=False),
    "rustgis": ToolboxServer("RustGIS", "def execute(self, ctx", "una clase con parameters (cada uno con su kind) y "
                             "execute(self, ctx, params)", "save_atlasgeo_tool_rustgis", "atlasgeo_tool_template_rustgis",
                             None),
}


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
    wanted = search_tokens(query) - STOPWORDS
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


def name_rule_problem(name: str, example: str) -> str | None:
    """Por que el nombre no vale como tool (None si vale); `example` es un nombre tipico del programa."""
    if NAME_PATTERN.match(name or ""):
        return None
    return f"tool_name: minusculas, numeros y '_' (3-63 caracteres, empieza por letra), p. ej. {example}"


def exists_problem(dest: Path, tool_id: str, overwrite: bool) -> str | None:
    """Una tool que ya existe no se pisa sin pedirlo (None si se puede guardar)."""
    if dest.is_file() and not overwrite:
        return (f"Ya existe la tool {tool_id}: reutilizala, o pasa overwrite=true para reemplazarla "
                "(la version anterior se archiva).")
    return None


def make_card(name: str, server: str, tool_id: str, run_tool: str, run_with: str, report: dict[str, Any],
              outputs: list[Any] | None = None, **extra: Any) -> dict[str, Any]:
    """Ficha .json de una tool validada (la leen el gateway y el cerebro: mismas claves en todos los programas).
    `outputs` fija las salidas cuando el programa no las declara; `extra`, claves propias del programa."""
    return {
        "tool_id": tool_id, "name": name, "server": server, **extra,
        "display_name": report.get("display_name") or name, "description": report.get("description") or "",
        "group": report.get("group") or "",
        "parameters": report.get("parameters") or [],
        "outputs": outputs if outputs is not None else report.get("outputs") or [],
        "run_tool": run_tool, "run_with": run_with, "updated": datetime.now().isoformat(timespec="seconds"),
    }


def install(dest: Path, code: str, card: dict[str, Any]) -> dict[str, Any]:
    """Instala una tool ya validada: comprueba su grupo, archiva la version anterior y escribe el codigo y su ficha."""
    from atlasgeo_ai.tools import script_registry

    group_error = group_problem(card.get("group"))
    if group_error:
        return {"saved": False, "error": group_error}
    dest.parent.mkdir(parents=True, exist_ok=True)
    previous = script_registry.archive_previous(dest, code)
    dest.write_text(code, encoding="utf-8")
    dest.with_suffix(CARD_SUFFIX).write_text(json.dumps(card, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    out: dict[str, Any] = {"saved": True, "tool_id": card["tool_id"], "path": str(dest), "card": card}
    if previous is not None:
        out["replaced_version"] = str(previous)
    return out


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
    references.forget(card["server"], card["name"])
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


# ---- cerebro: una referencia por tool ------------------------------------------------------------------------
def _declared(card: dict[str, Any]) -> dict[str, Any]:
    """Descripcion, tags y version que la tool declara en su codigo (lo que el usuario puede mejorar a mano), mas sus
    operaciones nativas; vacio si el codigo no se puede leer."""
    try:
        code = Path(card["path"]).read_text(encoding="utf-8")
    except OSError:
        return {"description": "", "tags": [], "version": "", "operations": []}
    return {**tool_metadata.read(code, card["name"]), "operations": tool_metadata.operations(code)}


def _parameter_line(p: dict[str, Any]) -> str:
    text = str(p.get("description") or p.get("label") or "").strip()
    return f"{p['name']} ({text})" if text and text != p["name"] else p["name"]


def brain_reference(card: dict[str, Any]) -> Reference:
    """La ficha como referencia del cerebro: que hace, tags, entradas (y que es cada una), salidas y como ejecutarla;
    el codigo queda en la caja. Lo que declara el codigo manda sobre la ficha .json (una edicion a mano se toma al
    sincronizar); AtlasGeo solo completa: sin tags del usuario, los algoritmos nativos que llama, marcados deducidos."""
    server, name = card["server"], card["name"]
    folders = [Folder(TOOLBOX_NAME, TOOLBOX_NAME, summary=f"Caja {TOOLBOX_NAME} de {server}", tags=("caja",), keep=True)]
    group = str(card.get("group") or "").strip()
    if group:
        folders.append(Folder(f"{TOOLBOX_NAME}/{group}", group, summary=f"Grupo {group} de la caja {TOOLBOX_NAME}",
                              tags=("grupo",)))
    declared = _declared(card)
    display = card.get("display_name") or ""
    tags = declared["tags"] or declared["operations"]
    details = [("Nombre", display)] if display and display != name else []
    described = [_parameter_line(p) for p in card.get("parameters", [])]
    if described != [p["name"] for p in card.get("parameters", [])]:
        details.append(("Parametros", "; ".join(described)))
    if declared["version"]:
        details.append(("Version", declared["version"]))
    if tags and not declared["tags"]:
        details.append(("Tags", "deducidos del codigo (agrega `tags` en la tool para precisarlos)"))
    return Reference(
        server=server, ref=name, kind="tool",
        summary=declared["description"] or card.get("description") or display or name,
        run_with=card.get("run_with", ""), params=tuple(p["name"] for p in card.get("parameters", [])),
        outputs=tuple(o["name"] for o in card.get("outputs", [])), keywords=tuple(tags),
        folders=tuple(folders), details=tuple(details), source=card["path"],
        meta={"tool_id": card["tool_id"], "version": declared["version"],
              "tags_source": "usuario" if declared["tags"] else ("codigo" if tags else "")})


def remember(name: str, server: str) -> str | None:
    """Registra (o actualiza) en el cerebro la tool recien guardada; None si su ficha no esta instalada."""
    card = find(name, server)
    return references.register(brain_reference(card)) if card else None


def _is_toolbox_node(node: dict[str, Any]) -> bool:
    return "tool_id" in node["meta"]


def sync_brain() -> dict[str, Any]:
    """Pone el cerebro al dia con las cajas: registra todas las tools instaladas y marca `missing` las que ya no estan
    (borradas por fuera de AtlasGeo)."""
    cards = iter_tools()
    for card in cards:
        references.register(brain_reference(card))
    servers = {c["server"] for c in cards} | {n["meta"]["server"] for n in references.nodes(
        kind="tool", include_missing=True, where=_is_toolbox_node)}
    missing = 0
    for server in sorted(servers):
        references.reconcile(server, [c["name"] for c in cards if c["server"] == server], where=_is_toolbox_node)
        missing += len(references.nodes(server, kind="tool", include_missing=True,
                                        where=lambda n: _is_toolbox_node(n) and n["meta"].get("missing")))
    return {"tools": len(cards), "missing": missing}


def card_for_call(call: str, arguments: dict[str, Any] | None) -> dict[str, Any] | None:
    """La tool de la caja que ejecuta esta llamada nativa (run_processing('atlasgeoai:x'), run_arcpy_tool...)."""
    key = RUN_ARGS.get(call)
    args = arguments or {}
    if key is None or str(args.get("toolbox") or "atlasgeoai").lower() != "atlasgeoai":
        return None
    value = str(args.get(key) or "")
    return next((c for c in iter_tools() if c.get("run_tool") == call and value in (c["name"], c["tool_id"])), None)


def record_use(call: str, arguments: dict[str, Any] | None, *, error: str | None = None,
               duration_s: float | None = None) -> None:
    """Una tool de la caja se ejecuto (`error` None = funciono): su linaje, su error (si fallo) en el cerebro y la metrica de
    reutilizacion."""
    card = card_for_call(call, arguments)
    if card is None:
        return
    from atlasgeo_ai.tools import script_registry

    params = {k: v for k, v in (arguments or {}).items() if k not in (RUN_ARGS[call], "toolbox")}
    references.record_run(card["server"], card["name"], ok=error is None, params=params, error=error,
                          duration_s=duration_s)
    script_registry.record_run(card["name"], card["server"], success=error is None)
