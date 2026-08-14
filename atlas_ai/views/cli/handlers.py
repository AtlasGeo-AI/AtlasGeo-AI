# ==============================================================================
# SCRIPT_ID: views_cli_handlers
# DESCRIPTION: Handlers de comandos de la vista CLI de AtlasAI (_cmd_*). Cada
#   handler orquesta la logica de dominio de atlas_ai/tools/ y presenta el
#   resultado formateado con ux. Sin LLM.
# INPUTS: {"argparse.Namespace": "argumentos del subcomando"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [json, tools.*, views.cli.common, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlas_ai.tools import graphify_mgr, mcp_mgr, projects, resources  # noqa: E402
from atlas_ai.tools.clients import autoconfigure, detect  # noqa: E402
from atlas_ai.tools.config_store import AtlasConfig  # noqa: E402
from atlas_ai.tools.installer import install_deps  # noqa: E402
from atlas_ai.views.cli import ux  # noqa: E402
from atlas_ai.views.cli.common import _print  # noqa: E402


def _cmd_detect(_args) -> None:
    rep = detect()
    ux.enable_ansi()
    print(ux.rule("Clientes LLM detectados"))
    for name, info in rep.items():
        state = ux.ok("detectado") if info["bin_detected"] else ux.dim("no detectado")
        cfg = info["config_existing"] or ux.dim("(sin config)")
        print(f"  {ux.bold(name):<14} {state}  {cfg}")
    print()


def _cmd_install(args) -> None:
    rep = install_deps(ask=True, yes=args.yes, setup_obsidian=not args.no_obsidian)
    for step in rep.get("steps", []):
        for key, value in step.items():
            if isinstance(value, dict):
                continue
            if "ya_instalado" in str(value) or "ok" in str(value) or "instaladas" in str(value):
                print(ux.ok(f"{key}: {value}"))
            elif "omitido" in str(value) or "avisar" in str(value) or "fallo" in str(value):
                print(ux.warn(f"{key}: {value}"))
            else:
                print(ux.dim(f"{key}: {value}"))
    print()


def _cmd_setup(args) -> None:
    from atlas_ai.tools.clients import build_gateway_mcp
    from atlas_ai.paths import ensure_user_environment

    # Paso 1: inicializar el entorno de usuario en ~/.atlasai/ (idempotente).
    env = ensure_user_environment()
    print(ux.rule("Entorno de usuario (~/.atlasai/)"))
    print(f"  {ux.dim('perfil')} {env['profile_dir']}")
    for name, path in env["ensured"].items():
        print(f"  {ux.dim(name):<16} {path}")
    if env["created_dirs"] or env["created_files"]:
        print(ux.ok(f"  creado: {len(env['created_dirs'])} carpetas, "
                    f"{len(env['created_files'])} archivos"))
    print()

    if args.manual:
        _print({"modo": "manual", "copia": build_gateway_mcp(args.runner)})
        return
    if not args.auto:
        print(ux.warn("¿Escribir el JSON MCP en el archivo de config del cliente detectado?"))
        ok = input(ux.c("[s/N] ")).strip().lower() in ("s", "si", "sí", "y")
        if not ok:
            print(ux.dim("Modo manual: solo se muestra el JSON."))
            _print({"modo": "manual", "copia": build_gateway_mcp(args.runner)})
            return
    rep = autoconfigure(args.client, args.runner, args.target)
    for w in rep.get("written", []):
        for name, info in w.items():
            print(ux.ok(f"{name}: config escrito en {info['path']} "
                        f"(merged {len(info['merged_servers'])} servidor(es))"))
    for s in rep.get("skipped", []):
        for name, why in s.items():
            print(ux.err(f"{name}: {why}"))
    print()


def _cmd_add_mcp(args) -> None:
    rep = mcp_mgr.add_mcp(args.source, args.name, yes=args.yes)
    if rep.get("estado") == "cancelado":
        print(ux.warn("MCP cancelado"))
        return
    print(ux.ok(f"MCP '{rep['mcp']}' registrado"))
    print(f"  {ux.dim('ruta')}  {rep['path']}")
    print(f"  {ux.dim('entry')} {rep['entry']}")
    print(f"  {ux.dim('deps')}  {json.dumps(rep.get('install', {}), ensure_ascii=False)}")
    print()


def _cmd_rm_mcp(args) -> None:
    rep = mcp_mgr.remove_mcp(args.name, yes=args.yes, delete_folder=args.delete)
    print(ux.ok(f"MCP '{rep.get('mcp')}': {rep.get('estado')}"))
    print()


def _cmd_update_mcp(args) -> None:
    rep = mcp_mgr.update_mcp(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.warn(f"MCP '{args.name}': no registrado"))
        return
    print(ux.ok(f"MCP '{rep.get('mcp')}': {rep.get('estado')}"))
    if rep.get("salida"):
        print(f"  {ux.dim(rep['salida'])}")
    print()


def _cmd_use(args) -> None:
    names = ["*"] if "all" in args.names else list(dict.fromkeys(args.names))
    rep = mcp_mgr.use_mcps(names, AtlasConfig())
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    print(ux.ok(f"MCPs activos: {', '.join(rep['use_mcps'])}"))
    print()


def _cmd_list(args) -> None:
    cfg = AtlasConfig()
    if args.what == "skills":
        _print(resources.list_skills(cfg))
    else:
        _print(mcp_mgr.list_mcps(cfg))


def _cmd_rm(args) -> None:
    handler = {
        "skill": resources.remove_skill,
    }[args.what]
    rep = handler(args.name)
    print(ux.ok(f"{args.what} '{rep.get(args.what, args.name)}': {rep.get('estado')}") if rep.get("estado") != "no_registrado"
          else ux.warn(f"{args.what} '{args.name}': {rep.get('estado')}"))
    print()


def _cmd_ui(args) -> None:
    from atlas_ai.views.webui import run_server

    run_server(port=args.port)


def _cmd_add_spatial_db(args) -> None:
    rep = resources.add_spatial_db(args.name, args.path)
    if rep.get("estado") == "no_encontrado":
        print(ux.err(f"BD no encontrada: {rep['path']}"))
        return
    print(ux.ok(f"BD espacial '{rep['db']}' registrada -> {rep['path']}"))
    print()


def _cmd_list_spatial_dbs(_args) -> None:
    _print(resources.list_spatial_dbs(AtlasConfig()))


def _cmd_graphify(args) -> None:
    if args.action == "list":
        _print(graphify_mgr.status())
        return
    if args.action == "update":
        rep = graphify_mgr.update()
        if rep.get("code", -1) == -1:
            print(ux.err(rep.get("error", "graphify no disponible")))
        elif rep.get("code") == 0:
            print(ux.ok("Grafo actualizado en graphify-out/"))
        else:
            print(ux.warn(f"Graphify update con código {rep.get('code')}"))
            print(f"  {ux.dim(rep.get('salida', ''))[:400]}")
        return
    plats = getattr(args, "platforms", None) or graphify_mgr.DEFAULT_PLATFORMS
    if args.action == "install":
        rep = graphify_mgr.install(plats)
    else:
        rep = graphify_mgr.uninstall(plats)
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    for res in rep.get("results", []):
        estado = "ok" if res.get("code") == 0 else "fallo"
        fn = ux.ok if res.get("code") == 0 else ux.err
        print(fn(f"graphify {args.action} '{res['platform']}': {estado}"))
        salida = (res.get("salida") or "").strip()
        if salida:
            print(f"  {ux.dim(salida[:400])}")
    print()


def _cmd_rm_spatial_db(args) -> None:
    rep = resources.remove_spatial_db(args.name)
    if rep.get("estado") == "no_registrada":
        print(ux.warn(f"BD '{args.name}': no registrada"))
        return
    print(ux.ok(f"BD espacial '{args.name}': {rep['estado']}"))
    print()


def _cmd_add_postgis(args) -> None:
    rep = resources.add_postgis_conn(
        args.name,
        host=args.host,
        port=args.port,
        user=args.user,
        password=args.password,
        dbname=args.dbname,
    )
    print(ux.ok(f"Conexión PostGIS '{rep['conn']}' registrada ({rep['host']}:{rep['port']}/{rep['dbname']} as {rep['user']})"))
    if not rep.get("password_set"):
        print(ux.warn("Sin contraseña: el LLM podrá listar, pero las consultas fallarán si el server exige auth."))
    print()


def _cmd_list_postgis(_args) -> None:
    _print(resources.list_postgis_conns(AtlasConfig()))


def _cmd_rm_postgis(args) -> None:
    rep = resources.remove_postgis_conn(args.name)
    if rep.get("estado") == "no_registrada":
        print(ux.warn(f"Conexión '{args.name}': no registrada"))
        return
    print(ux.ok(f"Conexión PostGIS '{args.name}': {rep['estado']}"))
    print()


def _cmd_add_workspace(args) -> None:
    rep = resources.add_workspace(args.name, args.path, create=bool(getattr(args, "create", False)))
    if rep.get("estado") == "no_encontrado":
        print(ux.err(f"Carpeta no encontrada: {rep['ruta']}"))
        return
    print(ux.ok(f"Workspace '{rep['workspace']}' cargado -> {rep['path']}"))
    print("  Catálogo: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items()) if v))
    if rep.get("project"):
        print(ux.ok(f"Proyecto registrado: .atlas/ en {rep['project']['atlas_dir']}"))
    print()


def _cmd_rescan_workspace(args) -> None:
    rep = resources.rescan_workspace(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.err(f"Workspace '{args.name}': no registrado"))
        return
    print(ux.ok(f"Workspace '{rep['workspace']}' re-escaneado"))
    print("  Catálogo: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items()) if v))
    print()


def _cmd_list_workspaces(_args) -> None:
    _print(resources.list_workspaces(AtlasConfig()))


def _cmd_rm_workspace(args) -> None:
    rep = resources.remove_workspace(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.warn(f"Workspace '{args.name}': no registrado"))
        return
    print(ux.ok(f"Workspace '{args.name}': {rep['estado']}"))
    print()


def _cmd_project_list(_args) -> None:
    ux.enable_ansi()
    plist = projects.list()
    print(ux.rule("Proyectos registrados (retomar sin recargar)"))
    if not plist:
        print(ux.dim("  Sin proyectos. Registra un workspace y Atlas creará .atlas/ + la ficha en el registro."))
        return
    for p in plist:
        counts = ", ".join(f"{k}={v}" for k, v in sorted(p.get("counts", {}).items()) if v) or "-"
        print(f"  {ux.bold(p['name']):<20} {ux.dim(p['path'])}")
        print(f"    {'atlas':<20} {p.get('atlas_dir', '-')}  [{counts}]")
    print()


def _cmd_project_resume(args) -> None:
    ux.enable_ansi()
    rep = projects.resume(args.name)
    if rep.get("estado") == "no_registrado":
        print(ux.err(f"Proyecto '{args.name}': no registrado"))
        return
    print(ux.rule(f"Proyecto: {args.name}"))
    print(f"  {ux.dim('ruta')}   {rep['path']}")
    print(f"  {ux.dim('mapa')}   {rep.get('md_path', '-')}")
    print()
    print(rep.get("markdown", "(sin markdown)")[:3000])
    print()


def _cmd_project_rm(args) -> None:
    ok = projects.remove(args.name)
    if not ok:
        print(ux.warn(f"Proyecto '{args.name}': no registrado"))
        return
    print(ux.ok(f"Proyecto '{args.name}' eliminado del registro maestro"))
    print()


def _cmd_add_skill(args) -> None:
    rep = resources.add_skill(args.name_or_path, yes=args.yes)
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    print(ux.ok(f"Skill '{rep['skill']}' {rep['estado']} -> {rep['path']}"))
    print()


def _cmd_project(args) -> None:
    {"list": _cmd_project_list, "resume": _cmd_project_resume, "rm": _cmd_project_rm}[args.action](args)


__all__ = [name for name in globals() if name.startswith("_cmd_")]