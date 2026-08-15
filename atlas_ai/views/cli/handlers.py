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

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent.parent))

from atlas_ai.tools import graphify_mgr, mcp_mgr, projects, resources  # noqa: E402
from atlas_ai.tools.clients import autoconfigure, detect  # noqa: E402
from atlas_ai.tools.config_store import AtlasConfig  # noqa: E402
from atlas_ai.views.cli import ux  # noqa: E402
from atlas_ai.views.cli.common import _print  # noqa: E402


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
    from atlas_ai.tools.installer import install_component

    rep = install_component(
        component=getattr(args, "action", None) or "all",
        yes=bool(getattr(args, "yes", False)),
        no_obsidian=bool(getattr(args, "no_obsidian", False)),
    )
    _print_install_report(rep)


def _cmd_init(args) -> None:
    from atlas_ai.paths import ensure_user_environment
    from atlas_ai.tools import knowledge
    from atlas_ai.tools.installer import ensure_graphify

    yes = bool(getattr(args, "yes", False))
    setup_obsidian = not bool(getattr(args, "no_obsidian", False))
    config = AtlasConfig()
    print(ux.rule("Asistente de inicialización (atlas-ai init)"))

    # ---- Paso 1 (obligatorio): perfil ~/.atlasai/ + graphify + base de conocimiento
    print(ux.ok("Paso 1/4 · Perfil de usuario y entorno"))
    env = ensure_user_environment()
    print(f"  {ux.dim('perfil')}  {env['profile_dir']}")
    for name, path in env.get("ensured", {}).items():
        print(f"  {ux.dim(name):<18} {path}")
    if env["created_dirs"] or env["created_files"]:
        print(ux.ok(f"  creado: {len(env['created_dirs'])} carpetas, "
                    f"{len(env['created_files'])} archivos"))
    print()

    gres = ensure_graphify(ask=True, yes=yes)
    for step in gres.get("steps", []):
        for key, value in step.items():
            text = str(value)
            if "ya_instalado" in text or "instalado" in text:
                print(ux.ok(f"  graphify: {text}"))
            elif "omitido" in text or "fallo" in text or "sin_binario" in text:
                print(ux.warn(f"  graphify: {text}"))
            else:
                print(ux.dim(f"  graphify: {text}"))
    print()

    # ---- Paso 2 (opcional): detectar clientes LLM y elegir a cuáles inyectar
    print(ux.rule("Paso 2/4 · Clientes LLM (inyectar atlas-gateway)"))
    detected = detect()
    for name, info in detected.items():
        if info.get("configured"):
            state = ux.ok("configurado")
        elif info["bin_detected"] or info.get("installed"):
            state = ux.dim("detectado (sin config)")
        else:
            state = ux.dim("no detectado")
        cfg = info["config_existing"] or ux.dim("(sin config)")
        print(f"  {ux.bold(name):<14} {state}  {cfg}")
    candidates = [n for n, info in detected.items() if info["bin_detected"] or info.get("installed") or info["config_existing"]]
    selected: list[str] = []
    if candidates:
        if yes:
            selected = list(dict.fromkeys(candidates))
            print(ux.ok(f"  Configurando (--yes): {', '.join(selected)}"))
        else:
            print(ux.dim("  ¿En qué clientes inyectar la config? (coma separada o Enter = todos)"))
            ans = input(ux.c("  Clientes [all]: ")).strip()
            if ans.lower() in ("", "all", "todos"):
                selected = list(dict.fromkeys(candidates))
            else:
                selected = [s.strip().lower() for s in ans.replace(";", ",").split(",")
                            if s.strip().lower() in detected]
            if not selected:
                selected = list(dict.fromkeys(candidates))
    if selected:
        for name in selected:
            rep = autoconfigure(name, runner="venv")
            for w in rep.get("written", []):
                for n, info in w.items():
                    print(ux.ok(f"  {n}: config escrito en {info['path']} "
                                f"(backup {info.get('backup') or '—'})"))
            for s in rep.get("skipped", []):
                for n, why in s.items():
                    print(ux.err(f"  {n}: {why}"))
    else:
        print(ux.dim("  Sin clientes detectados; se omite la inyección."))
    print()

    # ---- Paso 3 (obligatorio): los dos cerebros + Obsidian opcional
    print(ux.rule("Paso 3/4 · Cerebros de conocimiento"))
    brains = knowledge.ensure_brains()
    print(ux.ok("Cerebro BASE (conocimiento del desarrollador, versionado):"))
    print(f"  {ux.dim('base')}  {brains['base']['dir']}")
    print(ux.ok("Cerebro de APRENDIZAJE (perfil del usuario, no versionado):"))
    for sub, path in brains["learning_subdirs"].items():
        print(f"  {ux.dim('learning/' + sub):<24} {path}")
    if brains["created"]:
        print(ux.ok(f"  creado: {len(brains['created'])} carpetas"))

    # Tras init el modo es development: el agente guarda lo aprendido en el
    # cerebro BASE (se entrena el conocimiento versionado). En producción
    # cambialo con 'atlas-ai brains mode production'.
    knowledge.set_mode("development")
    print(ux.rule("Paso 3a/4 · Modo de aprendizaje del agente"))
    print(ux.ok("  Modo DEVELOPMENT: todo lo que el agente aprende (scripts "
                "validados en el sandbox) se guarda en el cerebro BASE."))
    print(ux.dim("  Así se entrena el cerebro que luego se sube a producción con "
                 "'atlas-ai brains export <destino.zip>'."))
    print(ux.dim("  En producción ('atlas-ai brains mode production') el BASE es "
                 "solo lectura y todo se guarda en el cerebro de APRENDIZAJE."))
    print()

    current = config.get_obsidian()
    vault_path = current.get("vault_path") or ""
    if setup_obsidian:
        print(ux.rule("Paso 3b/4 · Obsidian (opcional: entrenar el cerebro de aprendizaje)"))
        default_vault = str(Path(__file__).resolve().parent.parent.parent.parent / "obsidian")
        ans = input(
            ux.c(f"  ¿Vault de Obsidian para guardar/aprender conocimiento? "
                 f"[{vault_path or 'enter ruta | vacío = omitir'}]: ")
        ).strip()
        if yes:
            if Path(default_vault).is_dir():
                vault_path = str(Path(default_vault).resolve())
                print(ux.ok(f"  Vault por defecto (--yes): {vault_path}"))
            else:
                print(ux.dim("  Sin vault por defecto; se omite."))
        elif ans:
            p = Path(ans).expanduser()
            if p.is_dir():
                vault_path = str(p.resolve())
                print(ux.ok(f"  Vault: {vault_path}"))
            else:
                print(ux.warn(f"  '{ans}' no es un directorio; no se guarda."))
        if vault_path:
            config.set_obsidian(vault_path=vault_path)
        print()
    else:
        print(ux.dim("  --no-obsidian: Obsidian omitido."))
        print()

    # ---- Paso 4 (obligatorio): guardar configuración
    print(ux.rule("Paso 4/4 · Guardando configuración"))
    knowledge.config_brains()
    saved = config.save(config.load())
    print(ux.ok(f"  Configuración guardada en {saved}"))
    print()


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
    obs = rep.get("obsidian") or {}
    if obs.get("token") in ("configurado", "ya_configurado"):
        print(ux.ok(f"obsidian: {obs.get('token')} -> {obs.get('url')}"))
    elif obs.get("estado") == "omitido" or obs.get("estado") == "sin_token":
        print(ux.warn(f"obsidian: {obs.get('estado', 'omitido')}"))
    print()


def _cmd_brains(args) -> None:
    from atlas_ai.tools import knowledge

    if args.action == "status":
        st = knowledge.status()
        modo = ux.ok(st["modo"]) if st["modo"] == "development" else ux.warn(st["modo"])
        print(ux.rule("Cerebros de conocimiento"))
        print(f"  {ux.bold('modo'):<10} {modo}   -> guarda en {ux.bold(st['escritura'])}")
        print()
        for key in ("base", "learning"):
            info = st[key]
            estado = ux.ok("existe") if info["existe"] else ux.err("no existe")
            extra = ux.dim("  (SOLO LECTURA)") if info.get("solo_lectura") else ""
            print(f"  {ux.bold(key):<10} {estado}  {info['dir']}{extra}")
            print(f"  {ux.dim('archivos'):<10} {info['archivos']}   ({info['tipo']})")
        print()
        return
    if args.action == "mode":
        rep = knowledge.set_mode(args.modo)
        if rep.get("estado") == "modo_invalido":
            print(ux.err(f"Modo inválido: {rep['modo']} (usa {rep['valido']})"))
        else:
            escritura = "cerebro BASE" if rep["modo"] == "development" else "cerebro APRENDIZAJE"
            print(ux.ok(f"Modo {rep['modo']}: los scripts guardados van al {escritura}."))
        print()
        return
    if args.action == "list":
        scripts = knowledge.list_scripts()
        brain = knowledge.writable_brain()
        print(ux.rule(f"Scripts guardados (cerebro {brain.upper()})"))
        if not scripts:
            print(ux.dim("  Sin scripts guardados todavía."))
        else:
            for sid, meta in sorted(scripts.items()):
                print(f"  {ux.bold(sid):<28} {ux.dim(str(meta.get('destino') or meta.get('origen', '')))}")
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
        else:
            print(ux.ok(f"Cerebro BASE importado ({rep['archivos']} archivos) desde {rep['origen']}"))
            print(ux.dim("  Fusionado en el cerebro BASE; en producción queda de solo lectura."))
        print()
        return


def _cmd_setup(args) -> None:
    from atlas_ai.tools.clients import (
        CLIENTS,
        build_client_payload,
        remove_client_config,
    )
    from atlas_ai.paths import ensure_user_environment

    ux.enable_ansi()

    # Modo list: clientes LLM y su config (antes `llm list`).
    if args.action == "list":
        rep = detect()
        configured = {n: i for n, i in rep.items() if i.get("configured")}
        print(ux.rule("Clientes LLM configurados con atlas-gateway"))
        if not configured:
            print(ux.dim("  Ninguno todavía."))
            print(ux.dim("  Configúralos con: atlas-ai setup --auto [--client <cliente>]"))
        else:
            for name, info in configured.items():
                print(f"  {ux.bold(name):<14} {ux.ok('OK')}  {info['config_existing']}  ({info['format']})")
        print()
        return

    # Modo remove: quitar el MCP atlas-gateway de la config del cliente.
    if args.remove:
        client = args.remove if isinstance(args.remove, str) else args.client
        if not client:
            print(ux.err("Indica el cliente: atlas-ai setup --remove <cliente>"))
            print()
            return
        rep = remove_client_config(client, args.target)
        if rep.get("estado") == "no_encontrado":
            print(ux.warn(f"{client}: no se encontró archivo de config."))
        elif rep.get("estado") == "no_json":
            print(ux.err(f"{client}: '{rep['path']}' no es JSON válido."))
        elif rep.get("estado") == "no_registrado":
            print(ux.dim(f"{client}: atlas-gateway no estaba registrado en {rep['path']}"))
        else:
            print(ux.ok(f"{client}: atlas-gateway eliminado de {rep['path']} "
                        f"(backup {rep.get('backup') or '—'})"))
        print()
        return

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
    print(ux.dim("Para ESCRIBIR el MCP en la config del cliente:  atlas-ai setup --auto [--client <cliente>]"))
    print()


def _cmd_mcp(args) -> None:
    from atlas_ai.commands import mcp_cmd

    handler = {
        "add": mcp_cmd.cmd_add,
        "list": mcp_cmd.cmd_list,
        "remove": mcp_cmd.cmd_remove,
        "update": mcp_cmd.cmd_update,
    }[args.action]
    handler(args)


def _cmd_skill(args) -> None:
    from atlas_ai.commands import skill_cmd

    handler = {
        "add": skill_cmd.cmd_add,
        "list": skill_cmd.cmd_list,
        "remove": skill_cmd.cmd_remove,
        "update": skill_cmd.cmd_update,
    }[args.action]
    handler(args)


def _cmd_spatialite(args) -> None:
    from atlas_ai.commands import db_cmd

    handler = {
        "add": db_cmd.spatialite_add,
        "list": db_cmd.spatialite_list,
        "remove": db_cmd.spatialite_remove,
    }[args.action]
    handler(args)


def _cmd_postgis(args) -> None:
    from atlas_ai.commands import db_cmd

    handler = {
        "add": db_cmd.postgis_add,
        "list": db_cmd.postgis_list,
        "remove": db_cmd.postgis_remove,
    }[args.action]
    handler(args)


def _cmd_use(args) -> None:
    names = ["*"] if "all" in args.names else list(dict.fromkeys(args.names))
    rep = mcp_mgr.use_mcps(names, AtlasConfig())
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    print(ux.ok(f"MCPs activos: {', '.join(rep['use_mcps'])}"))
    print()


def _cmd_workspace(args) -> None:
    from atlas_ai.commands import workspace_cmd

    handler = {
        "create": workspace_cmd.workspace_create,
        "add": workspace_cmd.workspace_add,
        "rescan": workspace_cmd.workspace_rescan,
        "list": workspace_cmd.workspace_list,
        "remove": workspace_cmd.workspace_remove,
    }[args.action]
    handler(args)


def _cmd_ui(args) -> None:
    from atlas_ai.views.webui import run_server

    run_server(port=args.port)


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


def _cmd_project(args) -> None:
    {"list": _cmd_project_list, "resume": _cmd_project_resume, "rm": _cmd_project_rm}[args.action](args)


__all__ = [name for name in globals() if name.startswith("_cmd_")]