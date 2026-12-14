"""Workflows (recetas y modelos de cada programa), editor en vivo, jobs y confirmaciones."""

from __future__ import annotations

import asyncio
import json
import time
from typing import Any

from atlasgeo_ai.gateway import tool_results, workspace
from atlasgeo_ai.gateway.local_tools.common import _error, _json
from atlasgeo_ai.gateway.local_tools.workspaces import _focus_settings
from atlasgeo_ai.tools import workflow_args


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
