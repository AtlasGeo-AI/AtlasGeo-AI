# ==============================================================================
# SCRIPT_ID: views_cli_handlers
# DESCRIPTION: Handlers de comandos de la vista CLI de AtlasGeo AI (_cmd_*). Cada
#   handler orquesta la logica de dominio de atlasgeo_ai/tools/ y presenta el
#   resultado formateado con ux. Sin LLM.
# INPUTS: {"argparse.Namespace": "argumentos del subcomando"}
# OUTPUTS: {"stdout": "reportes formateados"}
# DEPENDENCIES: [json, tools.*, views.cli.common, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlasgeo_ai.tools import projects, resources  # noqa: E402
from atlasgeo_ai.tools.clients import autoconfigure, detect  # noqa: E402
from atlasgeo_ai.tools.config_store import AtlasConfig  # noqa: E402
from atlasgeo_ai.views.cli import ux  # noqa: E402
from atlasgeo_ai.views.cli.common import _print  # noqa: E402


def _cmd_detect(_args) -> None:
    rep = detect()
    ux.enable_ansi()
    print(ux.rule("Clientes LLM"))
    for name, info in rep.items():
        if info.get("configured"):
            state = ux.ok("configurado")
        elif info["bin_detected"] or info.get("installed"):
            state = ux.dim("detectado (sin config)")
        else:
            state = ux.dim("no detectado")
        cfg = info["config_existing"] or ux.dim("(sin config)")
        print(f"  {ux.bold(name):<14} {state}  {cfg}")
    print()


def _cmd_install(args) -> None:
    if getattr(args, "action", None) == "extras":
        from atlasgeo_ai.commands import extras_cmd

        extras_cmd.run(args)
        return

    from atlasgeo_ai.tools.installer import install_component

    rep = install_component(
        component=getattr(args, "action", None) or "all",
        yes=bool(getattr(args, "yes", False)),
    )
    _print_install_report(rep)


def _cmd_init(args) -> None:
    """Asistente de instalacion (ver views/cli/wizard.py): equipo, checklist, datos opcionales, resumen."""
    from atlasgeo_ai.views.cli import wizard

    wizard.run(default=bool(getattr(args, "default_flag", False)))


def _print_install_report(rep: dict) -> None:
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
    for key, comp in (("spatialite", "SpatiaLite"), ("postgis", "PostGIS")):
        info = rep.get(key) or {}
        if not info:
            continue
        estado = info.get("estado", str(info))
        if estado in ("instalado", "detectado", "ya_instalado", "instalador_lanzado",
                      "configurado", "ya_configurado", "descargado"):
            print(ux.ok(f"{key}: {estado} -> {info.get('ruta') or info.get('archivo') or info.get('token') or ''}".rstrip(" -> ")))
        elif estado in ("omitido", "sin_token", "no_soportado", "solo_windows"):
            print(ux.warn(f"{key}: {estado}  {info.get('detalle', '')}"))
        else:
            print(ux.err(f"{key}: {estado}  {info.get('detalle', '')}"))
    for key in ("arcgis", "rustgis"):
        info = rep.get(key) or {}
        if not info:
            continue
        if info.get("instalado"):
            print(ux.ok(f"{key}: {info.get('mensaje', 'instalado')}"))
        else:
            print(ux.warn(f"{key}: {info.get('mensaje', 'no instalado')}"))
    print()


def _cmd_brains(args) -> None:
    from atlasgeo_ai.tools import knowledge

    if args.action == "status":
        st = knowledge.status()
        print(ux.rule("Cerebros de conocimiento"))
        print(f"  {ux.dim('lo aprendido se guarda en')} {ux.bold(st['escritura'])}   (el BASE solo guarda skills y documentos)")
        print()
        for key in ("base", "learning"):
            info = st.get(key) or {}
            extra = ux.dim("  (SOLO LECTURA)") if info.get("solo_lectura") else ""
            print(f"  {ux.bold(key):<10} {info.get('dir', '?')}{extra}")
            if key == "learning":
                print(f"  {ux.dim('archivos'):<10} {info.get('archivos', 0)}   ({info.get('tipo', '?')})")
            else:
                print(f"  {ux.dim('contenido'):<10} {info.get('contenido', '?')}   ({info.get('tipo', '?')})")
        legacy = knowledge.drop_legacy_external_notes()
        if legacy:
            print(ux.warn("Las carpetas de notas 'conectadas' ya no se usan; se quitaron de tu configuracion:"))
            for ruta in legacy:
                print(ux.dim(f'  {ruta}  ->  atlasgeo brains import-obsidian "{ruta}"'))
        print()
        return
    if args.action == "list":
        from atlasgeo_ai.brain import references

        nodes = sorted(references.nodes(include_missing=True),
                       key=lambda n: (n["meta"]["server"], n["meta"]["kind"], n["meta"]["ref"]))
        print(ux.rule("Reutilizables en el cerebro (referencias, sin codigo)"))
        if not nodes:
            print(ux.dim("  Todavia no hay tools, scripts, analisis ni workflows registrados."))
        for n in nodes:
            meta = n["meta"]
            gone = ux.warn(" (ya no existe)") if meta.get("missing") else ""
            print(f"  {meta['server']:<10} {meta['kind']:<9} {ux.bold(meta['ref'])}{gone}")
            print(ux.dim(f"  {'':<20} {meta.get('run_with', '')}"))
        print()
        return
    if args.action == "import-obsidian":
        from atlasgeo_ai.brain.importer import import_markdown

        rep = import_markdown(args.ruta)
        if "error" in rep:
            print(ux.err(rep["error"]))
        else:
            print(ux.ok(f"Importados {rep['nodos']} nodos y {rep['aristas']} enlaces a la capa {rep['layer']}"))
            print(ux.dim("  " + ", ".join(f"{k}={v}" for k, v in sorted(rep["por_tipo"].items()))))
        print()
        return
    if args.action == "sync":
        from atlasgeo_ai.tools import brain_sync

        rep = brain_sync.sync_all()
        print(ux.ok(f"Cerebro al dia: {rep['tools']['tools']} tools ({rep['tools']['missing']} ya no existen), "
                    f"{rep['scripts']['scripts']} scripts y {rep['workflows']['workflows']} workflows."))
        print(ux.dim("  Earth Engine se mantiene con su rastreo: atlasgeo gee sync"))
        print()
        return
    if args.action == "reindex":
        from atlasgeo_ai.tools import brain_sync

        rep = brain_sync.reindex(aplicar=args.aplicar)
        verbo = "Se quitaron" if rep["aplicado"] else "Se quitarian"
        print(ux.rule("Migracion del cerebro a referencias"))
        print(f"  {verbo} {len(rep['nodos_viejos'])} nodos viejos (scripts con codigo o id sin servidor)")
        print(f"  {verbo} {len(rep['copias_de_codigo'])} copias de codigo de {rep['carpeta_copias']}")
        if not rep["aplicado"]:
            print(ux.dim("  Nada cambio. Para aplicarlo: atlasgeo brains reindex --aplicar"))
        else:
            print(ux.dim("  Earth Engine vuelve a registrar sus scripts en su siguiente rastreo (o atlasgeo gee sync)."))
        print()
        return
    if args.action == "stats":
        from atlasgeo_ai.tools.script_registry import learning_stats

        st = learning_stats()
        print(ux.rule("Ciclo de aprendizaje"))
        print(f"  scripts creados     {st['scripts_created']}")
        print(f"  reutilizados        {st['scripts_reused']}  ({st['reuse_pct']}%)")
        print(f"  ejecuciones totales {st['total_runs']}  ({st['runs_per_script']} por script)")
        for t in st["top"]:
            print(f"    {t['script_id']:<28} {t['runs']} uso(s)  {ux.dim(str(t['server']))}")
        if not st["scripts_created"]:
            print(ux.dim("  Aún no hay scripts guardados con validate_script(save=true)."))
        print()
        return
    if args.action == "export":
        rep = knowledge.export_brain(args.destino)
        if rep.get("estado") == "vacio":
            print(ux.warn("Cerebro BASE vacío: no hay nada que exportar."))
        else:
            print(ux.ok(f"Cerebro BASE exportado ({rep['archivos']} archivos) -> {rep['destino']}"))
            print(ux.dim("  Despliega este .zip en el entorno de producción."))
        print()
        return
    if args.action == "import":
        rep = knowledge.import_brain(args.origen)
        if rep.get("estado") == "no_encontrado":
            print(ux.err(f"Origen no encontrado: {rep['path']}"))
        elif rep.get("estado") == "no_zip":
            print(ux.err(f"'{rep['path']}' no es un .zip de cerebro válido."))
        elif rep.get("estado") == "rechazado":
            print(ux.err(f"No se importó nada: {rep['motivo']}"))
        else:
            print(ux.ok(f"Cerebro BASE importado ({rep['archivos']} archivos) desde {rep['origen']}"))
            print(ux.dim("  El grafo BASE se reemplazó por el del .zip; en producción queda de solo lectura."))
        print()
        return


def _cmd_setup(args) -> None:
    from atlasgeo_ai.tools.clients import (
        CLIENTS,
        build_client_payload,
        remove_client_config,
    )
    from atlasgeo_ai.paths import ensure_user_environment

    ux.enable_ansi()

    # Modo list: clientes LLM y su config (antes `llm list`).
    if args.action == "list":
        rep = detect()
        configured = {n: i for n, i in rep.items() if i.get("configured")}
        print(ux.rule("Clientes LLM configurados con atlasgeo-gateway"))
        if not configured:
            print(ux.dim("  Ninguno todavía."))
            print(ux.dim("  Configúralos con: atlasgeo setup --auto [--client <cliente>]"))
        else:
            for name, info in configured.items():
                print(f"  {ux.bold(name):<14} {ux.ok('OK')}  {info['config_existing']}  ({info['format']})")
        print()
        return

    # Modo remove: quitar el MCP atlasgeo-gateway de la config de un cliente, o de todos con --all.
    if args.remove:
        if getattr(args, "all", False):
            clients = list(CLIENTS)
        else:
            client = args.remove if isinstance(args.remove, str) else args.client
            if not client:
                print(ux.err("Indica el cliente (atlasgeo setup --remove <cliente>) o usa --all para quitarlo de todos."))
                print()
                return
            clients = [client]
        for client in clients:
            rep = remove_client_config(client, args.target if len(clients) == 1 else None)
            estado = rep.get("estado")
            if estado == "no_encontrado":
                if len(clients) == 1:
                    print(ux.warn(f"{client}: no se encontró archivo de config."))
            elif estado == "no_json":
                print(ux.err(f"{client}: '{rep['path']}' no es JSON válido."))
            elif estado == "no_registrado":
                if len(clients) == 1:
                    print(ux.dim(f"{client}: atlasgeo-gateway no estaba registrado en {rep['path']}"))
            else:
                print(ux.ok(f"{client}: atlasgeo-gateway eliminado de {rep['path']}"))
        print()
        return

    # Paso 1: inicializar el entorno de usuario en ~/.atlasgeo/ (idempotente).
    env = ensure_user_environment()
    print(ux.rule("Entorno de usuario (~/.atlasgeo/)"))
    print(f"  {ux.dim('perfil')} {env['profile_dir']}")
    for name, path in env["ensured"].items():
        print(f"  {ux.dim(name):<16} {path}")
    if env["created_dirs"] or env["created_files"]:
        print(ux.ok(f"  creado: {len(env['created_dirs'])} carpetas, "
                    f"{len(env['created_files'])} archivos"))
    print()

    # Modo escritura: solo con --auto (--manual o nada = solo mostrar).
    if args.auto:
        rep = autoconfigure(args.client, args.runner, args.target)
        for w in rep.get("written", []):
            for name, info in w.items():
                print(ux.ok(f"{name}: config escrito en {info['path']} "
                            f"(merged {len(info['merged_servers'])} servidor(es))"))
        for s in rep.get("skipped", []):
            for name, why in s.items():
                print(ux.err(f"{name}: {why}"))
        print()
        return

    # Modo vista (default o --manual): JSON exacto del cliente (o --manual <cliente>).
    client = args.manual if isinstance(args.manual, str) else args.client
    names = [client] if client else list(CLIENTS)
    ux.enable_ansi()
    print(ux.rule("Configuración MCP por cliente (solo vista, no escribe)"))
    for name in names:
        spec = CLIENTS[name]
        target = next((p for p in spec["targets"]() if p.exists()), spec["targets"]()[0])
        print(f"\n{ux.bold(name.upper())}  ->  {target}")
        print(ux.dim(f"  formato: {spec.get('format', 'json')} | runner: {args.runner}"))
        _print(build_client_payload(name, args.runner))
    print()
    print(ux.dim("Para ESCRIBIR el MCP en la config del cliente:  atlasgeo setup --auto [--client <cliente>]"))
    print()


def _cmd_mcp(args) -> None:
    from atlasgeo_ai.commands import mcp_cmd

    handler = {
        "list": mcp_cmd.cmd_list,
        "connect": mcp_cmd.cmd_connect,
        "disconnect": mcp_cmd.cmd_disconnect,
        "connections": mcp_cmd.cmd_connections,
    }[args.action]
    handler(args)


def _cmd_skill(args) -> None:
    from atlasgeo_ai.commands import skill_cmd

    handler = {
        "list": skill_cmd.cmd_list,
        "remove": skill_cmd.cmd_remove,
        "validate": skill_cmd.cmd_validate,
        "sync-brain": skill_cmd.cmd_sync_brain,
    }[args.action]
    handler(args)


def _cmd_gee(args) -> None:
    from atlasgeo_ai.commands import gee_cmd

    {"status": gee_cmd.cmd_status, "login": gee_cmd.cmd_login, "project": gee_cmd.cmd_project,
     "verify": gee_cmd.cmd_verify, "logout": gee_cmd.cmd_logout,
     "install-js": gee_cmd.cmd_install_js, "tools": gee_cmd.cmd_tools, "scripts": gee_cmd.cmd_scripts,
     "move": gee_cmd.cmd_move, "delete": gee_cmd.cmd_delete, "sync": gee_cmd.cmd_sync, "follow": gee_cmd.cmd_follow,
     "unfollow": gee_cmd.cmd_unfollow}[args.action](args)


def _cmd_colab(args) -> None:
    from atlasgeo_ai.commands import colab_cmd

    {"status": colab_cmd.cmd_status, "login": colab_cmd.cmd_login, "logout": colab_cmd.cmd_logout,
     "enable-api": colab_cmd.cmd_enable_api, "config": colab_cmd.cmd_config, "machines": colab_cmd.cmd_machines,
     "connect": colab_cmd.cmd_connect, "stop": colab_cmd.cmd_stop, "interrupt": colab_cmd.cmd_interrupt,
     "restart": colab_cmd.cmd_restart, "run": colab_cmd.cmd_run, "history": colab_cmd.cmd_history,
     "files": colab_cmd.cmd_files, "upload": colab_cmd.cmd_upload, "download": colab_cmd.cmd_download,
     "drive": colab_cmd.cmd_drive, "notebook": colab_cmd.cmd_notebook, "layer": colab_cmd.cmd_layer,
     "report": colab_cmd.cmd_report, "script": colab_cmd.cmd_script}[args.action](args)


def _cmd_supabase(args) -> None:
    from atlasgeo_ai.commands import supabase_cmd

    {"status": supabase_cmd.cmd_status, "connect": supabase_cmd.cmd_connect, "test": supabase_cmd.cmd_test,
     "disconnect": supabase_cmd.cmd_disconnect}[args.action](args)


def _cmd_preflight(args) -> None:
    from atlasgeo_ai.commands import db_cmd

    db_cmd.db_preflight(args)


def _cmd_migrate(args) -> None:
    from atlasgeo_ai.commands import migrate_cmd

    migrate_cmd.cmd_migrate(args)


def _cmd_experts(args) -> None:
    from atlasgeo_ai.commands import experts_cmd

    {"list": experts_cmd.cmd_list, "show": experts_cmd.cmd_show, "install": experts_cmd.cmd_install}[args.action](args)


def _cmd_spatialite(args) -> None:
    from atlasgeo_ai.commands import db_cmd

    handler = {
        "add": db_cmd.spatialite_add,
        "list": db_cmd.spatialite_list,
        "remove": db_cmd.spatialite_remove,
        "tables": db_cmd.spatialite_tables,
        "extract": db_cmd.spatialite_extract,
        "create": db_cmd.spatialite_create,
        "save": db_cmd.spatialite_save,
    }[args.action]
    handler(args)


def _cmd_postgis(args) -> None:
    from atlasgeo_ai.commands import db_cmd

    handler = {
        "add": db_cmd.postgis_add,
        "list": db_cmd.postgis_list,
        "remove": db_cmd.postgis_remove,
        "enable": db_cmd.postgis_enable,
        "extensions": db_cmd.postgis_extensions,
        "schemas": db_cmd.postgis_schemas,
        "tables": db_cmd.postgis_tables,
        "extract": db_cmd.postgis_extract,
    }[args.action]
    handler(args)


def _cmd_arcgis(args) -> None:
    from atlasgeo_ai.commands import arcgis_cmd

    {
        "install-addin": arcgis_cmd.arcgis_install,
        "uninstall-addin": arcgis_cmd.arcgis_uninstall,
        "status": arcgis_cmd.arcgis_status,
    }[args.action](args)


def _cmd_envi(args) -> None:
    from atlasgeo_ai.commands import envi_cmd

    {
        "install-extension": envi_cmd.envi_install,
        "uninstall-extension": envi_cmd.envi_uninstall,
        "status": envi_cmd.envi_status,
    }[args.action](args)


def _cmd_biblioteca(args) -> None:
    from atlasgeo_ai.commands import biblioteca_cmd

    {
        "add": biblioteca_cmd.biblioteca_add,
        "list": biblioteca_cmd.biblioteca_list,
        "remove": biblioteca_cmd.biblioteca_remove,
        "rescan": biblioteca_cmd.biblioteca_rescan,
        "scripts": biblioteca_cmd.biblioteca_scripts,
    }[args.action](args)


def _cmd_workflow(args) -> None:
    from atlasgeo_ai.commands import biblioteca_cmd

    {
        "add": biblioteca_cmd.workflow_add,
        "list": biblioteca_cmd.workflow_list,
        "show": biblioteca_cmd.workflow_show,
        "remove": biblioteca_cmd.workflow_remove,
        "validate": biblioteca_cmd.workflow_validate,
        "run": biblioteca_cmd.workflow_run,
        "template": biblioteca_cmd.workflow_template,
        "carpeta": biblioteca_cmd.workflow_folder_cmd,
        "editor": biblioteca_cmd.workflow_editor,
        "abrir": biblioteca_cmd.workflow_open,
        "job": biblioteca_cmd.workflow_job,
    }[args.action](args)


def _cmd_tools(args) -> None:
    from atlasgeo_ai.commands import tools_cmd

    {
        "list": tools_cmd.tools_list,
        "show": tools_cmd.tools_show,
        "remove": tools_cmd.tools_remove,
        "import": tools_cmd.tools_import,
        "nativos": tools_cmd.tools_natives,
    }[args.action](args)


def _cmd_metashape(args) -> None:
    from atlasgeo_ai.commands import metashape_cmd

    {
        "install-bridge": metashape_cmd.metashape_install,
        "uninstall-bridge": metashape_cmd.metashape_uninstall,
        "status": metashape_cmd.metashape_status,
        "catalog": metashape_cmd.metashape_catalog,
    }[args.action](args)


def _cmd_rustgis(args) -> None:
    from atlasgeo_ai.commands import rustgis_cmd

    {
        "install-plugin": rustgis_cmd.rustgis_install_plugin,
        "uninstall-plugin": rustgis_cmd.rustgis_uninstall_plugin,
        "status": rustgis_cmd.rustgis_status,
    }[args.action](args)


def _cmd_workspace(args) -> None:
    from atlasgeo_ai.commands import workspace_cmd

    handler = {
        "create": workspace_cmd.workspace_create,
        "add": workspace_cmd.workspace_add,
        "rescan": workspace_cmd.workspace_rescan,
        "list": workspace_cmd.workspace_list,
        "remove": workspace_cmd.workspace_remove,
        "put": workspace_cmd.workspace_put,
        "files": workspace_cmd.workspace_files,
        "config": _workspace_config,
    }[args.action]
    handler(args)


def _workspace_config(args) -> None:
    from atlasgeo_ai.tools import automatizacion
    from atlasgeo_ai.views.cli import ux

    vig = None if args.vigilante is None else args.vigilante == "on"
    cal = None if args.calibracion_fija is None else args.calibracion_fija == "on"
    geoide = None if args.geoide is None else ("" if args.geoide == "ninguno" else args.geoide)
    cambios = (args.errores, vig, geoide, cal)
    res = (automatizacion.set_(args.alias, *cambios) if any(c is not None for c in cambios)
           else _safe_get(args.alias))
    if res.get("error"):
        raise SystemExit(ux.err(res["error"]))
    f = res["fotogrametria"]
    print(f"  {res['workspace']}: errores={res['errores']} · vigilante={'on' if res['vigilante'] else 'off'}")
    print(f"  fotogrametria: geoide={f['geoide'] or 'ninguno (solo UTM)'} · "
          f"calibracion_fija={'on' if f['calibracion_fija'] else 'off'}")


def _safe_get(alias: str) -> dict:
    from atlasgeo_ai.tools import automatizacion

    try:
        return automatizacion.get(alias)
    except KeyError as exc:
        return {"error": str(exc)}


def _cmd_vigilante(args) -> None:
    from atlasgeo_ai.tools import vigilante

    argv = ["--intervalo", str(args.intervalo), "--atascado-min", str(args.atascado_min)]
    if args.confirmacion:
        argv += ["--confirmacion", args.confirmacion, "--workspace", args.workspace or ""]
    vigilante.main(([args.job] if args.job else []) + argv)


def _cmd_confirmacion(args) -> None:
    from atlasgeo_ai.commands import biblioteca_cmd

    {
        "list": biblioteca_cmd.confirmacion_list,
        "aprobar": biblioteca_cmd.confirmacion_decidir,
        "rechazar": biblioteca_cmd.confirmacion_decidir,
    }[args.action](args)


def _cmd_lidar(args) -> None:
    from atlasgeo_ai.commands import lidar_cmd

    {
        "classify": lidar_cmd.lidar_classify,
        "train": lidar_cmd.lidar_train,
        "models": lidar_cmd.lidar_models,
        "info": lidar_cmd.lidar_info,
        "dem": lidar_cmd.lidar_dem,
    }[args.action](args)


def _cmd_ui(args) -> None:
    from atlasgeo_ai.views.webui import run_server

    run_server(port=args.port)


def _cmd_add_workspace(args) -> None:
    rep = resources.add_workspace(args.name, args.path, create=bool(getattr(args, "create", False)),
                                  utm_zone=getattr(args, "utm", "") or "", require_utm=True)
    if rep.get("estado") == "no_encontrado":
        print(ux.err(f"Carpeta no encontrada: {rep['ruta']}"))
        return
    if rep.get("estado") in ("sin_nombre", "utm_requerida"):
        print(ux.err(rep.get("detalle") or "Datos de workspace no validos"))
        return
    print(ux.ok(f"Workspace '{rep['workspace']}' cargado -> {rep['path']}"))
    print("  Catálogo: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items()) if v))
    if rep.get("project"):
        print(ux.ok(f"Proyecto registrado: .atlasgeo/ en {rep['project']['atlasgeo_dir']}"))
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
        print(ux.dim("  Sin proyectos. Registra un workspace y AtlasGeo creará .atlasgeo/ + la ficha en el registro."))
        return
    for p in plist:
        counts = ", ".join(f"{k}={v}" for k, v in sorted(p.get("counts", {}).items()) if v) or "-"
        print(f"  {ux.bold(p['name']):<20} {ux.dim(p['path'])}")
        print(f"    {'atlasgeo':<20} {p.get('atlasgeo_dir', '-')}  [{counts}]")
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


def _cmd_project(args) -> None:
    {"list": _cmd_project_list, "resume": _cmd_project_resume, "rm": _cmd_project_rm}[args.action](args)


def _cmd_memory(args) -> None:
    {"search": _cmd_memory_search, "save": _cmd_memory_save}[args.action](args)


def _cmd_memory_search(args) -> None:

    from atlasgeo_ai.brain.hooks import SOURCE_TYPES, search_memory_sync

    SOURCE_KEYS = tuple(SOURCE_TYPES)

    sources = None
    if getattr(args, "sources", None):
        sources = [s.strip() for s in args.sources.split(",") if s.strip()]
        bad = [s for s in sources if s not in SOURCE_KEYS]
        if bad:
            print(ux.err(f"Fuentes inválidas: {', '.join(bad)} (usa {', '.join(SOURCE_KEYS)})"))
            print()
            raise SystemExit(2)

    try:
        results = search_memory_sync(args.query, sources, args.limit)
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"Error buscando en memoria: {exc}"))
        print()
        raise SystemExit(1)

    ux.enable_ansi()
    print(ux.rule(f"Memoria — resultados para «{args.query}»"))
    if not results:
        print(ux.dim("  Sin resultados."))
        print()
        return
    for r in results:
        print(f"  {ux.bold(r['source']):<10} score={r['score']:<4} {ux.dim(r['layer'] + ' · ' + r['id'])}")
        print(f"    {r['title']}")
        print(f"    {ux.dim(r['snippet'])}")
        print()


def _cmd_memory_save(args) -> None:
    from atlasgeo_ai.brain import get_brain

    topic = getattr(args, "topic", None) or " ".join(args.nota.split()[:6]) or "nota_cli"
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if getattr(args, "tags", None) else []
    about = getattr(args, "sobre", None)
    try:
        brain = get_brain()
        if about and brain.subject_id(about) is None:
            print(ux.err(f"'{about}' no esta en el cerebro: usa el nombre de una tool, script, analisis, workflow o "
                         "programa (gee, qgis...)."))
            print()
            raise SystemExit(1)
        node = brain.learn("lesson", topic, args.nota, about=about, tags=tags) if about else brain.note(
            topic, args.nota, tags=tags)
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"No se pudo guardar la nota: {exc}"))
        print()
        raise SystemExit(1)
    print(ux.ok(f"Nota guardada en el cerebro ({node['layer']}): {node['id']}"))
    print()


def _cmd_gateway(args) -> None:
    {
        "status": _cmd_gateway_status,
        "stop": _cmd_gateway_stop,
        "start": _cmd_gateway_start,
        "restart": _cmd_gateway_restart,
        "reload": _cmd_gateway_reload,
    }[args.gateway_cmd](args)


def _probe_daemon_status() -> dict | None:
    """Sonda síncrona al daemon compartido (comando de control 'status');
    None si no hay ninguno vivo en el puerto configurado."""
    import asyncio

    from atlasgeo_ai.gateway import daemon as gw_daemon

    async def _probe():
        return await gw_daemon.send_control_command(
            gw_daemon.daemon_port(), {"cmd": "status"}
        )

    try:
        resp = asyncio.run(_probe())
    except Exception:  # noqa: BLE001
        return None
    # Una respuesta {"ok": false} (token rechazado) no es un daemon "activo".
    return resp if resp and resp.get("ok") else None


def _cmd_gateway_status(_args) -> None:
    """Daemon compartido (vivo/clientes) + backends, llamadas en ejecución,
    jobs y actividad reciente.

    El gateway (atlasgeo-gateway) corre en un proceso separado de esta CLI, sin
    memoria compartida (ver obsidian/AtlasGeo AI/Memoria/errores_frecuentes.md) —
    por eso la parte de backends/actividad LEE el JSONL de eventos
    (core/activity_store.py); la parte de "daemon compartido" sí es una sonda
    en vivo (TCP local) porque para eso existe (ver gateway/daemon.py).
    """
    from atlasgeo_ai.tools.gateway_activity import gateway_activity

    ux.enable_ansi()
    print(ux.rule("Gateway — estado"))

    daemon_status = _probe_daemon_status()
    if daemon_status:
        uptime_s = daemon_status.get("uptime_s")
        uptime = f", arriba {uptime_s:.0f}s" if isinstance(uptime_s, (int, float)) else ""
        print(
            ux.ok(
                f"Daemon compartido activo (pid={daemon_status.get('pid')}, "
                f"{daemon_status.get('clients', 0)} cliente(s) conectado(s){uptime})"
            )
        )
    else:
        print(ux.warn("Sin daemon compartido vivo (se arranca solo con la próxima ventana que conecte)."))

    data = gateway_activity()
    backends = data["backends"]

    if not backends:
        print(ux.warn("Sin datos aún: arranca el gateway (atlasgeo-gateway) para ver su estado aquí."))
        print()
        return

    print(f"\n  {ux.bold('Backends')}")
    for name, info in sorted(backends.items()):
        if info["status"] in ("idle", "unconfigured"):      # del catalogo: aun sin eventos del gateway
            note = info.get("note") or ""
            label = "sin configurar" if info["status"] == "unconfigured" else "sin iniciar"
            print(ux.dim(f"  ·  {name:<16} {label:<15} {note}"))
            continue
        up = info["status"] == "up"
        line = f"{name:<16} {'conectado' if up else 'caído':<10} {info.get('tools', 0)} herramientas · visto {info.get('last_seen') or '-'}"
        print(ux.ok(line) if up else ux.err(line))
        if info.get("reason"):
            print(f"    {ux.dim(info['reason'])}")
        calls = info.get("calls")
        if calls:
            calls_line = (
                f"{calls['total']} llamadas · {calls['success']} ok / "
                f"{calls['error']} error · {calls['avg_latency_ms']:.0f} ms prom."
            )
            print(f"    {ux.dim(calls_line)}")

    running = data.get("running", [])
    print(f"\n  {ux.bold('En ejecución ahora')}")
    if not running:
        print(ux.dim("  Nada en ejecución."))
    for r in running:
        print(f"  ▶ {r['tool']:<28} -> {r['server']:<16} {r['elapsed_s']:.0f}s")

    jobs = data.get("jobs", [])
    if jobs:
        print(f"\n  {ux.bold('Jobs recientes')}")
        for j in jobs[:8]:
            steps = " › ".join(f"{s_['name']}[{s_['status']}]" for s_ in j["steps"])
            dur = f" {j['duration_s']}s" if j.get("duration_s") is not None else ""
            print(f"  {j['status']:<8} {j['name']}{dur}")
            if steps:
                print(f"    {ux.dim(steps)}")

    activity = data["activity"]
    print(f"\n  {ux.bold('Actividad reciente')}")
    if not activity:
        print(ux.dim("  Sin llamadas registradas todavía."))
    for a in activity[:15]:
        mark = "✓" if a["state"] == "ok" else ("⛔" if a["state"] == "circuito abierto" else "✗")
        print(f"  {a['ts']}  {mark} {a['tool']:<28} -> {a['server']:<16} {a['duration_ms']:.0f} ms")
    print()


def _gateway_relay_pids() -> list[int]:
    """PIDs de procesos `atlasgeo-gateway` (relays/gateways que lanzan los clientes LLM), sin el propio.
    Solo nombre de ejecutable; vacio si no se puede listar."""
    import csv
    import os
    import subprocess

    me = os.getpid()
    out: list[int] = []
    try:
        if os.name == "nt":
            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq atlasgeo-gateway.exe", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, timeout=15, check=False)
            for row in csv.reader(res.stdout.splitlines()):
                if len(row) > 1 and row[0].lower() == "atlasgeo-gateway.exe" and row[1].isdigit():
                    out.append(int(row[1]))
        else:
            res = subprocess.run(["pgrep", "-x", "atlasgeo-gateway"], capture_output=True, text=True,
                                 timeout=15, check=False)
            out = [int(x) for x in res.stdout.split() if x.isdigit()]
    except (OSError, subprocess.SubprocessError):
        return []
    return [p for p in out if p != me]


def _install_procs_pids() -> list[int]:
    """PIDs de TODO proceso que corre desde esta instalacion (daemon, relays y backends, tambien los huerfanos
    cuyo padre ya murio), sin esta CLI ni sus ancestros (el .exe lanzador). Se reconocen por vivir bajo
    ``sys.prefix``; son los que bloquean la carpeta al desinstalar/actualizar. Vacio si no se puede listar."""
    import os
    import subprocess
    import sys

    prefix = os.path.normcase(os.path.abspath(sys.prefix))
    me = os.getpid()
    try:
        if os.name == "nt":
            script = (
                "$p=@{};Get-CimInstance Win32_Process|%{$p[[int]$_.ProcessId]=$_};"
                "$keep=@{};$c=" + str(me) + ";while($c -and $p.ContainsKey($c) -and -not $keep.ContainsKey($c))"
                "{$keep[$c]=1;$c=[int]$p[$c].ParentProcessId};"
                "$p.Values|?{-not $keep.ContainsKey([int]$_.ProcessId) -and (($_.ExecutablePath+' '+$_.CommandLine).ToLower()"
                ".Contains($env:ATLAS_PREFIX))}|%{$_.ProcessId}"
            )
            res = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                 capture_output=True, text=True, timeout=60, check=False,
                                 env={**os.environ, "ATLAS_PREFIX": prefix.lower()})
            return [int(x) for x in res.stdout.split() if x.isdigit() and int(x) != me]
        res = subprocess.run(["pgrep", "-f", prefix], capture_output=True, text=True, timeout=15, check=False)
        ppid = os.getppid()
        return [int(x) for x in res.stdout.split() if x.isdigit() and int(x) not in (me, ppid)]
    except (OSError, subprocess.SubprocessError):
        return []


def _kill_tree(pid: int) -> bool:
    import os
    import subprocess

    try:
        if os.name == "nt":
            r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                               timeout=30, check=False)
            return r.returncode == 0
        import signal as _signal

        os.kill(pid, _signal.SIGTERM)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _cmd_gateway_stop(args) -> None:
    """Apaga el daemon compartido (ver _stop_daemon). Con --all cierra ADEMAS los procesos atlasgeo-gateway que
    lanzaron los clientes LLM (relays o gateways autonomos con sus backends): el cliente los muestra como
    desconectados hasta que reinicie su MCP / abra una ventana nueva."""
    _stop_daemon(args)
    if not getattr(args, "all", False):
        remaining = _gateway_relay_pids()
        if remaining:
            print(ux.warn(
                f"Quedan {len(remaining)} proceso(s) atlasgeo-gateway lanzados por clientes LLM (pid {', '.join(map(str, remaining))}). "
                "'stop' solo apaga el daemon compartido; esos procesos son de cada ventana de tu cliente. "
                "Usa 'atlasgeo gateway stop --all' para cerrarlos tambien."))
            print()
        return
    pids = list(dict.fromkeys(_gateway_relay_pids() + _install_procs_pids()))
    if not pids:
        print(ux.ok("No quedan procesos atlasgeo-gateway."))
        print()
        return
    for pid in pids:
        if _kill_tree(pid):
            print(ux.ok(f"pid={pid}: cerrado (con sus backends)."))
        elif pid in _install_procs_pids() or pid in _gateway_relay_pids():
            print(ux.err(f"pid={pid}: no se pudo cerrar."))
    print(ux.dim("  Tu cliente LLM los relanzará al reiniciar su MCP o abrir una ventana nueva."))
    print()


def _cmd_uninstall(_args) -> None:
    """Quita AtlasGeo de los clientes LLM, cierra daemon, gateways y backends y desinstala el paquete con ``uv tool uninstall``.
    La desinstalacion corre desacoplada tras salir esta CLI: en Windows no se puede borrar un .exe en uso."""
    import os
    import subprocess
    import sys
    import time

    ux.enable_ansi()
    _cmd_setup(argparse.Namespace(action=None, remove=True, all=True, client=None, target=None))
    _cmd_gateway_stop(argparse.Namespace(all=True))
    for _ in range(10):                      # los backends tardan un instante en soltar los archivos
        if not _install_procs_pids():
            break
        for pid in _install_procs_pids():
            _kill_tree(pid)
        time.sleep(0.5)
    parts = {x.lower() for x in Path(sys.prefix).parts}
    if not shutil.which("uv") or not {"uv", "tools"} <= parts:
        print(ux.warn("Procesos cerrados. Esta instalación no es de 'uv tool': desinstala con el mismo gestor "
                      "con que la instalaste (p. ej. 'pip uninstall atlasgeo-ai')."))
        print()
        return
    cmd = ("ping -n 3 127.0.0.1 >nul & uv tool uninstall atlasgeo-ai" if os.name == "nt"
           else "sleep 2; uv tool uninstall atlasgeo-ai")
    flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
    subprocess.Popen(cmd, shell=True, creationflags=flags, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    print(ux.ok("Desinstalando atlasgeo-ai en segundo plano. Tu perfil (~/.atlasgeo: cerebro, workspaces) "
                "se conserva; borra esa carpeta a mano si lo quieres quitar también."))
    print()


def _stop_daemon(_args) -> None:
    """Apaga el daemon compartido del gateway (y con él, todos los backends).
    Afecta a TODAS las ventanas conectadas -- sus relays se reconectarán
    (y relanzarán el daemon) en la siguiente llamada a una tool."""
    import asyncio

    from atlasgeo_ai.gateway import daemon as gw_daemon

    ux.enable_ansi()
    port = gw_daemon.daemon_port()

    async def _stop():
        return await gw_daemon.send_control_command(port, {"cmd": "stop"})

    try:
        response = asyncio.run(_stop())
    except Exception:  # noqa: BLE001 - daemon caido/puerto cerrado: seguir con el fallback por PID
        response = None
    if response and response.get("ok"):
        print(ux.ok("Señal de apagado enviada al daemon compartido."))
        print()
        return

    # El puerto de control no respondió: fallback best-effort con el PID del
    # lock file (puede estar obsoleto si el daemon ya murió solo).
    lock = gw_daemon.read_lock_file()
    if not lock:
        print(ux.warn("No hay ningún daemon compartido corriendo."))
        print()
        return

    pid = lock.get("pid")
    import os

    # El lock puede estar corrupto u obsoleto: pid 0/negativo/1 en POSIX mata el
    # grupo de procesos o init, y nuestro propio pid cerraria esta CLI.
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1 or pid == os.getpid():
        print(ux.err(f"Lock del daemon con pid no válido ({pid!r}); se descarta."))
        gw_daemon.remove_lock_file()
        print()
        return
    print(ux.warn(f"El daemon no respondió por el puerto {port}; forzando cierre del pid={pid}."))
    try:
        import signal as _signal

        os.kill(pid, _signal.SIGTERM)
        print(ux.ok(f"Señal enviada al pid={pid}."))
    except (OSError, ProcessLookupError, TypeError) as exc:
        print(ux.err(f"No se pudo cerrar el pid={pid}: {exc}"))
    gw_daemon.remove_lock_file()
    print()


def _wait_daemon_down(port: int, timeout: float = 20.0) -> bool:
    import asyncio
    import time

    from atlasgeo_ai.gateway import daemon as gw_daemon

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not asyncio.run(gw_daemon._port_accepts(port)):
            return True
        time.sleep(0.5)
    return False


def _request_reload(timeout: float = 180.0) -> dict | None:
    """Pide al daemon compartido la recarga en caliente. None si no hay daemon (o no respondio)."""
    import asyncio

    from atlasgeo_ai.gateway import daemon as gw_daemon

    async def _go():
        return await gw_daemon.send_control_command(
            gw_daemon.daemon_port(), {"cmd": "reload"}, timeout=timeout)

    try:
        return asyncio.run(_go())
    except Exception:  # noqa: BLE001 - sin daemon / puerto cerrado
        return None


def _print_reload(resp: dict | None, *, announce_missing: bool = True) -> bool:
    """Imprime el resultado de una recarga; True si el daemon la aplico."""
    if not resp:
        if announce_missing:
            print(ux.warn("No hay daemon compartido vivo: nada que recargar. El próximo arranque del gateway "
                          "(o 'atlasgeo gateway start') ya usará la configuración nueva."))
        return False
    if not resp.get("ok"):
        print(ux.err(resp.get("error") or "El daemon rechazó la recarga."))
        return False
    rep = resp.get("reload") or {}
    parts = []
    for key, label in (("iniciados", "iniciados"), ("reiniciados", "reiniciados"), ("detenidos", "detenidos")):
        if rep.get(key):
            parts.append(f"{label}: {', '.join(rep[key])}")
    print(ux.ok("Gateway recargado" + (" — " + " · ".join(parts) if parts else " — sin cambios en los backends")
                + f" ({len(rep.get('mantenidos') or [])} sin tocar)."))
    for err in rep.get("errores") or []:
        print(ux.err(f"  backend con error: {err}"))
    return True


def _cmd_gateway_reload(_args) -> None:
    """Recarga en caliente: MCPs nuevos/quitados/cambiados y .env, SIN cortar las ventanas conectadas."""
    ux.enable_ansi()
    print(ux.rule("Gateway — recarga"))
    ok = _print_reload(_request_reload())
    if ok:
        print(ux.dim("  Si tu cliente LLM no ve las tools nuevas, reconecta su MCP o abre una conversación nueva."))
    print()


def _cmd_gateway_start(_args) -> None:
    """Levanta el daemon compartido si no hay uno (desacoplado de esta consola)."""
    import asyncio

    from atlasgeo_ai.gateway import daemon as gw_daemon

    ux.enable_ansi()
    port = gw_daemon.daemon_port()
    if _probe_daemon_status():
        print(ux.ok(f"El daemon compartido ya está activo en el puerto {port}."))
        print()
        return
    gw_daemon.spawn_detached_daemon(port)
    print(ux.dim(f"  Arrancando el daemon en el puerto {port} y sus backends..."))
    if asyncio.run(gw_daemon.wait_for_daemon(port, timeout=45.0)):
        st = _probe_daemon_status() or {}
        print(ux.ok(f"Daemon compartido activo (pid={st.get('pid', '?')})."))
    else:
        print(ux.err("El daemon no respondió a tiempo; revisa ~/.atlasgeo/logs/gateway.log"))
        print()
        raise SystemExit(1)
    print()


def _cmd_gateway_restart(args) -> None:
    """stop + start: reinicia el daemon compartido (recarga código, config y backends)."""
    from atlasgeo_ai.gateway import daemon as gw_daemon

    ux.enable_ansi()
    _stop_daemon(args)
    if not _wait_daemon_down(gw_daemon.daemon_port()):
        print(ux.err("El daemon no liberó el puerto a tiempo; usa 'atlasgeo gateway stop' y reintenta."))
        print()
        raise SystemExit(1)
    _cmd_gateway_start(args)


def _cmd_capabilities(args) -> None:
    """Cobertura de tareas GIS por tools (o búsqueda de la tool para una tarea)."""
    from atlasgeo_ai.tools.capabilities import coverage_report, find_tool_for_task

    ux.enable_ansi()
    print(ux.rule("Capacidades de AtlasGeo"))
    if args.query:
        matches = find_tool_for_task(" ".join(args.query), limit=6)
        if not matches:
            print(ux.warn("Sin coincidencias en el catálogo."))
        for m in matches:
            line = f"{m['task']}  ->  {m['mcp']}.{m['tool']}" if m["status"] == "available" else f"{m['task']}  ->  (gap)"
            print(ux.ok(line) if m["status"] == "available" else ux.warn(line))
            if m["hint"]:
                print(f"    {ux.dim(m['hint'])}")
        print()
        return
    rep = coverage_report()
    if args.gaps:
        print(f"\n  {ux.bold('Tareas sin tool (' + str(len(rep['gaps'])) + ')')}")
        for g in rep["gaps"]:
            print(ux.warn(f"[{g['domain']}] {g['task']}"))
            print(f"    {ux.dim(g['hint'])}")
        print()
        return
    print(f"\n  Cobertura: {rep['available']}/{rep['total_tasks']} tareas ({rep['coverage_pct']}%)\n")
    for dom, d in sorted(rep["by_domain"].items()):
        print(f"  {dom:<16} {d['available']}/{d['total']}")
    print(ux.dim("\n  atlasgeo capabilities --gaps   para ver lo que falta"))
    print()


def _cmd_ingest(args) -> None:
    """Convierte documentos (o carpetas enteras) a Markdown localmente (MarkItDown) y los guarda según
    su contenido: normas/teoría -> Docs del cerebro; procedimiento -> skill. Los [[enlaces]] entre ellos
    quedan como conexiones del cerebro."""
    from atlasgeo_ai.tools.ingest import expand_paths, ingest_many

    ux.enable_ansi()
    print(ux.rule("Ingesta de documentos"))
    files = expand_paths(args.paths)
    if not files:
        print(ux.err("Ningún documento legible en las rutas indicadas"))
        raise SystemExit(1)
    kw = {"destino": args.destino, "base": bool(getattr(args, "base", False)),
          "allow_risky": bool(getattr(args, "allow_risky", False))}
    if args.nombre and len(files) == 1:
        kw["name"] = args.nombre
    failed = 0
    for r in ingest_many(files, **kw):
        if not r["ok"]:
            print(ux.err(f"{r['file']}: {r['error']}"))
            for line in r.get("revision_lines") or []:
                print(f"    {ux.dim(line)}")
            failed += 1
            continue
        if r["destino"] == "skill":
            destino = f"skill '{r['skill']}' " + ("actualizada (reemplazó a la anterior)" if r.get("actualizada") else "nueva")
        else:
            destino = "Docs del cerebro"
        auto = " (clasificado automáticamente)" if r.get("clasificado_auto") else ""
        print(ux.ok(f"{r['file']} -> {destino}{auto}"))
        print(f"    {ux.dim(r.get('path') or r.get('full_doc', ''))}")
        if r.get("section_count"):
            print(f"    {ux.dim(str(r['section_count']) + ' nota(s) por sección')}")
        if r.get("enlaces"):
            print(f"    {ux.dim(str(r['enlaces']) + ' conexión(es) con otros documentos')}")
    print()
    if failed:
        raise SystemExit(1)


def _cmd_limpiar(args) -> None:
    """`atlasgeo limpiar [--horas N]`: borra los temporales de AtlasGeo y lo de la papelera con mas de N horas."""
    from atlasgeo_ai.core import tempfiles

    hours = max(0.0, float(args.horas))
    rep = tempfiles.sweep(hours * 3600)
    print(ux.ok(f"Limpieza: {rep['temporales']} temporales y {rep['papelera']} elementos de la papelera "
                f"({rep['bytes'] / 1e6:.1f} MB liberados)."))
    print(ux.dim(f"  Se conserva lo usado en las ultimas {hours:g} h; lo que estaba en uso se borra en la proxima."))
    print()


def _cmd_doctor(_args) -> None:
    import importlib.util
    import logging as _logging
    import platform
    from pathlib import Path as _Path

    from atlasgeo_ai.gateway.config import get_server_registry
    from atlasgeo_ai.gateway.spatial import spatialite_enabled
    from atlasgeo_ai.gateway.vault import VaultManager
    from atlasgeo_ai.paths import obsidian_vault_dir, repo_root

    ux.enable_ansi()
    print(ux.rule("AtlasGeo AI — Diagnóstico del sistema"))

    # --- Servidores MCP registrados (get_server_registry() ya filtra a los
    # que están 'ready' y sin token pendiente; ver ServerSpec.ready). ---
    print(f"\n  {ux.bold('Servidores MCP')}")
    try:
        servers = get_server_registry()
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"No se pudo cargar el registro de servidores: {exc}"))
        servers = []
    if not servers:
        print(ux.warn("Ningún servidor MCP registrado."))
    for spec in servers:
        entry_status = "sin entry_check" if spec.entry_check is None else (
            "existe" if spec.entry_check.exists() else "NO EXISTE"
        )
        line = f"{spec.name:<16} ready={spec.ready!s:<5} entry_check: {entry_status}"
        print(ux.ok(line) if spec.ready else ux.err(line))

    # --- Python ---
    print(f"\n  {ux.bold('Entorno Python')}")
    print(ux.ok(f"versión {platform.python_version()}"))
    print(f"    {ux.dim('ejecutable')} {sys.executable}")
    venv_dir = (repo_root() / ".venv").resolve()
    current_prefix = _Path(sys.prefix).resolve()
    in_repo_venv = current_prefix == venv_dir or venv_dir in current_prefix.parents
    if in_repo_venv:
        print(ux.ok("es el .venv del proyecto"))
    else:
        print(ux.warn(f"no parece ser el .venv del proyecto ({venv_dir})"))

    # --- Dependencias opcionales ---
    print(f"\n  {ux.bold('Dependencias opcionales')}")
    optional = {
        "laspy": "LiDAR",
        "rasterio": "LiDAR / remote sensing",
        "pdal": "LiDAR (motor SMRF/PMF real para classify_ground; via conda, no pip)",
        "pystac_client": "remote sensing (STAC)",
        "psutil": "telemetría opcional de la WebUI",
    }
    for mod, desc in optional.items():
        try:
            found = importlib.util.find_spec(mod) is not None
        except (ImportError, ValueError, ModuleNotFoundError):
            found = False
        line = f"{mod:<16} {desc}"
        print(ux.ok(line) if found else ux.warn(line))

    # --- Binarios externos ---
    print(f"\n  {ux.bold('Binarios externos')}")
    psql = shutil.which("psql")
    print(ux.ok(f"psql (PostGIS)  {psql}") if psql else ux.warn("psql (PostGIS)  no encontrado en PATH"))
    print(ux.ok("mod_spatialite  detectado") if spatialite_enabled()
          else ux.warn("mod_spatialite  no detectado"))

    # --- Software GIS y puertos ---
    from atlasgeo_ai.commands import doctor_cmd

    print(f"\n  {ux.bold('Software GIS y servicios')}")
    for level, label, detail in doctor_cmd.run_checks():
        line = f"{label:<18} {detail}"
        print({"ok": ux.ok, "warn": ux.warn, "err": ux.err}[level](line))

    # --- Vault (Obsidian) ---
    print(f"\n  {ux.bold('Vault (Obsidian)')}")
    try:
        vault_root = obsidian_vault_dir()
        vm = VaultManager(_logging.getLogger("atlasgeo.cli.doctor"), str(vault_root))
        print(ux.ok(f"raíz  {vault_root}") if vault_root.is_dir()
              else ux.err(f"raíz no existe: {vault_root}"))
        for label, d in (
            ("Logs", vm.logs_dir), ("Memoria", vm.memoria_dir),
            ("Scripts", vm.scripts_dir), ("Docs", vm.docs_dir),
        ):
            print(ux.ok(f"{label:<10} {d}") if d.is_dir() else ux.warn(f"{label:<10} falta: {d}"))
    except Exception as exc:  # noqa: BLE001
        print(ux.err(f"Error verificando vault: {exc}"))

    print()


__all__ = [name for name in globals() if name.startswith("_cmd_")]
