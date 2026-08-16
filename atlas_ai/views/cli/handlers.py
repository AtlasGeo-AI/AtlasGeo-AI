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

import shutil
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

    default = bool(getattr(args, "default_flag", False))
    yes = default
    config = AtlasConfig()
    print(ux.rule("Asistente de inicialización (atlas-ai init)"))
    if default:
        print(ux.dim("  Modo default: valores por defecto, sin preguntar."))
    print()

    # ---- Paso 1 (obligatorio): perfil ~/.atlasai/ + base de conocimiento
    print(ux.ok("Paso 1/6 · Perfil de usuario y entorno"))
    env = ensure_user_environment()
    print(f"  {ux.dim('perfil')}  {env['profile_dir']}")
    for name, path in env.get("ensured", {}).items():
        print(f"  {ux.dim(name):<18} {path}")
    if env["created_dirs"] or env["created_files"]:
        print(ux.ok(f"  creado: {len(env['created_dirs'])} carpetas, "
                    f"{len(env['created_files'])} archivos"))
    print()

    # ---- Paso 2 (opcional): detectar clientes LLM y elegir a cuáles inyectar
    print(ux.rule("Paso 2/6 · Clientes LLM (inyectar atlas-gateway)"))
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
            print(ux.dim("  ¿En qué clientes inyectar la config? (Enter = todos | ejemplo: claude, antigravity)"))
            ans = input(ux.c("  Clientes [all]: ")).strip()
            if ans.lower() in ("", "all", "todos"):
                selected = list(dict.fromkeys(candidates))
            else:
                selected = [s.strip().lower() for s in ans.replace(";", ",").split(",")
                            if s.strip().lower() in candidates]
            if not selected:
                selected = list(dict.fromkeys(candidates))
    if selected:
        for name in selected:
            rep = autoconfigure(name, runner="venv")
            for w in rep.get("written", []):
                for n, info in w.items():
                    print(ux.ok(f"  {n}: config escrito en {info['path']} "
                                f"(backup {info.get('backup') or '�??'})"))
            for s in rep.get("skipped", []):
                for n, why in s.items():
                    print(ux.err(f"  {n}: {why}"))
    else:
        print(ux.dim("  Sin clientes detectados; se omite la inyección."))
    print()

    # ---- Paso 3 (obligatorio): los dos cerebros + modo de aprendizaje
    print(ux.rule("Paso 3/6 · Cerebros de conocimiento y modo de aprendizaje"))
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
    print(ux.rule("Modo de aprendizaje del agente"))
    print(ux.ok("  Modo DEVELOPMENT: todo lo que el agente aprende (scripts "
                "validados en el sandbox) se guarda en el cerebro BASE."))
    print(ux.dim("  Así se entrena el cerebro que luego se sube a producción con "
                 "'atlas-ai brains export <destino.zip>'."))
    print(ux.dim("  En producción ('atlas-ai brains mode production') el BASE es "
                 "solo lectura y todo se guarda en el cerebro de APRENDIZAJE."))
    print()

    # ---- Paso 4 (opcional): Graphify (grafo de conocimiento)
    print(ux.rule("Paso 4/6 · Graphify (grafo de conocimiento)"))
    print(ux.dim("  graphify indexa tu código y documentación como un grafo consultable"))
    print(ux.dim("  que el agente reutiliza entre sesiones (sin LLM). Instala el CLI,"))
    print(ux.dim("  registra el skill y crea la config para el cliente del Paso 2."))
    from atlas_ai.tools.installer import ask_yes, _install_graphify_tool

    if yes:
        instalar = True
        print(ux.ok("  Instalando graphify (--yes)..."))
    else:
        instalar = ask_yes("  ¿Deseas instalar graphify (CLI + skill)?", default=False)
    if instalar:
        if not shutil.which("graphify"):
            uv = shutil.which("uv")
            ok_bool, out = _install_graphify_tool(uv)
            if ok_bool:
                print(ux.ok("  graphify CLI instalado (uv tool install graphifyy)"))
            else:
                print(ux.err(f"  No se pudo instalar graphify: {out[:300]}"))
        else:
            print(ux.ok(f"  graphify ya instalado: {shutil.which('graphify')}"))
        if shutil.which("graphify"):
            reg = graphify_mgr.register()
            if reg.get("code") == 0:
                print(ux.ok("  Skill registrado con tu asistente (graphify install)"))
            else:
                print(ux.warn(f"  graphify install: {reg.get('salida', reg.get('error', ''))[:200]}"))
            targets = [p for p in selected if p in graphify_mgr.VALID_PLATFORMS]
            if not targets:
                targets = list(graphify_mgr.DEFAULT_PLATFORMS)
            rep = graphify_mgr.install(targets)
            for r in rep.get("results", []):
                if r["code"] == 0:
                    print(ux.ok(f"  config creada en {r['platform']} (graphify install {r['platform']})"))
                else:
                    print(ux.warn(f"  {r['platform']}: {r['salida'][:200]}"))
            upd = graphify_mgr.update()
            if upd.get("code", -1) == -1:
                print(ux.warn(upd.get("error", "graphify no disponible")))
            elif upd.get("code") == 0:
                print(ux.ok("  Grafo del usuario generado en ~/.atlasai/graphify-out/"))
            else:
                print(ux.warn(f"  graphify update: código {upd.get('code')}"))
    else:
        print(ux.dim("  graphify omitido. Puedes instalarlo luego con 'atlas-ai install graphify'."))
    print()

    # ---- Paso 5 (opcional): SpatiaLite (datos espaciales locales)
    print(ux.rule("Paso 5/6 · SpatiaLite (extensión SQLite espacial)"))
    print(ux.dim("  SpatiaLite añade funciones espaciales (ST_*) a SQLite/GeoPackage"))
    print(ux.dim("  para procesar datos vectoriales locales. Descarga mod_spatialite"))
    print(ux.dim("  desde la web oficial (Gaia-SINS) y lo guarda en ~/.atlasai/binarios/."))
    from atlas_ai.tools.installer import ask_yes, _install_spatialite_ext

    if yes:
        instalar_spatialite = True
        print(ux.ok("  Instalando SpatiaLite (--yes)..."))
    else:
        instalar_spatialite = ask_yes("  ¿Deseas instalar SpatiaLite (mod_spatialite)?", default=False)
    if instalar_spatialite:
        res = _install_spatialite_ext(yes=yes)
        estado = res.get("estado")
        if estado in ("instalado", "detectado", "ya_instalado"):
            print(ux.ok(f"  mod_spatialite: {estado} → {res.get('ruta', '')}"))
            print(ux.dim("  Registrado en atlas_config.json; se cargará con "
                         "conn.load_extension() automáticamente."))
        elif estado == "solo_windows":
            print(ux.warn(f"  {res.get('detalle', '')}"))
        elif estado == "omitido":
            print(ux.dim(f"  SpatiaLite: {res.get('detalle', 'omitido')}"))
        elif estado in ("fallo_descarga", "fallo_extraccion", "sin_binario",
                        "fallo_instalacion", "no_encontrado", "sin_gestor"):
            print(ux.err(f"  No se pudo instalar SpatiaLite ({estado}: {res.get('detalle', '')})"))
        else:
            print(ux.warn(f"  SpatiaLite: {estado}"))
    else:
        print(ux.dim("  SpatiaLite omitido. Puedes instalarlo luego con "
                     "'atlas-ai install spatialite'."))
    print()

    # ---- Paso 6 (opcional): PostGIS local (PostgreSQL espacial)
    print(ux.rule("Paso 6/6 · PostGIS local (PostgreSQL espacial)"))
    print(ux.dim("  PostGIS añade funciones espaciales (ST_*) a PostgreSQL para"))
    print(ux.dim("  consultas sobre datos vectoriales en el servidor."))
    from atlas_ai.tools.installer import ask_yes, _detect_postgres, _setup_postgis_local

    if default:
        det = _detect_postgres()
        if det["instalado"]:
            print(ux.ok(f"  PostgreSQL detectado: {det['psql']}"))
            print(ux.dim("  (default) No se piden credenciales automáticamente; registra la "
                         "conexión con 'atlas-ai postgis add <alias> --host ... --user ... "
                         "--password ... --dbname ...' cuando quieras activarla."))
        else:
            print(ux.warn("  PostgreSQL NO detectado en este equipo."))
            print(ux.dim("  Para PostGIS: instala PostgreSQL y registra la conexión "
                         "con 'atlas-ai postgis add'."))
    elif yes:
        instalar_postgis = True
        print(ux.ok("  Activando PostGIS (--yes)..."))
        res = _setup_postgis_local(yes=yes)
        estado = res.get("estado")
        if estado == "activado":
            print(ux.ok(f"  PostGIS activado en {res['host']}:{res['port']}/{res['dbname']} "
                        f"(postgis {res['version']})"))
            print(ux.ok(f"  Conexión registrada: '{res['conn']}' en atlas_config.json"))
        elif estado == "sin_postgres":
            print(ux.warn(f"  {res.get('detalle', 'PostgreSQL no detectado.')}"))
        elif estado == "fallo_conexion":
            print(ux.err(f"  No se pudo conectar ni activar PostGIS: {res.get('detalle', '')}"))
        else:
            print(ux.warn(f"  PostGIS: {estado}"))
    else:
        instalar_postgis = ask_yes("  ¿Deseas activar PostGIS local (detectar PostgreSQL)?", default=False)
        if instalar_postgis:
            res = _setup_postgis_local(yes=yes)
            estado = res.get("estado")
            if estado == "activado":
                print(ux.ok(f"  PostGIS activado en {res['host']}:{res['port']}/{res['dbname']} "
                            f"(postgis {res['version']})"))
                print(ux.ok(f"  Conexión registrada: '{res['conn']}' en atlas_config.json"))
            elif estado == "sin_postgres":
                print(ux.warn(f"  {res.get('detalle', 'PostgreSQL no detectado.')}"))
            elif estado == "fallo_conexion":
                print(ux.err(f"  No se pudo conectar ni activar PostGIS: {res.get('detalle', '')}"))
            else:
                print(ux.warn(f"  PostGIS: {estado}"))
        else:
            print(ux.dim("  PostGIS omitido. Puedes registrar conexiones luego con "
                         "'atlas-ai postgis add'."))
    print()

    # ---- Guardar configuración
    print(ux.rule("Guardando configuración"))
    knowledge.config_brains()
    saved = config.save(config.load())
    print(ux.ok(f"  Configuración guardada en {saved}"))

    # Resumen de pendientes (solo en modo default): credenciales/API que exigen
    # config manual porque en este modo no se preguntan.
    if default:
        cfg = config.load()
        conns = cfg.get("postgis_conns", {})
        if not conns:
            print(ux.rule("Configuración manual pendiente"))
            print(ux.warn("  · PostGIS: credenciales de la conexión "
                          "(atlas-ai postgis add <alias>)"))
            print(ux.dim("  Sin ellas el agente no podrá consultar PostGIS."))
    print()

    # Recomendación final: Obsidian para la memoria a largo plazo de Atlas.
    print(ux.rule("Siguiente paso recomendado"))
    print(ux.dim("  Instala Obsidian (https://obsidian.md) para la mejor memoria de Atlas:"))
    print(ux.dim("  tu agente guardará lecciones, logs y scripts entre sesiones en"))
    print(ux.dim("  una bóveda local que podrás ver y editar."))
    print(ux.dim("  Después, configúralo con 'atlas-ai install obsidian' "
                 "(URL del plugin MCP + API key)."))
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
    for key, comp in (("spatialite", "SpatiaLite"), ("postgis", "PostGIS"),
                      ("obsidian", "Obsidian")):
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
                        f"(backup {rep.get('backup') or '�??'})"))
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


def _cmd_update(args) -> None:
    target = getattr(args, "path", None) or "."
    if target in (".", ""):
        target = None  # default: indexa ~/.atlasai y escribe en graphify-out del perfil
    rep = graphify_mgr.update(target)
    if rep.get("code", -1) == -1:
        print(ux.err(rep.get("error", "graphify no disponible")))
        return
    if rep.get("code") == 0:
        print(ux.ok("Grafo del usuario actualizado en ~/.atlasai/graphify-out/"))
        print(f"  {ux.dim(rep.get('salida', ''))[:400]}")
    else:
        print(ux.warn(f"Graphify update con código {rep.get('code')}"))
        print(f"  {ux.dim(rep.get('salida', ''))[:400]}")


def _cmd_graphify(args) -> None:
    if args.action == "list":
        _print(graphify_mgr.status())
        return
    if args.action == "update":
        rep = graphify_mgr.update()
        if rep.get("code", -1) == -1:
            print(ux.err(rep.get("error", "graphify no disponible")))
        elif rep.get("code") == 0:
            print(ux.ok("Grafo del usuario actualizado en ~/.atlasai/graphify-out/"))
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
