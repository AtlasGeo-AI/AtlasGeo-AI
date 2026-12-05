# ==============================================================================
# SCRIPT_ID: commands_biblioteca_cmd
# DESCRIPTION: Comandos CLI de la Biblioteca global (`atlasgeo biblioteca ...`: carpetas con alias y sistema de
#   coordenadas), del registro de Workflows (`atlasgeo workflow ...`: recetas de Metashape, QGIS, ArcGIS Pro,
#   ENVI y AtlasGeo) y de las propuestas que esperan confirmacion (`atlasgeo confirmacion ...`). Nada se copia ni se borra:
#   quitar algo solo lo saca del registro.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "resultado de la accion"}
# DEPENDENCIES: [atlasgeo_ai.tools.biblioteca, tools.workflows, tools.confirmaciones]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import json
import time
from pathlib import Path


def _show(res: dict) -> None:
    from atlasgeo_ai.views.cli import ux

    if res.get("error"):
        raise SystemExit(ux.err(res["error"]))
    for key, value in res.items():
        if key != "estado":
            print(f"  {key}: {value}")


def biblioteca_add(args) -> None:
    from atlasgeo_ai.tools import biblioteca

    from pathlib import Path

    alias = (args.nombre or "").strip() or Path(args.ruta).expanduser().resolve().name
    _show(biblioteca.add(alias, args.ruta, args.crs))


def biblioteca_list(_args) -> None:
    from atlasgeo_ai.tools import biblioteca
    from atlasgeo_ai.views.cli import ux

    items = biblioteca.listing()
    if not items:
        print(ux.dim("  (Biblioteca vacia: atlasgeo biblioteca add <ruta> --nombre <nombre>)"))
        return
    for it in items:
        counts = ", ".join(f"{k} {v}" for k, v in it["counts"].items()) or "sin escanear"
        estado = "" if it["conectada"] else "  [carpeta no disponible]"
        scripts = "  [carpeta de scripts]" if it.get("carpeta_scripts") else ""
        print(f"  {it['nombre']}: {it['path']} · {it.get('crs') or 'sin CRS'}{estado}{scripts}")
        print(ux.dim(f"      {counts} · escaneada {it['scanned_at']}"))
        if it.get("omitidos"):
            print(ux.dim("      omitidos: " + ", ".join(f"{k} {v}" for k, v in it["omitidos"].items())))


def workflow_add(args) -> None:
    from atlasgeo_ai.tools import workflows

    _show(workflows.add(args.archivo, args.nombre, copiar=args.copiar))


def workflow_list(_args) -> None:
    from atlasgeo_ai.tools import workflows
    from atlasgeo_ai.views.cli import ux

    items = workflows.listing()
    if not items:
        print(ux.dim("  (sin workflows: atlasgeo workflow add <archivo.xml>)"))
        return
    for it in items:
        print(f"  {it['nombre']} [{it['software']} v{it['version']}] {it['estado']}: {it['path']}")
        print(ux.dim("      " + " -> ".join(it["pasos"]) if it["pasos"] else "      (pasos: pendiente de su adaptador)"))


def workflow_show(args) -> None:
    from atlasgeo_ai.tools import workflows

    res = workflows.info(args.nombre)
    if res.get("error"):
        _show(res)
        return
    print(f"  {res['nombre']} [{res['software']} v{res.get('version')}] {res['path']}")
    if res.get("descripcion"):
        print(f"  {res['descripcion']}")
    for i, step in enumerate(res.get("pasos", []), 1):
        if "params" in step and "target" in step:
            params = ", ".join(f"{k}={v}" for k, v in step["params"].items()) or "por defecto"
            print(f"   {i}. {step['paso']} ({step['target']}): {params}")
        else:
            label = step.get("id") or step.get("descripcion") or ""
            print(f"   {i}. {step['paso']}" + (f" ({label})" if label else ""))
    for e in res.get("entradas") or []:
        print(f"   entrada {e['nombre']} ({e.get('tipo')}){' opcional' if e.get('opcional') else ''}")


def _params(pairs: list[str]) -> dict:
    """--param NOMBRE=VALOR (repetible) -> {NOMBRE: VALOR}."""
    out = {}
    for pair in pairs or []:
        key, sep, value = pair.partition("=")
        if not sep or not key.strip():
            raise SystemExit(f"--param debe ser NOMBRE=VALOR: {pair!r}")
        out[key.strip()] = value
    return out


def workflow_validate(args) -> None:
    from atlasgeo_ai.tools import workflows

    res = workflows.validate(args.nombre, parametros=_params(args.param), herramienta=args.herramienta)
    if res.get("error"):
        _show(res)
        return
    if res["software"] != "metashape":
        print(f"  {args.nombre}: {'valido' if res['valido'] else 'CON PROBLEMAS'} · pasos: {' -> '.join(res['pasos'])}")
        for m in res["problemas"] + res["avisos"]:
            print(f"   - {m}")
        return
    print(f"  {args.nombre}: {'valido' if res['valido'] else 'CON ERRORES'} "
          f"({res['errores']} error(es), {res['avisos']} aviso(s))")
    for s in res["pasos"]:
        print(f"   {s['n']}. {s['paso']}: {s['estado']}" + "".join(f"\n      - {m}" for m in s["mensajes"]))


def workflow_run(args) -> None:
    from atlasgeo_ai.tools import workflows

    data = workflows.info(args.nombre)
    if data.get("error"):
        _show(data)
        return
    if data["software"] == "envi":
        from atlasgeo_ai.builtin_mcps.envi.ops import models

        res = models.run_model_impl(data["path"], _params(args.param), output_dir=args.output_dir)
        workflows.record_run(args.nombre, {"job_id": f"envi-cli-{int(time.time())}", "state":
                                           "done" if res.get("status") == "ok" else "error", "error": res.get("error")})
        _show(res)
        return
    if data["software"] == "atlas":
        _show({"error": "Las recetas de AtlasGeo las ejecuta el gateway con los programas conectados: pideselo al "
                        "LLM (workflow_run). Sigue el avance con: atlasgeo workflow job"})
        return
    if data["software"] != "metashape":
        _show({"error": f"Los modelos de {workflows.SOFTWARE_NAMES[data['software']]} se ejecutan con su programa "
                        "conectado al gateway: pideselo al LLM (workflow_run) o abrelo en el programa."})
        return
    if not args.project:
        _show({"error": "Indica --project con el .psx de Metashape."})
        return
    from atlasgeo_ai.builtin_mcps.metashape.ops import workflow

    res = workflow.run_impl(args.nombre, args.project, None, args.desde_paso, args.target, False, False, True)
    if res.get("validacion"):
        for s in res["validacion"]["pasos"]:
            for m in s["mensajes"]:
                print(f"   {s['n']}. {s['paso']}: {m}")
    _show({k: v for k, v in res.items() if k not in ("validacion",)})
    if res.get("job_id"):
        print(f"  Sigue el avance: atlasgeo vigilante {res['job_id']}")


def confirmacion_list(args) -> None:
    from atlasgeo_ai.tools import confirmaciones

    items = confirmaciones.listing(args.workspace)
    if not items:
        print("  Sin propuestas pendientes.")
        return
    for i in items:
        print(f"  [{i['id']}] {i['workspace']} · workflow {i['workflow']} · {i['creada']}")
        if i.get("fallo"):
            print(f"      fallo: {i['fallo']}")
        print(f"      propuesta: {i['propuesta']}")
    print("  Decide con: atlasgeo confirmacion aprobar|rechazar <id> --workspace <ws>")


def confirmacion_decidir(args) -> None:
    from atlasgeo_ai.tools import confirmaciones

    _show(confirmaciones.decidir(args.workspace, args.id, args.action == "aprobar", "cli"))


def workflow_folder_cmd(args) -> None:
    from atlasgeo_ai.tools import workflow_folder

    if args.ruta:
        res = workflow_folder.set_folder(args.ruta, mover=args.mover)
        if res.get("error"):
            _show(res)
            return
        print(f"  Carpeta de workflows: {res['carpeta']}")
        print(f"  Subcarpetas: {', '.join(res['subcarpetas'])}")
        for key, label in (("movidos", "Movidos"), ("registrados", "Registrados solos"), ("omitidos", "Omitidos")):
            if res[key]:
                print(f"  {label}: {', '.join(res[key])}")
        return
    cfg = workflow_folder.config()
    if not cfg["carpeta"]:
        print("  Aun no hay carpeta de workflows: atlasgeo workflow carpeta <ruta>")
        return
    print(f"  Carpeta de workflows: {cfg['carpeta']}")
    for software, path in cfg["subcarpetas"].items():
        print(f"   {software}: {path}")


def workflow_editor(args) -> None:
    from atlasgeo_ai.tools import workflow_folder

    if args.sistema or args.comando:
        _show(workflow_folder.set_editor("" if args.sistema else args.comando))
        return
    cfg = workflow_folder.config()
    print(f"  Editor: {cfg['editor'] or '(aplicacion del sistema)'}")
    if cfg["editores_detectados"]:
        print("  Instalados: " + ", ".join(f"{e['comando']} ({e['nombre']})" for e in cfg["editores_detectados"]))


def workflow_open(args) -> None:
    from atlasgeo_ai.tools import workflow_folder

    _show(workflow_folder.open_workflow(args.nombre, carpeta=args.carpeta))


def workflow_template(args) -> None:
    from atlasgeo_ai.tools import recipes
    from atlasgeo_ai.tools.config_store import atomic_write_text

    path = Path(args.archivo).expanduser()
    if not path.name.endswith(recipes.SUFFIX):
        path = path.with_name(path.name.removesuffix(path.suffix) + recipes.SUFFIX)
    if path.exists():
        _show({"error": f"Ya existe {path}: elige otro nombre."})
        return
    atomic_write_text(path, json.dumps(recipes.template(), ensure_ascii=False, indent=2))
    from atlasgeo_ai.tools import workflows

    print(f"  Receta de ejemplo: {path}")
    if workflows.placement(path, "atlas")["en_carpeta"]:
        print("  Editala: esta en tu carpeta de workflows y se registra sola.")
    else:
        print("  Editala y registrala con: atlasgeo workflow add " + f'"{path}"')


def workflow_job(args) -> None:
    from atlasgeo_ai.tools import recipe_runner
    from atlasgeo_ai.views.cli import ux

    if not args.job_id:
        items = recipe_runner.listing()
        if not items:
            print(ux.dim("  (sin corridas de recetas)"))
        for it in items:
            print(f"  [{it['job_id']}] {it['workflow']} · {it['workspace']} · {it['state']} · {it.get('stage') or ''}")
        return
    if args.cancelar:
        _show(recipe_runner.request_cancel(args.job_id))
        return
    res = recipe_runner.status(args.job_id)
    if res.get("error") and "state" not in res:
        _show(res)
        return
    print(f"  {res.get('workflow')} [{res['state']}] {res.get('stage') or ''}")
    for s in res.get("steps") or []:
        extra = f": {s['error']}" if s.get("error") else ""
        print(f"   {s['n']}. {s['id']} ({s['tool']}) {s['status']}{extra}")
    if res.get("error"):
        print(f"  error: {res['error']}")
    for name, value in (res.get("products") or {}).items():
        print(f"  {name}: {value}")


def workflow_remove(args) -> None:
    from atlasgeo_ai.tools import workflows

    _show(workflows.remove(args.nombre))


def biblioteca_remove(args) -> None:
    from atlasgeo_ai.tools import biblioteca

    _show(biblioteca.remove(args.nombre))


def biblioteca_scripts(args) -> None:
    from atlasgeo_ai.tools import biblioteca

    if args.quitar:
        _show(biblioteca.set_scripts_folder(None))
    elif args.nombre:
        _show(biblioteca.set_scripts_folder(args.nombre))
    else:
        name = biblioteca.scripts_folder_name()
        print(f"  Carpeta de scripts: {name} ({biblioteca.scripts_dir()})" if name else f"  {biblioteca.NO_SCRIPTS_FOLDER}")


def biblioteca_rescan(args) -> None:
    from atlasgeo_ai.tools import biblioteca

    _show(biblioteca.rescan(args.nombre))
