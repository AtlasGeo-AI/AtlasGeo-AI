# ==============================================================================
# SCRIPT_ID: gateway_local_tools
# DESCRIPTION: Herramientas locales del gateway:
#   Fase 2 (Sandbox de Validación):
#   - validate_script: ejecuta código Python en el sandbox aislado, devuelve el
#     feedback (exit_code/stdout/stderr/error) para el bucle de autocorrección y,
#     si save=True y exit_code==0, persiste el script en la carpeta de scripts de la Biblioteca.
#   - list_generated_scripts: lista los scripts persistidos por servidor.
#   Fase 3 (Memoria en Obsidian):
#   - ensure_vault_structure: crea la estructura AtlasGeo AI/{Logs,Scripts,Memoria,Docs}.
#   - log_execution: linaje de una tarea al registro + su leccion o error al cerebro.
#   - ingest_document: convierte un archivo a markdown y lo parte en notas pequeñas.
#   - read_memory: devuelve las lecciones, errores y scripts recientes del cerebro (los trabajos no).
#   validate_script con save=True también crea la ficha del script en el vault.
# INPUTS: {"router": "Router", "sandbox": "Sandbox", "vault": "VaultManager", "logger": "Logger"}
# OUTPUTS: {"list[(Tool, handler)]": "tools locales para router.register_local"}
# DEPENDENCIES: [mcp, gateway.sandbox, gateway.vault, gateway.config]
# ==============================================================================

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mcp.types import Tool

from atlasgeo_ai.brain import references
from atlasgeo_ai.executor.ast_inspector import inspect as ast_inspect
from atlasgeo_ai.executor.ast_inspector import warnings_for as ast_warnings
from atlasgeo_ai.executor.sandbox import Sandbox, check_contract_header, parse_contract_header
from atlasgeo_ai.gateway import tool_results
from atlasgeo_ai.gateway import lazy_catalog
from atlasgeo_ai.gateway import gdb, global_guard, postgis
from atlasgeo_ai.gateway import spatial
from atlasgeo_ai.gateway import workspace
from atlasgeo_ai.gateway import workspace_gate
from atlasgeo_ai.gateway.vault import VaultManager
from atlasgeo_ai.tools.script_registry import style_only_reason

from atlasgeo_ai.tools import biblioteca, internal_call, workflow_args
from atlasgeo_ai.gateway.local_tool_schemas import (  # noqa: F401  (contratos extraidos; se re-exportan)
    ALLOWED_SERVERS,
    VALIDATE_SCRIPT_SCHEMA,
    RUN_SCRIPT_SCHEMA,
    FIND_TOOL_SCHEMA,
    ATLAS_SERVERS_SCHEMA,
    ATLAS_DESCRIBE_SCHEMA,
    ATLAS_CALL_SCHEMA,
    LIST_SCRIPTS_SCHEMA,
    LIST_COMPONENTS_SCHEMA,
    LIST_SKILLS_SCHEMA,
    READ_SKILL_SCHEMA,
    LOG_EXECUTION_SCHEMA,
    INGEST_DOCUMENT_SCHEMA,
    DISTILL_DOCUMENT_SCHEMA,
    SAVE_TO_BRAIN_SCHEMA,
    ENSURE_VAULT_SCHEMA,
    READ_MEMORY_SCHEMA,
    GATEWAY_HEALTH_SCHEMA,
    MEMORY_SEARCH_SCHEMA,
    BRAIN_SEARCH_SCHEMA,
    BRAIN_READ_SCHEMA,
    BRAIN_LIST_SCHEMA,
    SPATIAL_DB_LIST_SCHEMA,
    SPATIAL_DB_SCHEMA_SCHEMA,
    SPATIAL_DB_QUERY_SCHEMA,
    SPATIAL_DB_WRITE_SCHEMA,
    SPATIAL_DB_CREATE_INDEX_SCHEMA,
    SPATIAL_DB_EXTENT_SCHEMA,
    DB_CREATE_SCHEMA,
    DB_EXTRACT_LAYER_SCHEMA,
    DB_SAVE_LAYERS_SCHEMA,
    GEOMETRY_PREFLIGHT_SCHEMA,
    POSTGIS_LIST_SCHEMA,
    POSTGIS_SCHEMA_SCHEMA,
    POSTGIS_QUERY_SCHEMA,
    DB_MIGRATE_SCHEMA,
    ENABLE_EXTENSION_SCHEMA,
    ATLASGEO_EXPERTS_SCHEMA,
    ATLASGEO_PATHS_SCHEMA,
    RELOAD_SCHEMA,
    BIBLIOTECA_FIND_SCHEMA,
    RESOLVE_RESOURCE_SCHEMA,
    EMPTY_SCHEMA,
    JOB_CONFIRMATION_SCHEMA,
    JOB_WATCH_SCHEMA,
    WORKFLOW_INFO_SCHEMA,
    WORKFLOW_LIST_SCHEMA,
    WORKFLOW_RUN_SCHEMA,
    WORKFLOW_SAVE_SCHEMA,
    WORKFLOW_CANVAS_SCHEMA,
    WORKFLOW_JOB_SCHEMA,
    WORKFLOW_VALIDATE_SCHEMA,
    WORKSPACE_LIST_SCHEMA,
    WORKSPACE_CATALOG_SCHEMA,
    WORKSPACE_REFRESH_SCHEMA,
    WORKSPACE_SELECT_SCHEMA,
    WORKSPACE_CREATE_SCHEMA,
)

# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------

def _error(message: str) -> dict[str, Any]:
    return {"isError": True, "content": [{"type": "text", "text": message}]}


MAX_TIMEOUT = 300  # igual que el 'maximum' del schema de validate_script


def _clamp_timeout(value: Any, default: Any) -> Any:
    try:
        t = float(value) if value else 0.0
    except (TypeError, ValueError):
        t = 0.0
    if t <= 0:
        return default
    return min(t, MAX_TIMEOUT)


def _safe_script_id(script_id: Any) -> str:
    """Misma regla que script_registry.persist_reusable/find_script; '' si queda vacio."""
    return re.sub(r"[^A-Za-z0-9_\-]", "_", str(script_id or "")).strip("_")


internal_call.ensure_key()     # canal interno gateway -> servidores (lo heredan al lanzarse; el LLM no lo ve)


def _internal_reason(code: str, text: str) -> str:
    """`reason` firmado (HMAC del codigo) para las llamadas internas del gateway a un servidor."""
    return internal_call.sign(code, text)





async def _jbegin(orch, job, name: str):
    """Abre un paso del Job (F1); no-op si el gateway no pasó orquestador."""
    if orch is None or job is None:
        return None
    st = orch.add_step(job, name)
    await orch.start_step(job, st)
    return st


async def _jend(orch, job, st, status: str, detail: str = "") -> None:
    if orch is None or job is None or st is None:
        return
    await orch.finish_step(job, st, status, detail[:300])


async def _tracked(orch, name: str, fn, **kw):
    """Ejecuta ``fn(job)`` como Job visible en el workflow (o directo sin orquestador)."""
    if orch is None:
        return await fn(None)
    return await orch.track(name, fn, **kw)


def _scripts_root() -> Path | None:
    """Carpeta de scripts elegida en la Biblioteca (None si el usuario aun no la eligio)."""
    return biblioteca.scripts_dir()


def _persist_script(
    code: str,
    script_id: str,
    server: str,
    result,
    logger: Any,
) -> dict[str, Any]:
    """Guarda el script validado en la carpeta de scripts de la Biblioteca (<carpeta>/<server>/) y deja su referencia
    en el cerebro (el codigo no se copia: vive en su archivo). Sin carpeta elegida no guarda y lo dice."""
    root = _scripts_root()
    if root is None:
        return {"saved": False, "error": biblioteca.NO_SCRIPTS_FOLDER}
    dest_dir = root / server
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{script_id}.py"
    from atlasgeo_ai.tools import script_registry

    previous = script_registry.archive_previous(dest, code)
    dest.write_text(code, encoding="utf-8")

    outputs = []
    if result.produced_files and result.workdir:
        out_dir = dest_dir / "outputs"
        out_dir.mkdir(parents=True, exist_ok=True)
        workdir = Path(result.workdir)
        for item in result.produced_files:
            src = workdir / item["path"]
            if src.is_file():
                target = out_dir / Path(item["path"]).name
                target.write_bytes(src.read_bytes())
                outputs.append(str(target))

    saved = {"path": str(dest), "outputs": outputs, "server": server}
    if previous is not None:
        saved["replaced_version"] = str(previous)
    with contextlib.suppress(Exception):
        script_registry.record_created(script_id, server, replaced=previous is not None)
    logger.info("[sandbox] script '%s' persistido en %s", script_id, dest)
    try:
        saved["brain"] = script_registry.remember(dest, server)
    except Exception as exc:  # noqa: BLE001 - el script ya quedo en disco; se avisa, no se oculta
        logger.warning("[sandbox] no se pudo registrar '%s' en el cerebro: %s", script_id, exc)
        saved["brain_error"] = str(exc)
    return saved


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


def _not_a_tool(spec: ToolboxServer) -> str:
    return (f"No se guardo: no es una tool. Para reutilizar un proceso, escribelo como tool de la caja AtlasGeo-AI de "
            f"{spec.label} ({spec.tool_shape}, plantilla: {spec.template_tool}) y validalo con save=true y "
            "test_parameters. Si solo dejo una leccion, registrala corta con log_execution(memory_note=...).")


def _code_failed(res: Any) -> bool:
    """Error del router o del servidor (algunos responden {status: error|rejected} sin marcar isError)."""
    if tool_results.is_error(res):
        return True
    with contextlib.suppress(json.JSONDecodeError, TypeError):
        return json.loads(tool_results.text(res) or "{}").get("status") in ("error", "rejected")
    return False


async def _save_toolbox_tool(router, vault, server: str, script: str, script_id: str, args: dict[str, Any], orch,
                             job) -> dict[str, Any]:
    """El servidor del programa valida la tool y la instala en su caja AtlasGeo-AI; aqui se deja su referencia en el
    cerebro y en la metrica de uso. El codigo no se copia al cerebro: vive en la caja."""
    from atlasgeo_ai.tools import script_registry, tool_parameters, tool_registry

    spec = TOOLBOX_SERVERS[server]
    nonstandard = tool_parameters.standard_problem(script, script_id, server)
    if nonstandard:                      # sin los parametros a la vista nadie podria probarla ni reutilizarla
        report = {"saved": False, "error": nonstandard,
                  "feedback": f"Corrige la declaracion de los parametros (plantilla: {spec.template_tool}) y repite."}
        return {"isError": True, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}
    st = await _jbegin(orch, job, f"Validar tool de {spec.label}")
    res = await router.call_tool(spec.save_tool, {
        "code": script, "tool_name": script_id, "test_parameters": args.get("test_parameters") or {},
        "overwrite": bool(args.get("overwrite", False)),
        "reason": _internal_reason(script, "validate_script guarda una tool de la caja AtlasGeo-AI"),
    })
    try:
        report = json.loads(tool_results.text(res) or "{}")
    except json.JSONDecodeError:
        report = {"saved": False, "error": tool_results.text(res)}
    saved = bool(report.get("saved")) and not tool_results.is_error(res)
    await _jend(orch, job, st, "success" if saved else "error", report.get("tool_id") or str(report.get("error", ""))[:200])
    if saved:
        card = report.get("card") or {}
        with contextlib.suppress(Exception):
            script_registry.record_created(card.get("name", script_id), server, replaced="replaced_version" in report)
        with contextlib.suppress(Exception):
            report["brain"] = tool_registry.remember(card.get("name", script_id), server)
        notice = references.description_notice(card.get("description", ""), spec.description_hint)
        if notice:
            report["aviso_descripcion"] = notice
        report["feedback"] = f"Tool guardada: reutilizala con {card.get('run_with', '')}"
    else:
        report["feedback"] = ("PILAR 1 (autocorreccion): corrige la tool segun el error (o completa test_parameters) y "
                              "vuelve a llamar validate_script. No se instala hasta que funcione.")
    return {"isError": not saved, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}


async def _handle_validate_script(
    router, sandbox: Sandbox, vault: VaultManager | None, args: dict[str, Any],
    orch=None, job=None,
) -> dict[str, Any]:
    script = args.get("script")
    raw_id = args.get("script_id")
    if not script or not raw_id:
        return _error("[gateway] validate_script requiere 'script' y 'script_id'")
    script_id = _safe_script_id(raw_id)
    if not script_id:
        return _error(
            "[gateway] validate_script: 'script_id' invalido (usa letras, numeros, '_' o '-'; ej. ndvi_landsat)"
        )

    st = await _jbegin(orch, job, "Inspección AST")
    violations = ast_inspect(script)
    detalle = "; ".join(v.message for v in violations)
    await _jend(orch, job, st, "error" if violations else "success", detalle)
    if violations:
        return _error(
            f"[gateway] AST inspector bloqueó '{script_id}': {len(violations)} "
            f"violación(es) de seguridad ({detalle}). Reescribe el script sin usar "
            "llamadas del sistema/eval/exec/imports dinámicos."
        )

    server = args.get("server") or "executor"
    if server not in ALLOWED_SERVERS:
        server = "executor"
    timeout = _clamp_timeout(args.get("timeout"), sandbox.default_timeout)
    save = bool(args.get("save", False))
    keep_sandbox = bool(args.get("keep_sandbox", False))

    # Programas con caja AtlasGeo-AI: con save=true y una tool se guarda en la caja; el resto del codigo se ejecuta
    # en el programa (abierto o sin ventana) pero no se guarda.
    spec = TOOLBOX_SERVERS.get(server)
    if spec is not None:
        if save and spec.tool_mark in script:
            return await _save_toolbox_tool(router, vault, server, script, script_id, args, orch, job)
        if spec.run_code_tool is None:
            if save:
                return _error(f"[gateway] {_not_a_tool(spec)}")
            server = "executor"          # el programa no ejecuta codigo suelto: se prueba en el sandbox local
    if spec is not None and spec.run_code_tool is not None:
        st = await _jbegin(orch, job, f"Ejecución en {spec.label}")
        code_args = {"code": script}
        if spec.code_takes_reason:
            code_args["reason"] = _internal_reason(script, f"validate_script ejecuta el script en {spec.label}")
        code_result = await router.call_tool(spec.run_code_tool, code_args)
        is_error = _code_failed(code_result)
        text = tool_results.text(code_result)
        await _jend(orch, job, st, "error" if is_error else "success", text[:200] if is_error else "")
        payload: dict[str, Any] = {
            "success": not is_error,
            "output": text or str(code_result),
            "note": f"validado con {spec.label} ({spec.run_code_tool}); el sandbox local no aplica",
        }
        if save:
            payload["not_saved"] = _not_a_tool(spec)
        return {
            "isError": is_error,
            "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
        }

    st = await _jbegin(orch, job, "Sandbox")
    result = await sandbox.run_python(
        script,
        script_id=script_id,
        args=args.get("args") or [],
        timeout=timeout,
        env_extra=args.get("env"),
    )
    await _jend(orch, job, st, "success" if result.success else "error",
                "" if result.success else (result.error or (result.stderr or "")[-200:]))

    payload: dict[str, Any] = {}
    try:
        payload = result.to_dict()
        code_warnings = ast_warnings(script)
        if code_warnings:
            payload["avisos_seguridad"] = code_warnings
        payload["feedback"] = (
            "PILAR 1 (autocorrección): si success=false, corrige el script según stderr/error y "
            "vuelve a llamar validate_script. No se persiste hasta que exit_code == 0."
        )

        style_note = style_only_reason(script, script_id, parse_contract_header(script).get("DESCRIPTION", ""))
        if result.success and save and style_note:
            payload["not_saved"] = style_note
        elif result.success and save:
            st = await _jbegin(orch, job, "Persistir script")
            payload["contract_warnings"] = check_contract_header(script)
            with contextlib.suppress(Exception):
                from atlasgeo_ai.tools import script_registry

                similar = script_registry.find_similar(
                    script_id, parse_contract_header(script).get("DESCRIPTION", ""), _scripts_root()
                )
                if similar:
                    payload["similar_existing"] = similar
                    payload["similar_hint"] = (
                        "Ya existen scripts parecidos: la próxima vez reutilízalos con "
                        "run_generated_script(script_id) en vez de reescribir."
                    )
            payload["saved"] = _persist_script(script, script_id, server, result, sandbox.logger)
            notice = references.description_notice(parse_contract_header(script).get("DESCRIPTION", ""),
                                                   "linea `# DESCRIPTION:` de la cabecera")
            if notice:
                payload["aviso_descripcion"] = notice
            await _jend(orch, job, st, "success", payload["saved"]["path"])

        if vault is not None:
            with contextlib.suppress(Exception):
                payload["memory"] = vault.log_execution(
                    task=f"validar_script:{script_id}",
                    status="ok" if result.success else "error",
                    summary=(
                        f"Validación de '{script_id}' en sandbox ({server}). "
                        f"exit_code={result.exit_code}. "
                        + ("Script persistido." if payload.get("saved") else "Sin persistir.")
                    ),
                    params={"server": server, "timeout": timeout, "save": save},
                    duration_seconds=getattr(result, "duration", None),
                    tags=["validacion", server],
                    script_id=script_id, server=server,
                )
    finally:
        # Tambien si persistir o registrar falla: la carpeta del sandbox no se queda en %TEMP%.
        if not keep_sandbox and result.workdir:
            sandbox.clean_session_dir(Path(result.workdir))
            payload["workdir"] = "(sandbox limpio)"

    outputs = (payload.get("saved") or {}).get("outputs") or []
    return {
        "isError": False,
        "output_files": outputs,
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
    }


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
    from atlasgeo_ai.tools.capabilities import search_tokens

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
    from atlasgeo_ai.gateway import lazy_catalog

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


async def _handle_run_script(
    router, sandbox: Sandbox, vault: VaultManager | None, args: dict[str, Any], orch=None, job=None
) -> dict[str, Any]:
    """Ejecuta un script YA guardado por su id (sin reenviar el código: ahorra tokens)."""
    from atlasgeo_ai.tools import script_registry

    script_id = args.get("script_id")
    if not script_id:
        return _error("[gateway] run_generated_script requiere 'script_id' (ver list_generated_scripts)")

    st = await _jbegin(orch, job, "Cargar script")
    entry = script_registry.find_script(script_id, _scripts_root(), args.get("server"))
    if entry is None:
        from atlasgeo_ai.tools import tool_registry

        card = tool_registry.find(script_id)
        await _jend(orch, job, st, "error", "tool AtlasGeo" if card else "no existe")
        if card is not None:
            return _error(f"[gateway] '{script_id}' es una tool del toolbox AtlasGeo-AI: ejecutala con {card.get('run_with')}")
        return _error(
            f"[gateway] no existe el script '{script_id}'. Usa list_generated_scripts(query=...) "
            "para ver los disponibles; si falta, créalo con validate_script(save=true)."
        )
    if str(entry["path"]).lower().endswith(".js"):
        await _jend(orch, job, st, "error", "javascript")
        return _error(
            f"[gateway] '{script_id}' es JavaScript, una plantilla de referencia del Code Editor de Earth Engine: no se "
            f"ejecuta aqui. {_GEE_TEMPLATE_HINT} (Para editarla a mano: {entry['path']})."
        )
    code = Path(entry["path"]).read_text(encoding="utf-8")
    await _jend(orch, job, st, "success", f"{entry['origin']}:{entry['path']}")

    st = await _jbegin(orch, job, "Inspección AST")
    violations = ast_inspect(code)
    await _jend(orch, job, st, "error" if violations else "success", "; ".join(v.message for v in violations))
    if violations:
        return _error(f"[gateway] el script '{script_id}' no pasa la inspección de seguridad: "
                      + "; ".join(v.message for v in violations))

    server = entry["server"] if entry["server"] in ALLOWED_SERVERS else "executor"
    timeout = _clamp_timeout(args.get("timeout"), sandbox.default_timeout)
    started = time.monotonic()
    if server == "qgis":
        st = await _jbegin(orch, job, "Ejecución PyQGIS")
        qres = await router.call_tool("run_qgis_code", {"code": code, "reason": _internal_reason(code, "run_generated_script ejecuta un script ya validado")})
        ok = not tool_results.is_error(qres)
        text = tool_results.text(qres)
        failure = "" if ok else text
        await _jend(orch, job, st, "success" if ok else "error", failure[:200])
        payload: dict[str, Any] = {"success": ok, "output": text}
    else:
        st = await _jbegin(orch, job, "Sandbox")
        result = await sandbox.run_python(
            code, script_id=script_id, args=args.get("args") or [], timeout=timeout,
            env_extra=args.get("env"),
        )
        ok = bool(result.success)
        failure = "" if ok else (result.error or (result.stderr or "")[-200:])
        await _jend(orch, job, st, "success" if ok else "error", failure)
        payload = result.to_dict()
        if result.workdir:
            sandbox.clean_session_dir(Path(result.workdir))
            payload["workdir"] = "(sandbox limpio)"
    with contextlib.suppress(Exception):
        script_registry.record_run(script_id, server, success=ok)
    with contextlib.suppress(Exception):       # linaje y, si fallo, su error en el cerebro: nunca cambian la respuesta
        references.record_run(entry["server"], entry["script_id"], ok=ok, params={"args": args.get("args")},
                              error=failure or None, duration_s=time.monotonic() - started)
    payload["reused_script"] = {"script_id": script_id, "origin": entry["origin"]}
    # Sandbox: el fallo viaja en payload["success"] (bucle de autocorreccion); el error del backend QGIS es isError.
    return {"isError": server == "qgis" and not ok, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_learning_stats(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools.script_registry import learning_stats

    return {"isError": False, "content": [{"type": "text", "text": json.dumps(learning_stats(), indent=2, ensure_ascii=False)}]}


_GEE_TEMPLATE_HINT = (
    "Los analisis de Earth Engine se ejecutan con sus tools, no con run_generated_script: gee_run_code(script_id, "
    "params) vuelve a correr un script del Code Editor; si deja la imagen en EXPORT, gee_preview la "
    "muestra en el mapa y la seccion Exportar de gee_run_code la descarga"
)


def _is_gee_template(e: dict[str, Any]) -> bool:
    return e.get("server") == "gee" or str(e["script_id"]).startswith("gee_") or str(e.get("path", "")).lower().endswith(".js")


async def _handle_list_scripts(args: dict[str, Any]) -> dict[str, Any]:
    """Catálogo de scripts reutilizables (runtime + cerebros) con su contrato, para el
    check-first: el LLM decide si reutilizar sin abrir cada archivo. Con ``query``
    filtra y ordena por coincidencia. Reutilizar = run_generated_script(script_id)."""
    from atlasgeo_ai.tools import script_registry

    server = args.get("server")
    words = [w for w in str(args.get("query") or "").lower().split() if w]
    listing: dict[str, list[dict[str, Any]]] = {}
    rows: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for e in script_registry.iter_scripts(_scripts_root(), server=server):
        c = e["contract"]
        entry = {
            "script_id": e["script_id"],
            "origin": e["origin"],
            "description": c.get("DESCRIPTION", ""),
            "inputs": c.get("INPUTS", ""),
            "outputs": c.get("OUTPUTS", ""),
            "dependencies": c.get("DEPENDENCIES", ""),
        }
        score = 0
        if words:
            haystack = " ".join([e["script_id"], *[str(v) for v in entry.values()]]).lower()
            score = sum(haystack.count(w) for w in words)
            if score == 0:
                continue
        if _is_gee_template(e):  # plantilla para el Code Editor: la forma de ejecutarlo es la tool de GEE
            entry["reference_only"] = True
            entry["run_with"] = "gee_run_code(script_id) | gee_preview | gee_export (no run_generated_script)"
        rows.setdefault(e["server"], []).append((score, entry))
    tools = _atlasgeo_tools_listing(str(args.get("query") or ""), server)
    if tools:
        listing[ATLASGEO_TOOLS_KEY] = tools
    for srv in sorted(rows):
        items = sorted(rows[srv], key=lambda r: -r[0])
        listing[srv] = [it for _, it in items]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(listing, indent=2, ensure_ascii=False)}]}


ATLASGEO_TOOLS_KEY = "toolbox_atlasgeo"


def _atlasgeo_tools_listing(query: str, server: str | None) -> list[dict[str, Any]]:
    """Tools del toolbox AtlasGeo-AI (todas, o las que encajan con `query`): se ejecutan con su `run_with`."""
    from atlasgeo_ai.tools import tool_registry

    cards = [c for _, c in tool_registry.search(query, server)] if query.strip() else tool_registry.iter_tools(server)
    return [tool_registry.summary(c) for c in cards]


async def _handle_list_components(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.gateway.discovery import discover_components

    tipo = args.get("tipo") or "todos"
    origen = args.get("origen") or "todos"
    inventario = discover_components()

    def _filtrar(componentes: dict) -> dict:
        if origen == "todos":
            return componentes
        return {
            name: meta
            for name, meta in componentes.items()
            if meta.get("origen") == origen
        }

    payload = {}
    if tipo in ("mcps", "todos"):
        payload["mcps"] = _filtrar(inventario.get("mcps", {}))
    if tipo in ("skills", "todos"):
        payload["skills"] = _filtrar(inventario.get("skills", {}))
    payload["_nota"] = (
        "origen 'builtin' = de fábrica (atlasgeo_ai/builtin_mcps|builtin_skills); "
        "origen 'user' = skills del perfil del usuario (~/.atlasgeo/skills). "
        "Protocolo check-first: reutiliza lo existente antes de crear."
    )
    return {
        "isError": False,
        "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
    }


async def _handle_list_skills(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import skills

    return _json(skills.list_all())


async def _handle_read_skill(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import skills

    result = skills.read(args.get("skill_path", ""))
    return _error(result["error"]) if "error" in result else _json(result)


async def _handle_ensure_vault(vault: VaultManager, args: dict[str, Any]) -> dict[str, Any]:
    report = vault.ensure_structure()
    return {
        "isError": False,
        "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}],
    }


def _rescan_focus_workspace_sync() -> str:
    """Reescanea el workspace en foco para que el catalogo refleje los archivos que dejo la tarea.

    Best-effort: cualquier fallo (sin workspace, carpeta ausente...) se informa en una linea y NUNCA hace fallar a
    ``log_execution``. Devuelve '' si no hay nada que reescanear."""
    try:
        from atlasgeo_ai.gateway.workspace import focus_workspace
        from atlasgeo_ai.tools import resources

        name = focus_workspace()
        if not name:
            return ""
        rep = resources.rescan_workspace(name)
        if rep.get("estado") == "no_registrado":
            return ""
        return f"Workspace '{name}' reescaneado: {rep.get('counts', {})}"
    except Exception as exc:  # noqa: BLE001 - el reescaneo es un extra, no puede romper el registro
        return f"(No se pudo reescanear el workspace: {exc})"


async def _handle_log_execution(vault: VaultManager, args: dict[str, Any]) -> dict[str, Any]:
    try:
        note = vault.log_execution(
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
        f"Linaje registrado (REGLA 3.1). Cerebro: {note}."
    )
    # log_execution es lo ULTIMO de cada tarea: aqui se reescanea el workspace para que el catalogo vea lo generado.
    rescan = await asyncio.to_thread(_rescan_focus_workspace_sync)
    if rescan:
        text += f"\n{rescan}"
    return {"isError": False, "content": [{"type": "text", "text": text}]}


async def _handle_ingest_document(vault: VaultManager, args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools.ingest import IngestError, ingest_file

    try:
        report = await asyncio.to_thread(
            ingest_file,
            args["file_path"],
            destino=args.get("destino", "auto"),
            name=args.get("doc_name"),
            vault=vault,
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


async def _handle_read_memory(vault, args: dict[str, Any]) -> dict[str, Any]:
    """Lo último que AtlasGeo aprendió (lecciones, ejecuciones, scripts) desde el cerebro."""
    result = vault.read_recent(int(args.get("limit", 10)))
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(result, indent=2, ensure_ascii=False)}]}


async def _handle_gateway_health(router, args: dict[str, Any]) -> dict[str, Any]:
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(router.health(), indent=2, ensure_ascii=False)}]}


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


def _cell(value: Any) -> Any:
    """Valor JSON-serializable de una celda (tipos no basicos -> texto; bytes -> hex, p. ej. EWKB)."""
    if isinstance(value, (str, int, float, bool, type(None))):
        return value
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    return str(value)


def _rows_to_serializable(res: dict[str, Any]) -> dict[str, Any]:
    """Filas -> listas de valores en el orden de `columns`.

    SpatiaLite entrega filas como secuencias; PostGIS (asyncpg) como diccionarios {columna: valor}. Iterar un
    diccionario da sus CLAVES: antes el LLM recibia los nombres de las columnas en lugar de los valores."""
    columns = list(res.get("columns", []))
    rows: list[list[Any]] = []
    for row in res.get("rows", []):
        if isinstance(row, dict):
            values = [row.get(c) for c in columns] if columns else list(row.values())
        else:
            values = list(row)
        rows.append([_cell(c) for c in values])
    return {"columns": columns, "rows": rows, "truncated": res.get("truncated", False)}


async def _handle_spatial_dbs(args: dict[str, Any]) -> dict[str, Any]:
    detail = bool(args.get("detail", True))
    dbs = spatial.registered_dbs()
    payload: dict[str, Any] = {
        "spatialite_dll": spatial.spatialite_enabled(),
        "bases_de_datos": {},
    }
    for name, entry in sorted(dbs.items()):
        p = Path(entry["path"])
        es_gdb = gdb.is_gdb(p)
        info: dict[str, Any] = {"path": str(p), "existe": p.is_file() or es_gdb}
        if not p.exists():
            info["aviso"] = "El archivo/carpeta no existe en disco: se movio o se borro. Actualiza la ruta o quita el registro."
        elif es_gdb:
            info["tipo"] = "geodatabase (solo lectura, sin ATTACH)"
        elif p.is_dir():
            info["aviso"] = "Es una carpeta, no un archivo SpatiaLite/GeoPackage: usa db_migrate o QGIS gdal:convertformat."
        if detail and info["existe"]:
            with contextlib.suppress(Exception):
                info["tablas"] = await spatial.list_tables(str(p))
            with contextlib.suppress(Exception):
                info["capas"] = await spatial.list_layers(str(p))
        payload["bases_de_datos"][name] = info

    # Solo workspaces ACTIVOS: son los unicos cuyas BDs puede abrir spatial.resolve_db_path (confinamiento).
    for name, full in sorted(spatial.workspace_dbs().items()):
        payload["bases_de_datos"][name] = {
            "path": full,
            "existe": Path(full).is_file(),
            "workspace": name.split(":", 1)[0],
        }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_schema(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        table = args.get("table")
        if table:
            payload = {
                "db": args["db"],
                "tabla": table,
                "esquema": await spatial.table_schema(db_path, table),
            }
        else:
            payload = {
                "db": args["db"],
                "tablas": await spatial.list_tables(db_path),
                "capas_vectoriales": await spatial.list_layers(db_path),
            }
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_schema fallo: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


MAX_WRITE_STATEMENTS = 20


async def _handle_spatial_db_write(args: dict[str, Any]) -> dict[str, Any]:
    """CRUD de SpatiaLite/GeoPackage con el mismo guardian que PostGIS: borrar o sobrescribir exige confirmacion."""
    from atlasgeo_ai.executor.sql_guard import SQLConfirmationRequired, SQLGuardError, split_statements, validate_write

    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    confirm = bool(args.get("confirm_destructive"))
    is_global = spatial.is_global_db(db_path)
    if is_global and not args.get("confirm_global_write"):
        return _error(global_guard.refusal("spatial_db_write", str(args["db"]), "cambiaras"))
    try:
        statements = split_statements(str(args.get("sql") or ""), "sqlite")
        if not statements:
            return _error("[gateway] spatial_db_write: el SQL esta vacio.")
        if len(statements) > MAX_WRITE_STATEMENTS:
            return _error(f"[gateway] spatial_db_write: maximo {MAX_WRITE_STATEMENTS} sentencias por llamada.")
        for stmt in statements:                      # nada se ejecuta si alguna es rechazada
            validate_write(stmt, "sqlite", confirm_destructive=confirm)
    except SQLConfirmationRequired as exc:
        return _error(
            f"[gateway] spatial_db_write NO se ejecuto: {exc.operation} borra o sobrescribe datos. Pide confirmacion "
            "explicita al usuario (que se borrara y de que tabla) y, solo si la da, repite con confirm_destructive=true."
        )
    except SQLGuardError as exc:
        return _error(f"[gateway] spatial_db_write rechazada: {exc.reason}")
    respaldo: dict[str, Any] | None = None
    if is_global:                                    # escritura global confirmada: respaldo previo + auditoria
        respaldo = await global_guard.backup(db_path)
        global_guard.audit("spatial_db_write", db=str(args["db"]), path=db_path, sql=str(args.get("sql") or ""), respaldo=respaldo)
    affected: list[int | None] = []
    for number, stmt in enumerate(statements, 1):
        try:
            res = await spatial.query(db_path, stmt, is_select=False, confirm_destructive=confirm)
        except Exception as exc:  # noqa: BLE001
            return _error(
                f"[gateway] spatial_db_write fallo en la sentencia {number} de {len(statements)}: {exc}. "
                f"Ya aplicadas: {number - 1}."
            )
        affected.append(res.get("affected"))
    payload = {"db": args["db"], "sentencias": len(statements), "filas_afectadas": affected}
    if respaldo is not None:
        payload["respaldo"] = respaldo
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}


async def _handle_spatial_db_query(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        # El SQL se pasa tal cual: sql_guard (dentro de spatial.query) normaliza comentarios y valida UNA sentencia
        # de lectura; reemplazar saltos de linea aqui convertiria un `-- comentario` en un comentario que se
        # come el resto de la consulta.
        res = await spatial.query(
            db_path,
            args["sql"],
            tuple(args.get("params") or []),
            is_select=True,
            limit=args.get("limit", 20),
            attach=args.get("attach") or None,
        )
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_query fallo: {exc}")
    payload = _rows_to_serializable(res)
    payload["db"] = args["db"]
    payload["spatialite_disponible"] = spatial.spatialite_enabled()
    if not spatial.spatialite_enabled() and (
        "ST_" in args["sql"].upper()
    ):
        payload["aviso"] = "mod_spatialite no encontrado; ejecuta 'atlasgeo install spatialite' o define MOD_SPATIALITE."
    return {
        "isError": False,
        "content": [
            {"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}
        ],
    }


async def _handle_spatial_db_create_index(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    respaldo = None
    if spatial.is_global_db(db_path):
        if not args.get("confirm_global_write"):
            return _error(global_guard.refusal("spatial_db_create_index", str(args["db"]), "indexaras"))
        respaldo = await global_guard.backup(db_path)
        global_guard.audit("spatial_db_create_index", db=str(args["db"]), path=db_path, table=args.get("table"),
                           column=args.get("column"), respaldo=respaldo)
    try:
        if args.get("spatial"):
            payload = await spatial.create_spatial_index(db_path, args["table"], args["column"])
        else:
            payload = await spatial.create_index(db_path, args["table"], args["column"])
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_create_index fallo: {exc}")
    payload["db"] = args["db"]
    if respaldo is not None:
        payload["respaldo"] = respaldo
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_spatial_db_extent(args: dict[str, Any]) -> dict[str, Any]:
    try:
        db_path = spatial.resolve_db_path(args["db"])
    except ValueError as exc:
        return _error(f"[gateway] {exc}")
    try:
        payload = await spatial.layer_extent(db_path, args["table"], args.get("geom_column", "geom"))
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] spatial_db_extent fallo: {exc}")
    payload["db"] = args["db"]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _focus_workspace_info() -> dict[str, Any] | None:
    """{name, path, epsg} del workspace en foco (None si la sesion no eligio uno)."""
    return await asyncio.to_thread(workspace.workspace_info, workspace.focus_workspace())


async def _handle_db_create(args: dict[str, Any]) -> dict[str, Any]:
    """Crea (o reutiliza) una base GeoPackage/SpatiaLite/Geodatabase en outputs/ del workspace y la registra."""
    from atlasgeo_ai.tools import db_store

    target = str(args.get("target_workspace") or "").strip()
    info = await asyncio.to_thread(workspace.workspace_info, target) if target else await _focus_workspace_info()
    if info is None:
        return _error(f"[gateway] db_create: no existe el workspace '{target}'." if target else
                      "[gateway] db_create crea la base en un workspace: elige uno (workspace_select).")
    try:
        res = await asyncio.to_thread(db_store.create, str(args.get("format") or ""), str(args.get("name") or ""), info)
    except (db_store.StoreError, OSError, ValueError) as exc:
        return _error(f"[gateway] db_create: {exc}")
    return _json(res)


async def _handle_db_save_layers(args: dict[str, Any]) -> dict[str, Any]:
    """Guarda capas como tablas de una base del workspace (nunca en una base global)."""
    from atlasgeo_ai.tools import db_store

    info = await _focus_workspace_info()
    if info is None:
        return _error("[gateway] db_save_layers escribe en una base del workspace: elige uno (workspace_select).")
    try:
        res = await asyncio.to_thread(db_store.save_layers, str(args.get("db") or ""), list(args.get("layers") or []),
                                      info, confirm_destructive=bool(args.get("confirm_destructive")))
    except (db_store.StoreError, OSError, ValueError) as exc:
        return _error(f"[gateway] db_save_layers: {exc}")
    return _json(res)


async def _handle_db_extract_layer(args: dict[str, Any]) -> dict[str, Any]:
    """Subconjunto de una base registrada (local o remota) -> GeoPackage en outputs/ del workspace en foco."""
    from atlasgeo_ai.tools import layer_extract

    info = await _focus_workspace_info()
    if info is None:
        return _error("[gateway] db_extract_layer guarda la capa en un workspace: elige uno (workspace_select).")
    source = args.get("source") or ""
    name = args.get("conn") if source == "postgis" else args.get("db")
    output = ""
    if args.get("output_name"):
        output = Path(info["path"]) / layer_extract.OUTPUT_DIR / f"{layer_extract.safe_name(args['output_name'])}.gpkg"
    try:
        res = await layer_extract.extract(source, str(name or ""), str(args.get("table") or ""), info,
                                          schema=str(args.get("schema") or "public"), where=str(args.get("where") or ""),
                                          intersects=str(args.get("intersects") or ""), output=output,
                                          replace=bool(args.get("replace")))
    except (layer_extract.ExtractError, ValueError, KeyError, RuntimeError) as exc:
        return _error(f"[gateway] db_extract_layer: {exc}")
    return _json(res)


async def _handle_geometry_preflight(args: dict[str, Any]) -> dict[str, Any]:
    """Verificacion previa de solo lectura: geometrias invalidas del subconjunto + indice espacial."""
    from atlasgeo_ai.gateway import geom_preflight

    try:
        report = await geom_preflight.run(args)
    except (KeyError, ValueError, FileNotFoundError) as exc:
        return _error(f"[gateway] geometry_preflight: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] geometry_preflight fallo: {type(exc).__name__}: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False, default=str)}]}


async def _handle_postgis_list(args: dict[str, Any]) -> dict[str, Any]:
    conns = postgis.registered_conns()
    if not conns:
        return {
            "isError": False,
            "content": [{
                "type": "text",
                "text": (
                    "No hay conexiones PostGIS registradas. Configúralas con "
                    "'atlasgeo add-postgis <nombre> --host ... --user ... --password ... --db ...' "
                    "o en la Web UI ('atlasgeo ui')."
                ),
            }],
        }
    return {
        "isError": False,
        "content": [{"type": "text", "text": postgis.conns_to_json(conns)}],
    }


async def _handle_postgis_schema(args: dict[str, Any]) -> dict[str, Any]:
    conn = args["conn"]
    schema = args.get("schema", "public")
    try:
        table = args.get("table")
        if table:
            payload = {
                "conn": conn,
                "schema": schema,
                "tabla": table,
                "esquema": await postgis.table_schema(conn, table, schema),
            }
        else:
            payload = {
                "conn": conn,
                "schema": schema,
                "tablas": await postgis.list_tables(conn, schema),
                "capas_vectoriales": await postgis.list_layers(conn, schema),
            }
    except (KeyError, ValueError) as exc:
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] postgis_conn_schema fallo: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_postgis_query(args: dict[str, Any]) -> dict[str, Any]:
    conn = args["conn"]
    try:
        res = await postgis.query(
            conn,
            args["sql"],            # sql_guard (en postgis.query) normaliza comentarios y valida UNA sentencia
            tuple(args.get("params") or []),
            limit=args.get("limit", 20),
        )
    except (KeyError, ValueError) as exc:
        return _error(f"[gateway] {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] postgis_conn_query fallo: {exc}")
    payload = _rows_to_serializable(res)
    payload["conn"] = conn
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


MAX_COLUMNS_SHOWN = 12


def compact_migration_report(report: dict[str, Any], *, detail: bool = False) -> dict[str, Any]:
    """Informe de db_migrate apto para el contexto del LLM. Una tabla de 79 columnas ocupaba miles de tokens listando
    cada columna como objeto: ahora son "nombre:tipo" en una cadena (hasta 12), y en la ejecucion REAL (el plan ya se
    mostro) solo el numero de columnas. `detail=True` devuelve el informe completo."""
    if detail:
        return report
    real = report.get("dry_run") is False
    for table in report.get("tablas", []):
        cols = table.get("columnas")
        if not isinstance(cols, list):
            continue
        table["n_columnas"] = len(cols)
        if real:
            table.pop("columnas", None)
            continue
        shown = [
            f"{c['origen']}:{c['tipo']}" if c.get("origen") == c.get("destino") else f"{c['origen']}→{c['destino']}:{c['tipo']}"
            for c in cols[:MAX_COLUMNS_SHOWN]
        ]
        extra = len(cols) - len(shown)
        table["columnas"] = ", ".join(shown) + (f" (+{extra} mas)" if extra > 0 else "")
    return report


async def _handle_db_migrate(args: dict[str, Any]) -> dict[str, Any]:
    """Migra una BD espacial registrada a una conexion PostGIS (p. ej. Supabase). Python puro, por lotes."""
    from atlasgeo_ai.gateway import migrate

    try:
        report = await migrate.migrate(
            args["source"], args["target"],
            tables=args.get("tables") or None,
            where=args.get("where") or None,
            columns=args.get("columns") or None,
            schema=args.get("schema") or None,
            source_schema=args.get("source_schema") or "public",
            if_exists=args.get("if_exists") or "fail",
            dry_run=args.get("dry_run", True) is not False,
            confirm_replace=bool(args.get("confirm_replace")),
            confirm_global_write=bool(args.get("confirm_global_write")),
            enable_rls=args.get("enable_rls", True) is not False,
            limit_rows=args.get("limit_rows"),
            install_postgis=bool(args.get("install_postgis")),
        )
    except migrate.MigrationError as exc:
        return _error(f"[gateway] db_migrate: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] db_migrate fallo: {type(exc).__name__}: {exc}")
    report = compact_migration_report(report, detail=bool(args.get("detalle_columnas")))
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, ensure_ascii=False, default=str)}]}


async def _handle_enable_extension(args: dict[str, Any]) -> dict[str, Any]:
    """Estado / plan / instalacion de una extension espacial de la lista cerrada (pg_extensions.ALLOWED)."""
    from atlasgeo_ai.gateway import migrate, pg_extensions

    conn = str(args.get("conn") or "").strip()
    if not conn:
        return _error("[gateway] enable_extension: falta 'conn' (nombre de una conexion PostGIS: postgis_conn_list).")
    ext = args.get("extension")
    ui = ("El usuario tambien puede instalarla con un clic en la WebUI (Bases de datos > Extensiones) o con "
          f"`atlasgeo postgis extensions {conn}`.")
    try:
        if not ext:
            st = await pg_extensions.extension_status(conn)
            out: Any = {
                "conn": conn, "postgis": st["postgis"],
                "extensiones": [{"name": e["name"], "instalada": e["installed"], "version": e["version"],
                                 "disponible_en_servidor": e["available"], "para_que": e["desc"]}
                                for e in st["extensions"]],
                "nota": "Solo lectura. Para instalar: enable_extension(conn, extension) muestra el plan; con la "
                        "confirmacion del usuario repite con confirm_install=true. " + ui,
            }
        else:
            name = pg_extensions.check_name(ext)
            st = await pg_extensions.extension_status(conn)
            item = next(e for e in st["extensions"] if e["name"] == name)
            if item["installed"]:
                out = {"conn": conn, "extension": name, "estado": "ya instalada", "version": item["version"]}
            elif not bool(args.get("confirm_install")):
                out = {
                    "conn": conn, "extension": name, "estado": "plan (NO se instalo nada)",
                    "disponible_en_servidor": item["available"], "sql": item["sql"], "para_que": item["desc"],
                    "siguiente_paso": "Muestra este plan al usuario y, solo con su confirmacion explicita, repite con "
                                      "confirm_install=true. " + ui,
                }
            else:
                out = await pg_extensions.install_extension(conn, name)
    except migrate.MigrationError as exc:
        return _error(f"[gateway] enable_extension: {exc}")
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] enable_extension fallo: {type(exc).__name__}: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False, default=str)}]}


async def _handle_workspace_list(args: dict[str, Any]) -> dict[str, Any]:
    workspaces = workspace.list_workspaces()
    actives = workspace.active_workspaces()
    focus = workspace.focus_workspace()
    # Aislamiento por cliente: si este proceso define ATLASGEO_WORKSPACE, el LLM
    # SOLO ve ese workspace (no puede tocar los demás ni gastar tokens).
    isolated = workspace.focus_is_isolated()
    shown = {k: v for k, v in workspaces.items() if (k == focus if isolated else True)}
    payload: dict[str, Any] = {
        "workspaces_activos": actives,
        "foco": focus,
        "aislamiento": isolated,
        "workspaces": {},
    }
    for name, ws in sorted(shown.items()):
        counts = {k: v for k, v in ws.get("counts", {}).items() if v}
        payload["workspaces"][name] = {
            "path": ws["path"],
            "scanned_at": ws.get("scanned_at", ""),
            "catalogo": counts,
            "activo": bool(ws.get("active", False)) or name in actives,
        }
        if ws.get("epsg"):                       # CRS metrico de trabajo elegido por el usuario
            payload["workspaces"][name]["utm_zone"] = ws.get("utm_zone", "")
            payload["workspaces"][name]["epsg"] = ws["epsg"]
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_select(args: dict[str, Any]) -> dict[str, Any]:
    res = workspace_gate.select(args.get("name", ""))
    if res.get("estado") != "seleccionado":
        return _error(f"[gateway] workspace_select: {json.dumps(res, ensure_ascii=False)}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(res, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_create(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.paths import workspace_dir
    from atlasgeo_ai.tools import resources

    name = str(args.get("name") or "").strip()
    path = str(args.get("path") or "").strip() or str(workspace_dir() / name)
    rep = await asyncio.to_thread(
        resources.add_workspace, name, path, create=not Path(path).exists(),
        utm_zone=str(args.get("utm_zone") or ""), require_utm=True,
    )
    if rep.get("estado") in ("no_encontrado", "sin_nombre", "utm_requerida"):
        return _error(f"[gateway] workspace_create: {rep.get('detalle') or rep.get('ruta') or rep.get('estado')}")
    sel = workspace_gate.select(rep.get("workspace", name))          # queda elegido para esta sesion
    out = {"estado": "creado", "workspace": rep.get("workspace", name), "path": rep.get("path", path),
           "seleccionado": sel.get("estado") == "seleccionado"}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}]}


async def _handle_workspace_catalog(args: dict[str, Any]) -> dict[str, Any]:
    # Sin 'workspace' explícito se usa el FOCO de este proceso (ATLASGEO_WORKSPACE
    # o el primer workspace activo): el LLM no gasta tokens en otros proyectos.
    name = (args.get("workspace") or "").strip() or workspace.focus_workspace()
    if not name:
        actives = workspace.active_workspaces()
        hint = ", ".join(actives) if actives else "(activa uno en la UI Workspaces o define ATLASGEO_WORKSPACE)"
        return _error(f"[gateway] sin workspace: indica 'workspace' o usa un activo: {hint}")
    from atlasgeo_ai.tools import resources

    with contextlib.suppress(Exception):        # que el catalogo vea lo que dejaron las tareas; si falla, el guardado
        await asyncio.to_thread(resources.rescan_workspace, name)
    try:
        data = workspace.get_catalog(name)
    except (KeyError, FileNotFoundError) as exc:
        return _error(f"[gateway] {exc}")
    category = args.get("category")
    try:                                        # del LLM: "abc"/None/negativo rompian el slice o devolvian el final
        max_files = max(0, min(int(args.get("max_files", 200)), 5000))
    except (TypeError, ValueError):
        max_files = 200
    root = Path(str(data.get("path") or ""))
    raw_catalog = data.get("catalog")
    raw_catalog = raw_catalog if isinstance(raw_catalog, dict) else {}   # catalog.json corrupto pero JSON valido
    catalog: dict[str, Any] = {}
    for cat in workspace.CATEGORY_ORDER:
        files = raw_catalog.get(cat, [])
        files = [f for f in files if isinstance(f, dict) and isinstance(f.get("path"), str)] if isinstance(files, list) else []
        if category and cat != category:
            continue
        total = len(files)
        shown = [
            {"ruta": str(root / f["path"]), "rel": f["path"], "size": f.get("size", 0)}
            for f in files[:max_files]
        ]
        catalog[cat] = {"total": total, "archivos": shown}
    return {"isError": False, "content": [{"type": "text", "text": json.dumps({"workspace": name, "path": str(root), "catalogo": catalog}, indent=2, ensure_ascii=False)}]}


def _json(data: Any) -> dict[str, Any]:
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]}


async def _handle_biblioteca_list(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import biblioteca

    return _json({"carpetas": await asyncio.to_thread(biblioteca.listing),
                  "nota": "Biblioteca global (solo lectura). Busca archivos con biblioteca_find."})


async def _handle_biblioteca_find(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import biblioteca

    try:
        limit = max(1, min(int(args.get("limit", 50)), 200))
    except (TypeError, ValueError):
        limit = 50
    res = await asyncio.to_thread(biblioteca.find, args.get("texto") or "", args.get("tipo") or None,
                                  args.get("bbox"), args.get("carpeta") or None, limit)
    return _error(f"[gateway] {res['error']}") if "error" in res else _json(res)


async def _handle_workflow_list(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import workflows

    args = workflow_args.english(args)
    items = await asyncio.to_thread(workflows.listing, args.get("software") or None, args.get("text") or "")
    carpeta = await asyncio.to_thread(workflows.folder)
    return _json({"workflows": items, "carpeta_workflows": str(carpeta) if carpeta else None, "nota": "Recetas del usuario: no cambies sus parametros. workflow_info muestra "
                                              "los pasos y workflow_run los ejecuta."})


async def _handle_workflow_info(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import workflows

    args = workflow_args.english(args)
    res = await asyncio.to_thread(workflows.info, args.get("name") or "")
    return _error(f"[gateway] {res['error']}") if "error" in res else _json(res)


async def _handle_workflow_validate(args: dict[str, Any], router: Any = None) -> dict[str, Any]:
    from atlasgeo_ai.tools import workflows

    args = workflow_args.english(args)
    res = await asyncio.to_thread(workflows.validate, args.get("name") or "", args.get("state"),
                                  args.get("parameters"), args.get("tool"))
    if "error" in res:
        return _error(f"[gateway] {res['error']}")
    if res.get("software") == "atlas" and router is not None:
        extra = await asyncio.to_thread(_recipe_tool_problems, router, args.get("name") or "")
        res["problemas"] += extra
        res["valido"] = res["valido"] and not extra
    return _json(res)


def _recipe_tool_problems(router: Any, nombre: str) -> list[str]:
    """Lo que solo sabe el gateway: que cada tool de la receta exista, este en el servidor indicado y que los
    workflow_run apunten a workflows registrados de un programa (una receta no lanza otra receta)."""
    from atlasgeo_ai.tools import recipes, workflows

    data = workflows.info(nombre)
    if data.get("error") or data.get("software") != "atlas":
        return []
    try:
        recipe = recipes.load(data["path"])
    except (OSError, recipes.RecipeError) as exc:
        return [f"No se pudo leer la receta: {exc}"]
    return _recipe_tool_problems_for_recipe(router, recipe)


def _recipe_tool_problems_for_recipe(router: Any, recipe: dict[str, Any]) -> list[str]:
    from atlasgeo_ai.gateway import workflow_catalog
    from atlasgeo_ai.tools import recipes, workflows

    routes = getattr(router, "routes", None)
    clients = getattr(router, "_clients", None) or {}
    problems: list[str] = []
    for n, step in enumerate(recipe.get("steps") or [], 1):
        if isinstance(step, dict) and step.get("control"):
            continue
        if not isinstance(step, dict) or not isinstance(step.get("tool"), str):
            continue
        tool, where = step["tool"], f"paso {n} ({step.get('id')})"
        if routes is not None and tool not in routes:
            problems.append(f"{where}: la tool '{tool}' no esta en el gateway (no existe o su programa no esta "
                            "conectado: atlas_servers).")
            continue
        server = step.get("server")
        if server and routes is not None and routes.get(tool) != server and not any(
                getattr(t, "name", None) == tool for t in getattr(clients.get(server), "tools", None) or []):
            problems.append(f"{where}: la tool '{tool}' no es del servidor '{server}' (es de '{routes.get(tool)}').")
        target = workflow_args.english(step.get("arguments")).get("name")
        if tool == "workflow_run" and isinstance(target, str) and not recipes.refs(target):
            inner = workflows.info(target)
            if inner.get("error"):
                problems.append(f"{where}: no hay un workflow registrado llamado '{target}'.")
            elif inner.get("software") == "atlas":
                problems.append(f"{where}: una receta de AtlasGeo no puede lanzar otra receta ('{target}').")
    return problems + workflow_catalog.algorithm_problems(recipe)


def _canvas_base(name: str) -> tuple[dict[str, Any] | None, str]:
    """Punto de partida de una edicion en vivo: lo que el usuario ve en el editor (con sus cambios sin guardar) si
    tiene abierta esa receta; si no, la receta guardada; si no existe, una nueva."""
    from atlasgeo_ai.tools import recipes, workflow_live, workflows

    opened = workflow_live.editor_open()
    if opened and opened.get("name") == name and isinstance(opened.get("recipe"), dict):
        return opened["recipe"], "editor"
    saved = workflows.read_recipe(name)
    if not saved.get("error"):
        recipe = {k: v for k, v in saved["recipe"].items() if k not in (recipes.FORMAT_KEY, "name")}
        return recipe, "archivo"
    return None, "nueva"


async def _handle_workflow_canvas(router: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Publica borradores MCP en vivo en el lienzo AtlasGeo; guardar es una accion separada."""
    from atlasgeo_ai.tools import recipes, workflow_live, workflows

    action = args.get("action")
    if action == "open":
        opened = await asyncio.to_thread(workflow_live.editor_open)
        if not opened:
            return _json({"open": False, "nota": "El editor de workflows no esta abierto en la WebUI."})
        return _json({"open": True, **{k: opened.get(k) for k in ("name", "recipe", "dirty")}})
    if action == "begin":
        name = (args.get("name") or "").strip()
        base, origin = await asyncio.to_thread(_canvas_base, name)
        res = await asyncio.to_thread(workflow_live.begin, name, base)
        if res.get("error"):
            return _error("[gateway] " + res["error"])
        return _json({**res, "base": origin,
                      "nota": ("Editas la receta que el usuario ve en el editor: envia snapshots COMPLETOS con "
                               "action=update a partir de `recipe`." if origin != "nueva" else
                               "Receta nueva: construyela con action=update.")})
    session_id = args.get("session_id") or ""
    state = await asyncio.to_thread(workflow_live.current)
    if not state or state.get("session_id") != session_id:
        return _error("[gateway] La sesión visual no existe o ya fue reemplazada; inicia con action=begin.")
    if action == "finish":
        res = await asyncio.to_thread(workflow_live.set_status, session_id, "finished")
        return _json(res)
    if action == "update":
        recipe = args.get("recipe")
        if not isinstance(recipe, dict):
            return _error("[gateway] recipe debe ser un objeto.")
        full = {recipes.FORMAT_KEY: recipes.FORMAT_VERSION, **recipe}
        problems = await asyncio.to_thread(recipes.check, full)
        problems += await asyncio.to_thread(_recipe_tool_problems_for_recipe, router, recipe)
        res = await asyncio.to_thread(workflow_live.update, session_id, recipe, problems)
        if res.get("error"):
            return _error("[gateway] " + res["error"])
        return _json({"session_id": session_id, "revision": res.get("revision"),
                      "visible_in_atlas": True, "problemas": problems})
    recipe = state.get("recipe") or {}
    full = {recipes.FORMAT_KEY: recipes.FORMAT_VERSION, **recipe}
    problems = await asyncio.to_thread(recipes.check, full)
    problems += await asyncio.to_thread(_recipe_tool_problems_for_recipe, router, recipe)
    if action == "validate":
        return _json({"valido": not problems, "problemas": problems,
                      "session_id": session_id, "revision": state.get("revision")})
    if action == "save":
        if problems:
            return _error("[gateway] No se guardó: la receta tiene problemas de validación. " + " ".join(problems))
        res = await asyncio.to_thread(workflows.save_recipe, state["name"], recipe, bool(args.get("overwrite")))
        if res.get("error"):
            return _error("[gateway] " + res["error"] + " " + " ".join(res.get("problemas") or []))
        updated = await asyncio.to_thread(workflow_live.set_status, session_id, "saved", res)
        return _json({**res, "session": updated, "visible_in_atlas": True})
    return _error("[gateway] Acción desconocida para workflow_canvas.")


# Adaptador (tool del MCP del programa) que ejecuta los workflows de cada software.
WORKFLOW_ADAPTERS = {"metashape": "metashape_run_workflow", "qgis": "qgis_run_model",
                     "arcgis": "arcgis_run_model", "envi": "envi_run_model"}
# workflow_run -> argumentos de metashape_run_workflow (tool del MCP de Metashape, con sus propios nombres).
METASHAPE_RUN_ARGS = {"project": "project", "from_step": "desde_paso", "target": "target",
                      "validate_only": "solo_validar", "force": "forzar", "fixed_calibration": "calibracion_fija"}


def _adapter_call(data: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """Argumentos de la tool del adaptador. Metashape recibe el alias (lanza un job y lo registra al terminar);
    QGIS, ArcGIS Pro y ENVI reciben la ruta del archivo y las entradas, y responden al terminar."""
    software, params = data["software"], args.get("parameters") or {}
    if software == "metashape":
        return {"workflow": data["nombre"], **{backend: args[k] for k, backend in METASHAPE_RUN_ARGS.items() if k in args}}
    if software == "qgis":
        return {"model_path": data["path"], "parameters": params}
    if software == "arcgis":
        tools = [p["paso"] for p in data.get("pasos") or []]
        tool = args.get("tool") or (tools[0] if len(tools) == 1 else "")
        return {"toolbox": data["path"], "tool": tool, "params": params}
    return {"model": data["path"], "params": params,
            **({"output_dir": args["output_dir"]} if args.get("output_dir") else {})}


def _workspace_of(project: str | None) -> str | None:
    if project:
        from atlasgeo_ai.gateway.pathguard import workspace_containing

        name = workspace_containing(project)
        if name:
            return name
    return workspace.focus_workspace() or None


async def _handle_workflow_run(router: Any, args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import confirmaciones, workflows

    args = workflow_args.english(args)
    nombre = args.get("name") or ""
    data = await asyncio.to_thread(workflows.info, nombre)
    if data.get("error"):
        return _error(f"[gateway] {data['error']}")
    software = data.get("software")
    if software == "atlas":
        return await _run_recipe(router, data, args)
    tool = WORKFLOW_ADAPTERS.get(software)
    if tool is None:
        return _error(f"[gateway] No hay adaptador para ejecutar workflows de {software}.")
    if software != "metashape":
        val = await asyncio.to_thread(workflows.validate, nombre, None, args.get("parameters"), args.get("tool"))
        if args.get("validate_only"):
            return _json(val)
        if not val.get("valido") and not args.get("force"):
            return _error(f"[gateway] El workflow '{nombre}' no se puede ejecutar asi: {' '.join(val['problemas'])}")
    ws = await asyncio.to_thread(_workspace_of, args.get("project"))
    gate = {"permitido": True}
    if not args.get("validate_only"):
        gate = await asyncio.to_thread(confirmaciones.gate, ws, nombre)
        if not gate["permitido"]:
            return _error(f"[gateway] {gate['error']}")
    res = await router.call_tool(tool, _adapter_call(data, args))
    failure = tool_results.failure(res)
    job_id = None
    if software == "metashape":
        job_id = (tool_results.payload(res) or {}).get("job_id")
    elif not args.get("validate_only"):
        # Los adaptadores sincronos responden al terminar: la corrida se registra aqui (Metashape, al cerrar el job).
        await asyncio.to_thread(workflows.record_run, nombre, {
            "job_id": f"{software}-{int(time.time())}", "state": "error" if failure else "done", "error": failure,
            "project": args.get("project")})
    if gate.get("confirmacion") and not failure and ws:
        await asyncio.to_thread(confirmaciones.mark_executed, ws, gate["confirmacion"], job_id)
    if failure and ws and confirmaciones.policy(ws) == "confirmar" and software != "metashape":
        return _error(f"{failure}\n[gateway] Este workspace pide confirmacion: explica el error y deja tu arreglo con "
                      "job_confirmation(action='propose', ...) antes de reintentar.")
    return res


def _route_of(router: Any) -> Any:
    routes = getattr(router, "routes", None) or {}
    return routes.get


def _recipe_payload(res: Any) -> dict[str, Any]:
    """Respuesta de una tool como objeto para las referencias de una receta: un objeto JSON tal cual; una lista (o
    un bloque JSON por elemento, como devuelven las tools que retornan listas) en `items`; si no es JSON, `text`."""
    content = res.get("content") if isinstance(res, dict) else getattr(res, "content", None)
    parsed: list[Any] = []
    for block in content or []:
        text = block.get("text") if isinstance(block, dict) else getattr(block, "text", None)
        try:
            parsed.append(json.loads(text))
        except (TypeError, ValueError):
            continue
    if len(parsed) == 1 and isinstance(parsed[0], dict):
        return parsed[0]
    if len(parsed) == 1 and isinstance(parsed[0], list):
        return {"items": parsed[0]}
    if len(parsed) > 1:
        return {"items": parsed}
    return tool_results.payload(res) or {"text": tool_results.text(res)}


def _recipe_call(router: Any) -> Any:
    async def call(tool: str, arguments: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        res = await router.call_tool(tool, arguments)
        return _recipe_payload(res), tool_results.failure(res)
    return call


async def _run_recipe(router: Any, data: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """Receta de AtlasGeo: valida (formato, entradas y tools del gateway) y la lanza como job en segundo plano."""
    from atlasgeo_ai.gateway.pathguard import workspace_roots
    from atlasgeo_ai.tools import confirmaciones, recipe_runner, recipes, workflows

    nombre = data["nombre"]
    if recipe_runner.RUNNING.get():
        return _error(f"[gateway] Una receta de AtlasGeo no puede lanzar otra receta ('{nombre}').")
    val = await asyncio.to_thread(workflows.validate, nombre, None, args.get("parameters"))
    val["problemas"] += await asyncio.to_thread(_recipe_tool_problems, router, nombre)
    val["valido"] = not val["problemas"]
    if args.get("validate_only"):
        return _json(val)
    if not recipe_runner.USER_LAUNCH.get():
        try:
            candidate = await asyncio.to_thread(recipes.load, data["path"])
        except (OSError, recipes.RecipeError):
            candidate = {}
        if any(isinstance(step, dict) and step.get("control") == "script"
               for step in candidate.get("steps") or []):
            return _error("[gateway] Los workflows con cajas Script solo se pueden ejecutar desde el botón "
                          "Ejecutar de la WebUI, donde el usuario confirma cada corrida.")
    if not val["valido"]:
        return _error(f"[gateway] La receta '{nombre}' no se puede ejecutar asi: {' '.join(val['problemas'])}")
    ws = workspace.focus_workspace()
    root = workspace_roots().get(ws) if ws else None
    if root is None:
        return _error("[gateway] Una receta guarda su avance y sus productos en un workspace: elige uno "
                      "(workspace_select).")
    gate = {"permitido": True, "confirmacion": None}
    if not recipe_runner.USER_LAUNCH.get():               # el usuario desde la WebUI ya decidio relanzar
        gate = await asyncio.to_thread(confirmaciones.gate, ws, nombre)
    if not gate["permitido"]:
        return _error(f"[gateway] {gate['error']}")
    recipe = await asyncio.to_thread(recipes.load, data["path"])
    values, _ = recipes.bind_inputs(recipe, args.get("parameters"))
    from_step = int(args.get("from_step") or 1)
    prior: dict[str, Any] = {}
    if from_step > 1:
        last = (await asyncio.to_thread(workflows.last_run, nombre) or {}).get("job_id")
        prior = await asyncio.to_thread(recipe_runner.previous_results, last)

    launched = time.monotonic()

    def on_done(progress: dict[str, Any]) -> None:
        workflows.record_run(nombre, {"job_id": progress["job_id"], "state": progress["state"],
                                      "error": progress.get("error"), "paso_fallido": progress.get("paso_fallido"),
                                      "products": progress.get("products"), "params": values,
                                      "duration_s": time.monotonic() - launched})

    ws_info = await asyncio.to_thread(workspace.workspace_info, ws)
    job = recipe_runner.start(nombre, recipe, values, ws_info, call=_recipe_call(router),
                              route_of=_route_of(router), from_step=from_step, prior=prior,
                              overwrite=bool(args.get("confirm_overwrite")), on_done=on_done)
    await asyncio.to_thread(workflows.set_last_run, nombre, {"job_id": job["job_id"], "estado": "running"})
    if gate.get("confirmacion"):
        await asyncio.to_thread(confirmaciones.mark_executed, ws, gate["confirmacion"], job["job_id"])
    return _json({**job, "workflow": nombre,
                  "next_step": ("La receta corre sola en el gateway (sin gastar tokens). Llama job_watch(job_id) para "
                                "el vigilante, o workflow_job(job_id) para ver el avance. Si un paso falla, retoma "
                                "con workflow_run(name, parameters, from_step=<paso_fallido>).")})


async def _handle_workflow_save(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import workflow_live, workflows

    args = workflow_args.english(args)
    opened = await asyncio.to_thread(workflow_live.editor_open)
    if opened:                                     # con el editor abierto, el usuario debe ver lo que se arma
        return _error("[gateway] El usuario tiene abierto el editor de workflows: crea o edita la receta EN VIVO con "
                      "workflow_canvas (action=begin con su nombre, un update por cada caja, save cuando la apruebe) "
                      "para que vea lo que haces.")
    res = await asyncio.to_thread(workflows.save_recipe, args.get("name") or "", args.get("recipe"),
                                  bool(args.get("overwrite")))
    if res.get("error"):
        return _error("[gateway] " + res["error"] + "".join(f"\n - {m}" for m in res.get("problemas") or []))
    return _json({**res, "nota": "Receta registrada: la proxima vez usa workflow_run con este nombre."})


async def _handle_workflow_job(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import recipe_runner

    args = workflow_args.english(args)
    job_id = (args.get("job_id") or "").strip()
    if not job_id:
        return _json({"jobs": await asyncio.to_thread(recipe_runner.listing)})
    if args.get("action") == "cancel":
        res = await asyncio.to_thread(recipe_runner.request_cancel, job_id)
    else:
        res = await asyncio.to_thread(recipe_runner.status, job_id)
    return _error(f"[gateway] {res['error']}") if res.get("error") and "state" not in res else _json(res)


async def _handle_job_confirmation(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import confirmaciones, vigilante

    args = workflow_args.english(args)
    action = args.get("action")
    ws = workspace.focus_workspace()
    if not ws:
        return _error("[gateway] sin workspace en foco (workspace_select).")
    if action == "status":
        if args.get("id"):
            item = await asyncio.to_thread(confirmaciones.get, ws, args["id"])
            return _json(item) if item else _error(f"[gateway] No hay una confirmacion '{args['id']}'.")
        return _json({"workspace": ws, "pendientes": await asyncio.to_thread(confirmaciones.listing, ws)})
    if action == "propose":
        item = await asyncio.to_thread(confirmaciones.proponer, ws, args.get("workflow") or "",
                                       args.get("proposal") or "", args.get("retry"))
        if "error" in item:
            return _error(f"[gateway] {item['error']}")
        return _json({**item, "esperar": vigilante.decision_command(ws, item["id"]),
                      "instrucciones": ("Muestra la propuesta al usuario. Para esperar su decision sin gastar tokens, "
                                        "ejecuta 'esperar' EN SEGUNDO PLANO: termina cuando la apruebe o rechace "
                                        "(WebUI > Workspaces > Confirmaciones o CLI). Si responde en el chat, usa "
                                        "action='approve' o 'reject' con este id.")})
    if action in ("approve", "reject"):
        if not args.get("id"):
            return _error("[gateway] indica el id de la propuesta.")
        item = await asyncio.to_thread(confirmaciones.decidir, ws, args["id"], action == "approve", "chat")
        return _error(f"[gateway] {item['error']}") if "error" in item else _json(item)
    return _error("[gateway] action debe ser propose, status, approve o reject.")


def _focus_settings() -> dict[str, Any] | None:
    from atlasgeo_ai.tools import automatizacion

    name = workspace.focus_workspace()
    try:
        return automatizacion.get(name) if name else None
    except KeyError:
        return None


async def _handle_workspace_settings(args: dict[str, Any]) -> dict[str, Any]:
    cfg = await asyncio.to_thread(_focus_settings)
    if cfg is None:
        return _error("[gateway] sin workspace en foco (workspace_select).")
    cfg["significado"] = ("errores=resolver: corrige y retoma solo (max. 3 intentos); errores=confirmar: propone el "
                          "arreglo y espera al usuario. vigilante=true: tras lanzar un proceso largo usa job_watch. "
                          "fotogrametria: lo eligio el usuario y Metashape lo usa por defecto (geoide '' = solo UTM, "
                          "alturas como vienen; EGM2008 = fotos con altura elipsoidal pasadas a sobre el nivel "
                          "del mar; calibracion_fija = fixed_calibration de workflow_run); solo cambialo si el "
                          "usuario lo pide en el chat.")
    return _json(cfg)


async def _handle_job_watch(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import vigilante

    job_id = (args.get("job_id") or "").strip()
    found = await asyncio.to_thread(vigilante.resolve_job, job_id)
    if found is None:
        return _error(f"[gateway] job '{job_id}' desconocido (list_jobs).")
    from atlasgeo_ai.tools import automatizacion

    cfg = await asyncio.to_thread(automatizacion.for_path, found[1]) or _focus_settings() or dict(automatizacion.DEFAULTS)
    if not cfg.get("vigilante"):
        return _json({"vigilante": False, "nota": "El modo vigilante esta desactivado en este workspace (WebUI > "
                                                  "Workspaces > Configuracion). Consulta el avance con get_job_status."})
    return _json({"vigilante": True, "politica_errores": cfg.get("errores"), "comando": vigilante.command(job_id),
                  "instrucciones": ("Ejecuta el comando EN SEGUNDO PLANO (p. ej. Bash con run_in_background) y no "
                                    "consultes el job mientras tanto: el comando termina solo ante un error, un atasco "
                                    "o el fin, e imprime el evento con la accion a seguir. Si tu cliente no puede "
                                    "esperar en segundo plano, revisa job_events al volver.")})


async def _handle_job_events(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import vigilante

    name = workspace.focus_workspace()
    if not name:
        return _error("[gateway] sin workspace en foco (workspace_select).")
    events = await asyncio.to_thread(vigilante.pending, name)
    return _json({"workspace": name, "pendientes": events,
                  "nota": "Atiende cada evento segun su 'accion' (y la politica de errores del workspace)."})


async def _handle_resolve_resource(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.tools import biblioteca

    res = await asyncio.to_thread(biblioteca.resolve, args.get("nombre") or "", workspace.focus_workspace() or None)
    return _error(f"[gateway] {res['error']}") if "error" in res else _json(res)


async def _handle_workspace_refresh(args: dict[str, Any]) -> dict[str, Any]:
    try:
        rep = workspace.refresh_workspace(args["workspace"])
    except KeyError as exc:
        return _error(f"[gateway] {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(rep, indent=2, ensure_ascii=False)}]}


async def _handle_atlasgeo_reload(reload, args: dict[str, Any] | None = None) -> dict[str, Any]:
    if reload is None:
        return _error("[gateway] atlasgeo_reload no disponible en este contexto")
    try:
        restart = (args or {}).get("restart")
        report = await (reload(restart=restart) if restart else reload())
    except Exception as exc:  # noqa: BLE001
        return _error(f"[gateway] atlasgeo_reload falló: {exc}")
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(report, indent=2, ensure_ascii=False)}]}


async def _handle_atlasgeo_experts(args: dict[str, Any]) -> dict[str, Any]:
    """Plantel de expertos con estado (libre/ocupado/degradado) y uso acumulado."""
    from atlasgeo_ai.tools import experts

    payload = {
        "expertos": experts.roster(),
        "uso": experts.usage(),
        "nota": ("Delega por área. Un experto 'ocupado' usa un recurso de sesión única (ENVI, QGIS, ArcGIS Pro, Metashape): "
                 "serializa sus tareas. Detalle de cada skill: leer_nota_cerebro con skill:<nombre>."),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


async def _handle_atlasgeo_paths(args: dict[str, Any]) -> dict[str, Any]:
    from atlasgeo_ai.paths import (
        atlasgeo_config_path,
        brain_learning_dir,
        logs_dir,
        repo_root,
        user_home,
        user_skills_dir,
        workspace_dir,
    )
    from atlasgeo_ai.brain import base_root, learning_root
    from atlasgeo_ai.tools.knowledge import brain_base_dir, writable_brain

    profile = user_home()
    base = brain_base_dir()
    learning = brain_learning_dir()
    payload = {
        "cerebro_escritura": writable_brain(),
        "paths": {
            "repo": str(repo_root()),
            "perfil": str(profile),
            "config": str(atlasgeo_config_path()),
            "brain_graph_aprendizaje": str(learning_root()),
            "brain_graph_base": str(base_root()),
            "scripts_guardados": str(biblioteca.scripts_dir() or "(sin carpeta de scripts en la Biblioteca)"),
            "logs": str(logs_dir()),
            "workspace": str(workspace_dir()),
            "skills": str(user_skills_dir()),
            "brain_base": str(base),
            "brain_base_scripts": str(base / "scripts"),
            "brain_learning": str(learning),
            "binarios": str(spatial.binarios_dir()),
            "mod_spatialite": spatial.ext_path() or "",
        },
        "_nota": (
            "GUARDAR EN EL CEREBRO DE ATLASGEO (opciones recomendadas): "
            "(1) Para registrar una ejecucion/leccion usa la tool 'log_execution' "
            "(crea nodos en el grafo del cerebro: job, leccion, error). "
            "(2) Para persistir un script validado usa 'validate_script' con save=true "
            "(tools en su caja; scripts de otros servidores, solo si el usuario lo pide, en la carpeta de scripts de su Biblioteca; los enlaza en el cerebro). "
            "(3) NO escribas archivos en las rutas del cerebro: el grafo se alimenta solo por estas tools."
        ),
    }
    return {"isError": False, "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}]}


# ---------------------------------------------------------------------------
# Registro
# ---------------------------------------------------------------------------

def build_local_tools(
    router, sandbox: Sandbox, vault: VaultManager, logger: Any, reload=None, orchestrator=None
) -> list[tuple[Tool, Any]]:
    """Devuelve las herramientas locales listas para router.register_local().

    ``reload`` es una corrutina opcional (gateway.reload) que re-sincroniza los
    backends MCP en caliente para la tool ``atlasgeo_reload``.
    """
    return [
        (
            Tool(
                name="validate_script",
                description=(
                    "Valida código Python en un sandbox aislado (o en QGIS con server='qgis'). Captura "
                    "stdout/stderr, aplica timeout y devuelve el feedback (exit_code/error) para el bucle de "
                    "autocorrección. save=true guarda lo que funcionó para reutilizarlo: con server='qgis', "
                    "'arcgispro', 'metashape' o 'rustgis' solo una tool de la caja AtlasGeo-AI del programa "
                    "(plantillas: atlasgeo_tool_template, atlasgeo_tool_template_arcgis, "
                    "atlasgeo_tool_template_metashape y atlasgeo_tool_template_rustgis; pasa test_parameters), que "
                    "queda en su caja de herramientas (o el menu AtlasGeo-AI de Metashape) y en el cerebro; en los "
                    "demás servidores el script se guarda solo si el usuario lo pide, en la carpeta de scripts de su Biblioteca (<carpeta>/<server>/). La tool declara descripción corta, "
                    "tags y la descripción de cada parámetro (es lo que el cerebro compara con la tarea); al "
                    "corregir una tool que ya existe conserva su descripción y sus tags salvo que el usuario pida "
                    "cambiarlos."
                ),
                inputSchema=VALIDATE_SCRIPT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"validar_script:{args.get('script_id', '?')}",
                lambda job: _handle_validate_script(router, sandbox, vault, args, orchestrator, job),
                params={"server": args.get("server", "executor"), "save": bool(args.get("save"))},
            ),
        ),
        (
            Tool(
                name="list_generated_scripts",
                description=(
                    "Catálogo de lo ya guardado (check-first): primero las tools del toolbox AtlasGeo-AI "
                    "(`toolbox_atlasgeo`: se ejecutan con su `run_with`, p. ej. run_processing('atlasgeoai:...')) "
                    "y luego los scripts persistidos, con su descripción y entradas. Pasa query='palabras clave' "
                    "para filtrar por tarea ANTES de escribir código nuevo; reutilizar es más barato que "
                    "reprogramar. Los gee_* son plantillas de referencia (reference_only): se ejecutan con las "
                    "tools de GEE."
                ),
                inputSchema=LIST_SCRIPTS_SCHEMA,
            ),
            lambda args: _handle_list_scripts(args),
        ),
        (
            Tool(
                name="list_components",
                description=(
                    "Descubrimiento híbrido (Fase 4): lista los MCPs y skills disponibles con "
                    "su origen ('builtin' de fábrica o 'user' del perfil ~/.atlasgeo). PRIMER PASO "
                    "del protocolo check-first: antes de crear algo, mira aquí qué tools/skills "
                    "ya existen para reutilizar."
                ),
                inputSchema=LIST_COMPONENTS_SCHEMA,
            ),
            lambda args: _handle_list_components(args),
        ),
        (
            Tool(
                name="list_skills",
                description=(
                    "Lista las skills de AtlasGeo (procedimientos y criterios de metodo, de fabrica y del usuario) "
                    "con su name, path y origen. Sirven para cualquier programa: consultalas ante una tarea compleja "
                    "o ambigua antes de programar."
                ),
                inputSchema=LIST_SKILLS_SCHEMA,
            ),
            lambda args: _handle_list_skills(args),
        ),
        (
            Tool(
                name="read_skill",
                description=(
                    "Lee las instrucciones completas de una skill por su path o su name (de list_skills). Leela "
                    "ANTES de un geoproceso complejo si hay una que aplica (p. ej. gis-metodo-de-trabajo-geoespacial)."
                ),
                inputSchema=READ_SKILL_SCHEMA,
            ),
            lambda args: _handle_read_skill(args),
        ),
        (
            Tool(
                name="ensure_vault_structure",
                description=(
                    "Crea automáticamente la estructura de la bóveda de Obsidian si no existe: "
                    "AtlasGeo AI/Logs/, AtlasGeo AI/Scripts/, AtlasGeo AI/Memoria/ y AtlasGeo AI/Docs/, con sus "
                    "notas índice. Idempotente (Fase 3)."
                ),
                inputSchema=ENSURE_VAULT_SCHEMA,
            ),
            lambda args: _handle_ensure_vault(vault, args),
        ),
        (
            Tool(
                name="log_execution",
                description=(
                    "Guarda en el cerebro una LECCION o un ERROR de la tarea (memory_note corta, 1-3 frases, sin "
                    "codigo; status=error si fallo) para no repetirlo, conectado a lo que trata: script_id (tool, "
                    "script, analisis o workflow) o server (programa). El linaje (fuentes, parametros, script) va al "
                    "registro, no al cerebro. Las corridas de lo guardado y sus fallos los registra el gateway solo: "
                    "no la llames para eso. Sin leccion ni error, no la llames salvo que el usuario pida dejar "
                    "constancia de la tarea."
                ),
                inputSchema=LOG_EXECUTION_SCHEMA,
            ),
            lambda args: _handle_log_execution(vault, args),
        ),
        (
            Tool(
                name="ingest_document",
                description=(
                    "Ingiere un documento (PDF, DOCX, XLSX, ...) en la bóveda: lo convierte a "
                    "Markdown localmente (MarkItDown, sin tokens de LLM). Clasifica solo: normas/"
                    "teoría -> notas por sección en Docs del cerebro; "
                    "procedimiento ejecutable -> skill en ~/.atlasgeo/skills/. NOTA: subir el "
                    "archivo desde la WebUI o `atlasgeo ingest` ya hace esto sin gastar tokens."
                ),
                inputSchema=INGEST_DOCUMENT_SCHEMA,
            ),
            lambda args: _handle_ingest_document(vault, args),
        ),
        (
            Tool(
                name="distill_document",
                description=(
                    "Extrae SOLO lo relevante de un documento grande (norma, informe, paper): lo convierte a "
                    "Markdown en local y conserva tablas con cifras, requisitos, definiciones, parámetros y "
                    "procedimientos, descartando índices, agradecimientos y relleno. Por defecto devuelve el "
                    "destilado SIN guardar para que lo revises y lo vuelques con save_to_brain."
                ),
                inputSchema=DISTILL_DOCUMENT_SCHEMA,
            ),
            lambda args: _handle_distill_document(args),
        ),
        (
            Tool(
                name="save_to_brain",
                description=(
                    "Guarda en el cerebro de APRENDIZAJE un conocimiento ya curado (nota, lección, doc o "
                    "concepto) con etiquetas y fuente. Úsala tras distill_document o al sintetizar un documento."
                ),
                inputSchema=SAVE_TO_BRAIN_SCHEMA,
            ),
            lambda args: _handle_save_to_brain(args),
        ),
        (
            Tool(
                name="read_memory",
                description=(
                    "Devuelve la memoria del agente entre sesiones: las ultimas lecciones y errores del cerebro y "
                    "las fichas de scripts recientes."
                ),
                inputSchema=READ_MEMORY_SCHEMA,
            ),
            lambda args: _handle_read_memory(vault, args),
        ),
        (
            Tool(
                name="gateway_health",
                description=(
                    "Salud del gateway (Fase 7): estado por backend (up/down/degraded), nº de "
                    "llamadas, tasa de error, latencia media y estado del circuit breaker. "
                    "Úsala para diagnosticar 'algo no responde' antes de asumir que es un bug tuyo."
                ),
                inputSchema=GATEWAY_HEALTH_SCHEMA,
            ),
            lambda args: _handle_gateway_health(router, args),
        ),
        (
            Tool(
                name="run_generated_script",
                description=(
                    "REUTILIZA un script ya validado por su id, SIN reenviar el código (ahorra tokens): "
                    "se carga de la carpeta de scripts de la Biblioteca o de los cerebros (aprendizaje/base), pasa la inspección "
                    "de seguridad y corre en el sandbox. Encuentra el id con list_generated_scripts(query=...)."
                ),
                inputSchema=RUN_SCRIPT_SCHEMA,
            ),
            lambda args: _tracked(
                orchestrator,
                f"reusar_script:{args.get('script_id', '?')}",
                lambda job: _handle_run_script(router, sandbox, vault, args, orchestrator, job),
            ),
        ),
        (
            Tool(
                name="learning_stats",
                description="Métrica del ciclo de aprendizaje: scripts creados, reutilizados y % de reutilización.",
                inputSchema={"type": "object", "properties": {}},
            ),
            lambda args: _handle_learning_stats(args),
        ),
        (
            Tool(
                name="find_tool_for_task",
                description=(
                    "PRIMER PASO antes de programar: dada una tarea GIS/teledetección en lenguaje natural mira "
                    "primero el CEREBRO: si ya existe una tool, script, analisis o workflow que la resuelve (cubre "
                    "el 75% de la tarea) la devuelve en `reutilizar`, con `ejecutar` y sus `entradas`: ejecutala de "
                    "frente. `parecidas` (hasta 5, con su % de relacion) son candidatas: úsalas solo si hacen lo que "
                    "pide la tarea. Con `programa` solo busca en ese programa. Los algoritmos nativos se buscan "
                    "EN INGLES con `nativo` (los que ya usaste vuelven en `nativos`, listos para ejecutar). Si no "
                    "existe, devuelve la tool MCP "
                    "nativa que la resuelve (con el algoritmo/parámetro a usar). Ej. "
                    "'buscar escenas Sentinel-2' -> remote_sensing.search_stac; 'buffer' -> qgis.run_processing "
                    "(native:buffer). Si status='gap' aún no existe herramienta y sí conviene programarla."
                ),
                inputSchema=FIND_TOOL_SCHEMA,
            ),
            lambda args: _handle_find_tool(args, router),
        ),
        (
            Tool(
                name="atlas_servers",
                description="Servidores MCP activos y cuántas tools tiene cada uno (sin listarlas). Úsala para orientarte.",
                inputSchema=ATLAS_SERVERS_SCHEMA,
            ),
            lambda args: lazy_catalog.handle_servers(router, args),
        ),
        (
            Tool(
                name="atlas_describe",
                description="Schema completo de una tool no listada (name/names) o de todas las de un servidor (server).",
                inputSchema=ATLAS_DESCRIBE_SCHEMA,
            ),
            lambda args: lazy_catalog.handle_describe(router, args),
        ),
        (
            Tool(
                name="atlas_call",
                description=(
                    "Ejecuta por nombre una tool no listada. Pide antes su schema (find_tool_for_task o atlas_describe). "
                    "No sirve para las destructivas/de código: esas se llaman directo."
                ),
                inputSchema=ATLAS_CALL_SCHEMA,
            ),
            lambda args: lazy_catalog.handle_call(router, args),
        ),
        (
            Tool(
                name="search_memory",
                description=(
                    "Búsqueda léxica RANKEADA por relevancia, multi-fuente, sobre AtlasGeo AI/Scripts, "
                    "AtlasGeo AI/Logs, AtlasGeo AI/Memoria, AtlasGeo AI/Docs y el cerebro de aprendizaje a la vez, "
                    "con snippet de contexto por resultado. Úsala cuando 'buscar_en_cerebro' (solo "
                    "memoria/aprendizaje) o 'read_memory' (solo los últimos N, sin relevancia) no "
                    "basten, p. ej. para encontrar en qué log/script se tocó algo concreto."
                ),
                inputSchema=MEMORY_SEARCH_SCHEMA,
            ),
            lambda args: _handle_memory_search(args),
        ),
        (
            Tool(
                name="buscar_en_cerebro",
                description=(
                    "Busca notas por palabras clave en el cerebro de AtlasGeo (base = conocimiento "
                    "del desarrollador, incrustado en el paquete en producción; learning = "
                    "aprendizaje del usuario). PRIMER PASO ante cualquier pregunta técnica: "
                    "devuelve SOLO títulos y extractos (eficiencia de contexto), no el contenido "
                    "completo. Luego usa leer_nota_cerebro solo para la(s) nota(s) relevante(s)."
                ),
                inputSchema=BRAIN_SEARCH_SCHEMA,
            ),
            lambda args: _handle_brain_search(args),
        ),
        (
            Tool(
                name="leer_nota_cerebro",
                description=(
                    "Lee el contenido COMPLETO de una nota concreta del cerebro (base o learning). "
                    "ÚSALA SOLO después de buscar_en_cerebro y solo para la(s) nota(s) "
                    "estrictamente relevante(s): no cargues todo el conocimiento de golpe."
                ),
                inputSchema=BRAIN_READ_SCHEMA,
            ),
            lambda args: _handle_brain_read(args),
        ),
        (
            Tool(
                name="listar_notas_cerebro",
                description=(
                    "Lista los títulos de las notas disponibles en cada cerebro (base y learning) "
                    "sin contenido. Útil para orientarse cuando no se sabe qué nota buscar."
                ),
                inputSchema=BRAIN_LIST_SCHEMA,
            ),
            lambda args: _handle_brain_list(args),
        ),
        (
            Tool(
                name="spatial_db_list",
                description=(
                    "Lista las bases de datos espaciales registradas (atlasgeo_config.json -> spatial_dbs) "
                    "con su ruta, existencia, tablas y capas vectoriales (columna geom + SRID). "
                    "Paso 1 para analizar una o varias BDs espaciales."
                ),
                inputSchema=SPATIAL_DB_LIST_SCHEMA,
            ),
            lambda args: _handle_spatial_dbs(args),
        ),
        (
            Tool(
                name="spatial_db_schema",
                description=(
                    "Inspecciona una BD espacial por NOMBRE registrado o RUTA directa: con 'table' "
                    "devuelve las columnas y tipos (PRAGMA table_info); sin 'table' devuelve todas "
                    "las tablas y sus capas vectoriales con SRID."
                ),
                inputSchema=SPATIAL_DB_SCHEMA_SCHEMA,
            ),
            lambda args: _handle_spatial_db_schema(args),
        ),
        (
            Tool(
                name="spatial_db_write",
                description=(
                    "ESCRIBE en una BD espacial (SpatiaLite/GeoPackage) por NOMBRE registrado o RUTA: crea tablas e indices, "
                    "inserta y actualiza. Antes de escribir dile al usuario que vas a cambiar. BORRAR o sobrescribir "
                    "(DROP, DELETE, TRUNCATE, REPLACE, UPDATE sin WHERE) se rechaza hasta repetir con confirm_destructive=true "
                    "tras la confirmacion explicita del usuario. Una BD GLOBAL (fuera de los workspaces activos) no se "
                    "modifica salvo que el usuario lo pida: entonces confirm_global_write=true. Para leer usa spatial_db_query."
                ),
                inputSchema=SPATIAL_DB_WRITE_SCHEMA,
            ),
            lambda args: _handle_spatial_db_write(args),
        ),
        (
            Tool(
                name="spatial_db_query",
                description=(
                    "Ejecuta una consulta de LECTURA sobre una BD espacial (SpatiaLite/GeoPackage)"
                    " por NOMBRE registrado o RUTA directa. Habilita funciones ST_* si "
                    "mod_spatialite está disponible. Para geometrías usa ST_AsGeoJSON(geom) o "
                    "ST_AsText(geom). Solo SELECT/WITH/PRAGMA (nunca escribe). El límite se aplica "
                    "en SQL (nunca trae la tabla entera a memoria): seguro para tablas grandes. Usa "
                    "'attach' para JOIN entre varias BDs registradas en una sola consulta."
                ),
                inputSchema=SPATIAL_DB_QUERY_SCHEMA,
            ),
            lambda args: _handle_spatial_db_query(args),
        ),
        (
            Tool(
                name="spatial_db_create_index",
                description=(
                    "Crea un índice sobre una tabla de una BD espacial (por NOMBRE registrado o RUTA). "
                    "spatial=false: índice B-Tree normal para WHERE/JOIN/ORDER BY (columnas "
                    "alfanuméricas). spatial=true: índice espacial R-Tree sobre una columna de "
                    "geometría -- IMPRESCINDIBLE antes de correr ST_Intersects/ST_Contains/etc. sobre "
                    "tablas de miles o millones de registros, si no ya existe. Operación segura "
                    "(IF NOT EXISTS, no toca datos, reversible con DROP INDEX)."
                ),
                inputSchema=SPATIAL_DB_CREATE_INDEX_SCHEMA,
            ),
            lambda args: _handle_spatial_db_create_index(args),
        ),
        (
            Tool(
                name="spatial_db_extent",
                description=(
                    "Calcula el bounding box (extent) de una capa de una BD espacial: WKT y "
                    "[minx, miny, maxx, maxy]. Útil para conocer el área de un dataset antes de "
                    "cruzarlo con otro, definir un zoom/mapa, o validar que una carga de datos cayó "
                    "en el lugar esperado."
                ),
                inputSchema=SPATIAL_DB_EXTENT_SCHEMA,
            ),
            lambda args: _handle_spatial_db_extent(args),
        ),
        (
            Tool(
                name="geometry_preflight",
                description=(
                    "VERIFICACION PREVIA (solo lectura) antes de intersectar/unir/disolver/buffer: valida las geometrias "
                    "del SUBCONJUNTO que vas a usar ('where'; la tabla entera solo si el usuario lo pide con "
                    "tabla_completa=true) y comprueba si hay indice espacial. Devuelve filas, invalidas, motivos, "
                    "vertices maximos, indices y recomendaciones. NO repara ni crea nada: si hay invalidas usa "
                    "ST_MakeValid dentro de tu consulta; si falta el indice propon crearlo y espera la confirmacion. "
                    "Indica 'conn' (PostGIS/Supabase) o 'db' (SpatiaLite/GeoPackage). No hace falta para areas, "
                    "conteos o consultas por atributos."
                ),
                inputSchema=GEOMETRY_PREFLIGHT_SCHEMA,
            ),
            lambda args: _handle_geometry_preflight(args),
        ),
        (
            Tool(
                name="db_extract_layer",
                description=(
                    "Extrae un SUBCONJUNTO de una tabla de una base registrada (local SpatiaLite/GeoPackage con 'db', "
                    "o PostGIS/Supabase con 'conn') a un GeoPackage en outputs/ del workspace, reproyectado a su UTM: "
                    "filtro por atributo ('where') y/o espacial ('intersects' = ruta de un AOI). La base no se "
                    "modifica. Devuelve path, features y epsg para usar la capa en otras tools o recetas."
                ),
                inputSchema=DB_EXTRACT_LAYER_SCHEMA,
            ),
            lambda args: _handle_db_extract_layer(args),
        ),
        (
            Tool(
                name="db_create",
                description=(
                    "Crea una base de datos espacial NUEVA en outputs/ del workspace, sin abrir ningun programa: "
                    "GeoPackage (format=gpkg), SpatiaLite (spatialite) o Geodatabase de archivo (gdb). La registra para "
                    "usarla luego (la .gdb, al guardarle su primera capa). Si ya existe, la reutiliza. Guarda capas en "
                    "ella con db_save_layers."
                ),
                inputSchema=DB_CREATE_SCHEMA,
            ),
            lambda args: _handle_db_create(args),
        ),
        (
            Tool(
                name="db_save_layers",
                description=(
                    "Guarda capas vectoriales (archivos o resultados de otros pasos) como TABLAS de una base del "
                    "workspace (.gpkg, .sqlite o .gdb; la crea si no existe). Solo bases dentro del workspace: las "
                    "globales son de solo lectura. Reemplazar una tabla existente se rechaza hasta que el usuario "
                    "confirme (confirm_destructive=true)."
                ),
                inputSchema=DB_SAVE_LAYERS_SCHEMA,
            ),
            lambda args: _handle_db_save_layers(args),
        ),
        (
            Tool(
                name="postgis_conn_list",
                description=(
                    "Lista las conexiones PostGIS registradas (atlasgeo_config.json -> postgis_conns) "
                    "con host, puerto, usuario y base de datos (sin contraseñas). Si no hay ninguna, "
                    "indica cómo configurarlas: atlasgeo add-postgis o la Web UI."
                ),
                inputSchema=POSTGIS_LIST_SCHEMA,
            ),
            lambda args: _handle_postgis_list(args),
        ),
        (
            Tool(
                name="postgis_conn_schema",
                description=(
                    "Inspecciona una conexión PostGIS por NOMBRE registrado: con 'table' devuelve "
                    "las columnas y tipos; sin 'table' devuelve todas las tablas y las capas "
                    "vectoriales con SRID (geometry_columns)."
                ),
                inputSchema=POSTGIS_SCHEMA_SCHEMA,
            ),
            lambda args: _handle_postgis_schema(args),
        ),
        (
            Tool(
                name="postgis_conn_query",
                description=(
                    "Ejecuta una consulta de LECTURA (SELECT/WITH) sobre una conexión PostGIS "
                    "registrada por NOMBRE. Habilita funciones ST_* (ST_Intersects, ST_Buffer, "
                    "ST_AsGeoJSON). Solo SELECT/WITH (nunca escribe)."
                ),
                inputSchema=POSTGIS_QUERY_SCHEMA,
            ),
            lambda args: _handle_postgis_query(args),
        ),
        (
            Tool(
                name="db_migrate",
                description=(
                    "Migra una BD espacial REGISTRADA (SpatiaLite/GeoPackage o PostGIS) a una conexion PostGIS de destino "
                    "(p. ej. un proyecto Supabase configurado en la WebUI) o, en sentido inverso, a un archivo .gpkg "
                    "(target = ruta .gpkg de una BD registrada o dentro de un workspace), en Python y por lotes: las filas no pasan por "
                    "el contexto. SIEMPRE primero dry_run=true (plan: tablas, filas, SRID, avisos), muestra el plan al "
                    "usuario y solo con su confirmacion repite con dry_run=false. Crea el esquema atlasgeo_<origen>, la "
                    "extension postgis, indices GIST y RLS. Admite migrar solo una parte: tablas concretas (tables), filas "
                    "filtradas por tabla (where) y columnas elegidas (columns). Referencia origen y destino por NOMBRE; nunca manejes "
                    "contrasenas ni API keys."
                ),
                inputSchema=DB_MIGRATE_SCHEMA,
            ),
            lambda args: _handle_db_migrate(args),
        ),
        (
            Tool(
                name="enable_extension",
                description=(
                    "Instala una extension ESPACIAL de PostgreSQL en una conexion PostGIS, de una LISTA CERRADA: "
                    "postgis_raster (rasters), postgis_topology (topologia), postgis_sfcgal (3D), pgrouting (rutas y "
                    "redes), h3 y h3_postgis (hexagonos). execute_write_query bloquea CREATE EXTENSION: esta es la unica "
                    "via. Sin 'extension' lista el estado de todas (solo lectura). Con 'extension' devuelve el PLAN (SQL) "
                    "sin instalar; instala SOLO con confirm_install=true y despues de que el USUARIO lo confirme en el "
                    "chat. Instala antes los requisitos que falten. Referencia la conexion por NOMBRE; nunca manejes "
                    "contrasenas."
                ),
                inputSchema=ENABLE_EXTENSION_SCHEMA,
            ),
            lambda args: _handle_enable_extension(args),
        ),
        (
            Tool(
                name="atlasgeo_reload",
                description=(
                    "Re-sincroniza los backends MCP del gateway SIN reiniciar AtlasGeo: arranca "
                    "los MCPs integrados que hayan pasado a estar listos, detiene "
                    "los deshabilitados y reconecta los que cambiaron de config/.env. ÚSALA tras "
                    "agregar un skill o MCP, o al editar atlasgeo_config.json. Las skills y las BDs "
                    "espaciales/PostGIS/workspaces ya se releen en cada llamada (no requieren esto). "
                    "Relanza con PID nuevo los backends cuyo proceso murio; `restart` fuerza el reinicio de los "
                    "indicados (p. ej. [\"qgis\"])."
                ),
                inputSchema=RELOAD_SCHEMA,
            ),
            lambda args: _handle_atlasgeo_reload(reload, args),
        ),
        (
            Tool(
                name="atlasgeo_experts",
                description=(
                    "Plantel de agentes EXPERTOS de AtlasGeo (LiDAR, teledetección, SIG, datos, fotogrametría, conocimiento) "
                    "con su estado: libre, ocupado (usa un recurso de sesión única) o degradado (MCP caído), y su uso "
                    "acumulado. ÚSALA para decidir a quién delegar y para no lanzar dos trabajos sobre ENVI/QGIS/ArcGIS/Metashape."
                ),
                inputSchema=ATLASGEO_EXPERTS_SCHEMA,
            ),
            lambda args: _handle_atlasgeo_experts(args),
        ),
        (
            Tool(
                name="atlasgeo_get_paths",
                description=(
                    "Devuelve las rutas FISICAS en disco de AtlasGeo AI: bóveda de Obsidian "
                    "(vault y sus subcarpetas Logs/Scripts/Memoria/Docs), perfil del usuario "
                    "(~/.atlasgeo), cerebros (BASE y APRENDIZAJE), scripts guardados y logs. "
                    "Incluye el cerebro de escritura "
                    "(siempre learning: el BASE solo guarda skills y documentos). ÚSALA cuando necesites saber "
                    "DÓNDE guardar una nota, script o memoria en el cerebro de AtlasGeo."
                ),
                inputSchema=ATLASGEO_PATHS_SCHEMA,
            ),
            lambda args: _handle_atlasgeo_paths(args),
        ),
        (
            Tool(
                name="workspace_list",
                description=(
                    "Lista los workspaces (carpetas de proyecto) cargados con atlasgeo "
                    "add-workspace: ruta, fecha de escaneo, conteo por categoría "
                    "(BDs espaciales, vectores, rasters, proyectos QGIS, scripts, documentos) "
                    "y cuáles están ACTIVOS. Si este proceso define ATLASGEO_WORKSPACE "
                    "(aislamiento por cliente) SOLO verás ese workspace ('foco'). "
                    "PRIMER PASO para saber qué proyecto es TU foco."
                ),
                inputSchema=WORKSPACE_LIST_SCHEMA,
            ),
            lambda args: _handle_workspace_list(args),
        ),
        (
            Tool(
                name="workspace_select",
                description=(
                    "ELIGE el workspace de esta sesión. OBLIGATORIO antes de usar cualquier otra herramienta de AtlasGeo: "
                    "hasta entonces el gateway las rechaza. Pregunta al usuario qué workspace usar (o míralo en su mensaje: "
                    "un token '/nombre' o '//nombre' en cualquier parte del texto es el workspace elegido) y llama "
                    "esta herramienta con ese nombre. Para cambiar de workspace llámala de nuevo."
                ),
                inputSchema=WORKSPACE_SELECT_SCHEMA,
            ),
            lambda args: _handle_workspace_select(args),
        ),
        (
            Tool(
                name="workspace_create",
                description=(
                    "CREA (o mapea una carpeta existente como) un workspace nuevo y lo deja elegido para esta sesión. "
                    "Pide al usuario nombre, zona UTM (p. ej. 18S) y, si quiere, la carpeta; no inventes la zona UTM."
                ),
                inputSchema=WORKSPACE_CREATE_SCHEMA,
            ),
            lambda args: _handle_workspace_create(args),
        ),
        (
            Tool(
                name="workspace_catalog",
                description=(
                    "Devuelve el catálogo completo de un workspace (desde memoria en disco, sin "
                    "re-escanear): rutas ABSOLUTAS de cada archivo por categoría. Usa estas rutas "
                    "directamente en spatial_db_query, run_processing (QGIS) o validate_script. "
                    "Si omites 'workspace' usa TU FOCO (ATLASGEO_WORKSPACE o el primer activo). "
                    "Filtra con 'category' y acota con 'max_files' para no saturar el contexto."
                ),
                inputSchema=WORKSPACE_CATALOG_SCHEMA,
            ),
            lambda args: _handle_workspace_catalog(args),
        ),
        (
            Tool(
                name="workspace_refresh",
                description=(
                    "Re-escanea un workspace en disco y actualiza su catálogo (determinista, sin "
                    "LLM). Útil cuando se añaden o quitan archivos. El conteo también se refleja "
                    "en workspace_list y spatial_db_list."
                ),
                inputSchema=WORKSPACE_REFRESH_SCHEMA,
            ),
            lambda args: _handle_workspace_refresh(args),
        ),
        (
            Tool(
                name="biblioteca_list",
                description=(
                    "Carpetas de la Biblioteca global (datos que sirven a cualquier workspace: imagenes "
                    "satelitales, DEM, vectores base, workflows...), cada una con el nombre que le puso el "
                    "usuario (p. ej. por lugar) y cuantos archivos de cada tipo tiene. SOLO LECTURA."
                ),
                inputSchema=EMPTY_SCHEMA,
            ),
            lambda args: _handle_biblioteca_list(args),
        ),
        (
            Tool(
                name="biblioteca_find",
                description=(
                    "Busca archivos en la Biblioteca global por texto, tipo (rasters, elevacion, vectores, "
                    "workflows, metashape...) y/o AOI (bbox WGS84 [minlon, minlat, maxlon, maxlat]): devuelve "
                    "rutas absolutas con CRS, extension y resolucion. Usalo ANTES de descargar datos que quiza ya "
                    "existen. Los archivos son de SOLO LECTURA: los productos van al workspace."
                ),
                inputSchema=BIBLIOTECA_FIND_SCHEMA,
            ),
            lambda args: _handle_biblioteca_find(args),
        ),
        (
            Tool(
                name="resolve_resource",
                description=(
                    "Encuentra un archivo por su nombre: primero en el workspace en foco y despues en la "
                    "Biblioteca global (lo del workspace gana si hay uno con el mismo nombre)."
                ),
                inputSchema=RESOLVE_RESOURCE_SCHEMA,
            ),
            lambda args: _handle_resolve_resource(args),
        ),
        (
            Tool(
                name="workflow_list",
                description=(
                    "Workflows (recetas de procesamiento) que registro el usuario: Batch Process de Metashape, modelos "
                    "de QGIS, cajas de herramientas de ArcGIS Pro, modelos de ENVI Modeler y recetas de AtlasGeo "
                    "(software 'atlas': encadenan tools de varios programas). Cada uno con su programa, version y "
                    "pasos. Buscalos ANTES de armar un procesamiento a mano: si existe una receta para el caso, usala "
                    "tal cual."
                ),
                inputSchema=WORKFLOW_LIST_SCHEMA,
            ),
            lambda args: _handle_workflow_list(args),
        ),
        (
            Tool(
                name="workflow_info",
                description=("Pasos de un workflow registrado en orden, con sus parametros, programa y version, y las "
                             "entradas que pide (QGIS/ArcGIS/ENVI y recetas: pasalas en parameters de "
                             "workflow_run)."),
                inputSchema=WORKFLOW_INFO_SCHEMA,
            ),
            lambda args: _handle_workflow_info(args),
        ),
        (
            Tool(
                name="workflow_validate",
                description=(
                    "Revisa un workflow ANTES de ejecutarlo. Metashape: orden y dependencias de sus pasos (p. ej. "
                    "textura sin malla, ortomosaico sin DEM ni malla); `estado` = lo que ya tiene el proyecto y "
                    "workflow_run(validate_only=true) valida contra el proyecto real. QGIS/ArcGIS/ENVI: que se lea y "
                    "las entradas obligatorias que faltan en `parameters`."
                ),
                inputSchema=WORKFLOW_VALIDATE_SCHEMA,
            ),
            lambda args: _handle_workflow_validate(args, router),
        ),
        (
            Tool(
                name="workflow_run",
                description=(
                    "Ejecuta un workflow del usuario TAL CUAL (sin cambiar sus parametros) con el adaptador de su "
                    "programa. Metashape: job fase por fase que guarda tras cada paso y deja el reporte junto al "
                    "proyecto (tras un error, retoma con from_step; despues llama job_watch(job_id); si AlignPhotos "
                    "falla por deriva de la focal, relanza con fixed_calibration=true). QGIS, ArcGIS "
                    "Pro y ENVI: ejecuta el modelo con `parameters` y responde al terminar. Recetas de AtlasGeo: job "
                    "en segundo plano que el gateway ejecuta paso a paso sin el LLM (job_watch / workflow_job; tras "
                    "un error, from_step). Valida antes. Si el "
                    "workspace pide confirmacion y la ultima corrida fallo, solo relanza con una propuesta aprobada "
                    "(job_confirmation)."
                ),
                inputSchema=WORKFLOW_RUN_SCHEMA,
            ),
            lambda args: _handle_workflow_run(router, args),
        ),
        (
            Tool(
                name="workflow_save",
                description=(
                    "Guarda como receta de AtlasGeo (.atlas.json) un procesamiento que YA salio bien, para repetirlo "
                    "con workflow_run sin volver a razonar cada paso (cero tokens). Solo si el usuario lo pidio y NO "
                    "tiene el editor de workflows abierto: para crear o editar una receta usa workflow_canvas (en vivo). Se "
                    "guarda en la carpeta de workflows del usuario (subcarpeta atlas); si aun no la eligio, pidele "
                    "que la elija. "
                    "Usa las tools y argumentos EXACTOS que funcionaron; lo que cambia entre corridas (rutas de "
                    "entrada, AOI, EPSG) va en inputs y se referencia con ${inputs.x}; el resultado de un paso con "
                    "${steps.<id>.<campo de su respuesta>} y la carpeta del workspace con ${workspace.path}. Llaves "
                    "en ingles: inputs, steps (id, tool, server, arguments, wait, timeout_min, control, expression, count), outputs y layout. "
                    "if/elif tienen dos salidas (layout.links [origen,destino,output_1=Sí/output_2=No]); else toma la rama restante. "
                    "for usa count 1-100 y dos salidas (cuerpo/salida); expression admite AND/OR/NOT/EQ/NE/GT/GTE/LT/LTE. "
                    "Puedes editar una receta AtlasGeo existente enviando la definicion completa con el mismo name y overwrite=true, "
                    "solo cuando el usuario pidio editarla o confirmo reemplazarla. Sin codigo "
                    "libre, borrados ni confirmaciones."
                ),
                inputSchema=WORKFLOW_SAVE_SCHEMA,
            ),
            lambda args: _handle_workflow_save(args),
        ),
        (
            Tool(
                name="workflow_canvas",
                description=(
                    "LA forma de crear o EDITAR un workflow: en vivo, en el lienzo del editor AtlasGeo que el usuario "
                    "tiene abierto, para que vea cada caja que agregas. Si el editor no esta abierto (action=open), pidele "
                    "que lo abra en la WebUI (Workflows) antes de seguir. "
                    "action=open dice que receta tiene abierta (con sus cambios sin guardar). action=begin con name: "
                    "si es la receta abierta o una guardada, devuelve su `recipe` actual como punto de partida; si no, "
                    "una nueva. Luego envia snapshots COMPLETOS con action=update cada vez que agregues, cambies o "
                    "conectes cajas (el usuario lo ve y la validacion se actualiza). action=validate revisa y "
                    "action=save guarda cuando este valida y el usuario lo pidio (overwrite=true para una existente). "
                    "action=finish cierra la sesion. No ejecuta los pasos."
                ),
                inputSchema=WORKFLOW_CANVAS_SCHEMA,
            ),
            lambda args: _handle_workflow_canvas(router, args),
        ),
        (
            Tool(
                name="workflow_job",
                description=("Avance de una receta de AtlasGeo lanzada con workflow_run (estado, paso en curso, "
                             "paso_fallido, productos) o, con action='cancel', la detiene (solo si el usuario lo "
                             "pidio). Sin job_id lista las ultimas corridas."),
                inputSchema=WORKFLOW_JOB_SCHEMA,
            ),
            lambda args: _handle_workflow_job(args),
        ),
        (
            Tool(
                name="workspace_settings",
                description=("Automatizacion del workspace en foco: errores = resolver (corriges y retomas solo) o "
                             "confirmar (esperas al usuario) y si el modo vigilante esta activo. Consultalo ANTES de "
                             "reintentar un proceso que fallo."),
                inputSchema=EMPTY_SCHEMA,
            ),
            lambda args: _handle_workspace_settings(args),
        ),
        (
            Tool(
                name="job_watch",
                description=("Tras lanzar un proceso largo (workflow_run, process_photos, metashape_run_stage): si el "
                             "workspace tiene el modo vigilante, devuelve el comando del vigilante para dejarlo en "
                             "segundo plano; te despierta solo ante un error o al terminar (cero tokens mientras)."),
                inputSchema=JOB_WATCH_SCHEMA,
            ),
            lambda args: _handle_job_watch(args),
        ),
        (
            Tool(
                name="job_events",
                description=("Eventos pendientes del vigilante en el workspace (errores, atascos, fin) que aun nadie "
                             "atendio, p. ej. si la sesion estaba cerrada cuando termino el proceso."),
                inputSchema=EMPTY_SCHEMA,
            ),
            lambda args: _handle_job_events(args),
        ),
        (
            Tool(
                name="job_confirmation",
                description=("Politica 'pedir confirmacion' del workspace: tras un fallo, PROPON el arreglo (que fallo, "
                             "que cambias y los argumentos del reintento en retry) y espera a que el usuario lo apruebe; "
                             "workflow_run no relanza ese workflow hasta entonces. aprobar/rechazar solo si el "
                             "usuario lo dijo en el chat; estado lista las propuestas pendientes."),
                inputSchema=JOB_CONFIRMATION_SCHEMA,
            ),
            lambda args: _handle_job_confirmation(args),
        ),
    ]
