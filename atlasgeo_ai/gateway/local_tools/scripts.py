"""Scripts y tools AtlasGeo-AI: validar, guardar en la caja de cada programa, ejecutar y listar."""

from __future__ import annotations

import contextlib
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from atlasgeo_ai.brain import references
from atlasgeo_ai.brain.knowledge_service import KnowledgeService
from atlasgeo_ai.executor.ast_inspector import inspect as ast_inspect
from atlasgeo_ai.executor.ast_inspector import warnings_for as ast_warnings
from atlasgeo_ai.executor.sandbox import Sandbox, check_contract_header, parse_contract_header
from atlasgeo_ai.gateway import tool_results
from atlasgeo_ai.gateway.local_tools.schemas import (
    ALLOWED_SERVERS,
)
from atlasgeo_ai.gateway.local_tools.common import _clamp_timeout, _error, _internal_reason, _jbegin, _jend, _safe_script_id
from atlasgeo_ai.tools import biblioteca
from atlasgeo_ai.tools.script_registry import style_only_reason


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


async def _save_toolbox_tool(router, knowledge, server: str, script: str, script_id: str, args: dict[str, Any], orch,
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
    router, sandbox: Sandbox, knowledge: KnowledgeService | None, args: dict[str, Any],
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
            return await _save_toolbox_tool(router, knowledge, server, script, script_id, args, orch, job)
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

        if knowledge is not None:
            with contextlib.suppress(Exception):
                payload["memory"] = knowledge.log_execution(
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


async def _handle_run_script(
    router, sandbox: Sandbox, knowledge: KnowledgeService | None, args: dict[str, Any], orch=None, job=None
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
