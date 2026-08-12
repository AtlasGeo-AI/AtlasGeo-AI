# ==============================================================================
# SCRIPT_ID: atlas_ai_cli
# DESCRIPTION: CLI de AtlasAI (Fases 4 y 5). Interfaz determinista por consola,
#   sin LLM (no consume tokens). Incluye banner, colores ANSI y menú interactivo
#   (atlas-ai sin argumentos). Comandos:
#   detect | install | setup | add-mcp | rm-mcp | update-mcp | use | add/rm/list
#   (skill|agent|provider) | ui
# INPUTS: {"argv": "subcomandos o vacío -> menú interactivo"}
# OUTPUTS: {"stdout": "reportes con formato profesional"}
# DEPENDENCIES: [argparse, cli.*]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from atlas_ai.cli import mcp_mgr, resources  # noqa: E402
from atlas_ai.cli.clients import autoconfigure, detect  # noqa: E402
from atlas_ai.cli.config_store import AtlasConfig  # noqa: E402
from atlas_ai.cli.installer import install_deps  # noqa: E402
from atlas_ai.cli import ux  # noqa: E402


def _print(obj) -> None:
    if isinstance(obj, dict) or isinstance(obj, list):
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(obj)


def _interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


# ---------------------------------------------------------------------------
# Handlers reutilizables (usados por CLI y por el menú interactivo)
# ---------------------------------------------------------------------------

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
    from atlas_ai.cli.clients import build_gateway_mcp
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


def _cmd_use(args) -> None:
    names = ["*"] if "all" in args.names else list(dict.fromkeys(args.names))
    rep = mcp_mgr.use_mcps(names, AtlasConfig())
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    print(ux.ok(f"MCPs activos: {', '.join(rep['use_mcps'])}"))
    print()


def _cmd_add_provider(args) -> None:
    rep = resources.add_provider(args.name, api_key=args.api_key, base_url=args.base_url)
    if rep.get("estado") == "sin_api_key":
        print(ux.err("No se registró el proveedor (sin API key)."))
        return
    print(ux.ok(f"Proveedor '{rep['provider']}' registrado en atlas_config.json"))
    print()


def _cmd_list(args) -> None:
    cfg = AtlasConfig()
    if args.what == "providers":
        _print(resources.list_providers(cfg, reveal=args.reveal))
    elif args.what == "skills":
        _print(resources.list_skills(cfg))
    elif args.what == "agents":
        _print(resources.list_agents(cfg))
    else:
        _print(mcp_mgr.list_mcps(cfg))


def _cmd_rm(args) -> None:
    handler = {
        "skill": resources.remove_skill,
        "agent": resources.remove_agent,
        "provider": resources.remove_provider,
    }[args.what]
    rep = handler(args.name)
    print(ux.ok(f"{args.what} '{rep.get(args.what, args.name)}': {rep.get('estado')}") if rep.get("estado") != "no_registrado"
          else ux.warn(f"{args.what} '{args.name}': {rep.get('estado')}"))
    print()


def _cmd_ui(args) -> None:
    from atlas_ai.cli.webui import run_server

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
    rep = resources.add_workspace(args.name, args.path)
    if rep.get("estado") == "no_encontrado":
        print(ux.err(f"Carpeta no encontrada: {rep['ruta']}"))
        return
    print(ux.ok(f"Workspace '{rep['workspace']}' cargado -> {rep['path']}"))
    print("  Catálogo: " + ", ".join(f"{k}={v}" for k, v in sorted(rep["counts"].items()) if v))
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


# ---------------------------------------------------------------------------
# Argumentos de línea de comandos
# ---------------------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="atlas-ai", description="AtlasAI determinsta (sin LLM)")
    sub = p.add_subparsers(dest="command", required=False)

    sub.add_parser("detect", help="Detecta clientes LLM instalados y sus configs")

    inst = sub.add_parser("install", help="Instala uv, dependencias y configura Obsidian")
    inst.add_argument("--yes", action="store_true", help="Aceptar todo sin preguntar")
    inst.add_argument("--no-obsidian", action="store_true", help="No pedir URL/token de Obsidian")

    setup = sub.add_parser("setup", help="Configura cliente(s) LLM con el JSON MCP del gateway")
    setup.add_argument("--client", choices=["claude", "opencode", "cursor", "antigravity"],
                       help="Solo este cliente (default: todos los detectados)")
    setup.add_argument("--runner", choices=["venv", "uv"], default="venv")
    setup.add_argument("--target", help="Ruta concreta del archivo de config")
    setup.add_argument("--auto", action="store_true", help="Escribir en el archivo detectado")
    setup.add_argument("--manual", action="store_true", help="Solo mostrar JSON o generar atlas_config.json")

    am = sub.add_parser("add-mcp", help="Instala y registra un MCP (URL GitHub o ruta local)")
    am.add_argument("source", help="https://github.com/... o /ruta/local")
    am.add_argument("--name", default=None, help="Nombre del MCP (default: del origen)")
    am.add_argument("--yes", action="store_true", help="Auto-confirmar")

    rm = sub.add_parser("rm-mcp", help="Des-registra (y opcionalmente borra) un MCP")
    rm.add_argument("name")
    rm.add_argument("--delete", action="store_true", help="Borrar también la carpeta")
    rm.add_argument("--yes", action="store_true", help="Auto-confirmar")

    um = sub.add_parser("update-mcp", help="Actualiza un MCP instalado (git pull)")
    um.add_argument("name")

    sub.add_parser("list-mcps", help="Lista MCPs instalados")

    sdb = sub.add_parser("add-spatial-db", help="Registra una BD espacial (SpatiaLite/GeoPackage) para el LLM")
    sdb.add_argument("name", help="Nombre corto (lo verá el LLM)")
    sdb.add_argument("path", help="Ruta al archivo .sqlite/.db/.gpkg (absoluta o relativa al repo)")

    sub.add_parser("list-spatial-dbs", help="Lista las BDs espaciales registradas")

    rmsdb = sub.add_parser("rm-spatial-db", help="Des-registra una BD espacial")
    rmsdb.add_argument("name")

    apg = sub.add_parser("add-postgis", help="Registra una conexión PostGIS (host + credenciales) para el LLM")
    apg.add_argument("name", help="Nombre corto (lo verá el LLM)")
    apg.add_argument("--host", default="localhost", help="Host del servidor PostgreSQL")
    apg.add_argument("--port", type=int, default=5432, help="Puerto (default 5432)")
    apg.add_argument("--user", default="postgres", help="Usuario (default postgres)")
    apg.add_argument("--password", default="", help="Contraseña")
    apg.add_argument("--dbname", default="postgis_db", help="Base de datos a la que conectar")

    sub.add_parser("list-postgis", help="Lista las conexiones PostGIS registradas")

    rmpg = sub.add_parser("rm-postgis", help="Des-registra una conexión PostGIS")
    rmpg.add_argument("name")

    ws = sub.add_parser("add-workspace", help="Carga una carpeta de proyecto: escanea y cataloga BDs/vectores/rasters")
    ws.add_argument("name", help="Nombre del workspace (lo verá el LLM)")
    ws.add_argument("path", help="Ruta de la carpeta de trabajo (absoluta o relativa al repo)")

    sub.add_parser("list-workspaces", help="Lista los workspaces cargados con su catálogo resumido")

    rws = sub.add_parser("rescan-workspace", help="Re-escanea una carpeta de proyecto (actualiza el catálogo)")
    rws.add_argument("name")

    rmws = sub.add_parser("rm-workspace", help="Des-registra un workspace")
    rmws.add_argument("name")

    use = sub.add_parser("use", help="Activa MCPs en el gateway: use mcp <nombres...|all>")
    use.add_argument("resource", choices=["mcp"])
    use.add_argument("names", nargs="+")

    sk = sub.add_parser("add-skill", help="Registra/copia un skill")
    sk.add_argument("name_or_path", help="Nombre (de skills/) o ruta con SKILL.md")
    sk.add_argument("--yes", action="store_true")

    sa = sub.add_parser("add-agent", help="Registra un agente (opcional con modelo Ollama)")
    sa.add_argument("name")
    sa.add_argument("--ruta", default=None, help="Carpeta origen del agente")
    sa.add_argument("--model", default=None, help="Modelo (local Ollama o proveedor LLM)")
    sa.add_argument("--yes", action="store_true")

    sp = sub.add_parser("add-provider", help="Registra un proveedor y su API key (por consola segura)")
    sp.add_argument("name")
    sp.add_argument("--api-key", default=None, help="API key (si no, se pide en modo seguro)")
    sp.add_argument("--base-url", default=None)

    ls = sub.add_parser("list", help="Lista skills, agents, providers o mcps")
    ls.add_argument("what", choices=["skills", "agents", "providers", "mcps"])
    ls.add_argument("--reveal", action="store_true", help="Mostrar claves de proveedores (no recomendado)")

    rms = sub.add_parser("rm", help="Elimina skill, agent o provider")
    rms.add_argument("what", choices=["skill", "agent", "provider"])
    rms.add_argument("name")
    rms.add_argument("--yes", action="store_true")

    ui = sub.add_parser("ui", help="Abre la página local de administración")
    ui.add_argument("--port", type=int, default=8787)

    return p


def _run_command(name: str, args: argparse.Namespace) -> None:
    dispatch = {
        "detect": _cmd_detect,
        "install": _cmd_install,
        "setup": _cmd_setup,
        "add-mcp": _cmd_add_mcp,
        "rm-mcp": _cmd_rm_mcp,
        "update-mcp": _cmd_rm_mcp,
        "list-mcps": _cmd_list,
        "use": _cmd_use,
        "add-skill": _cmd_add_skill,
        "add-agent": _cmd_add_agent,
        "add-provider": _cmd_add_provider,
        "add-spatial-db": _cmd_add_spatial_db,
        "list-spatial-dbs": _cmd_list_spatial_dbs,
        "rm-spatial-db": _cmd_rm_spatial_db,
        "add-postgis": _cmd_add_postgis,
        "list-postgis": _cmd_list_postgis,
        "rm-postgis": _cmd_rm_postgis,
        "add-workspace": _cmd_add_workspace,
        "list-workspaces": _cmd_list_workspaces,
        "rescan-workspace": _cmd_rescan_workspace,
        "rm-workspace": _cmd_rm_workspace,
        "list": _cmd_list,
        "rm": _cmd_rm,
        "ui": _cmd_ui,
    }
    dispatch[name](args)


# ---------------------------------------------------------------------------
# Menú interactivo
# ---------------------------------------------------------------------------

MENU: list[tuple[str, str, str]] = [
    ("1", "Detectar clientes LLM instalados", "detect"),
    ("2", "Instalar uv, dependencias y configurar Obsidian", "install"),
    ("3", "Configurar cliente(s) LLM (setup)", "setup"),
    ("4", "Instalar un MCP nuevo (add-mcp)", "add-mcp"),
    ("5", "Activar MCPs en el gateway (use)", "use"),
    ("6", "Registrar proveedor + API key", "add-provider"),
    ("7", "Registrar skill / agente", "resource"),
    ("8", "Workspaces / BDs espaciales", "spatial"),
    ("9", "Listar skills / agentes / proveedores / MCPs", "list"),
    ("10", "Eliminar skill / agent / provider / MCP / BD", "rm"),
    ("0", "Abrir página de administración (ui)", "ui"),
]


def interactive_menu() -> None:
    ux.enable_ansi()
    print(ux.banner())
    print(ux.rule("Menú principal"))
    for key, title, _ in MENU:
        print(f"  {ux.c(ux.bold(key))}  {title}")
    print(ux.rule())

    while True:
        choice = input(ux.c("\nSelecciona una opción") + " (o 'q' para salir): ").strip().lower()
        if choice == "q":
            print(ux.dim("Hasta luego."))
            break
        entry = next((e for e in MENU if e[0] == choice), None)
        if entry is None:
            print(ux.err("Opción inválida."))
            continue
        _menu_run(entry[2])
        print(ux.dim("Pulsa Enter para continuar..."))
        input()


def _menu_run(kind: str) -> None:
    if kind == "detect":
        _cmd_detect(None)
    elif kind == "install":
        auto = input(ux.c("¿Auto-aceptar confirmaciones? [s/N] ")).strip().lower() in ("s", "si", "y")
        _cmd_install(_ns(yes=auto, no_obsidian=False))
    elif kind == "setup":
        client = input(ux.c("Cliente (claude|opencode|cursor|antigravity) o Enter para todos: ")).strip() or None
        if client not in ("claude", "opencode", "cursor", "antigravity", None):
            print(ux.err("Cliente inválido."))
            return
        _cmd_setup(_ns(client=client, runner="venv", target=None, auto=False, manual=False))
    elif kind == "add-mcp":
        source = input(ux.c("URL GitHub o ruta del MCP: ")).strip()
        auto = input(ux.c("¿Auto-confirmar (instalar deps, activar)? [s/N] ")).strip().lower() in ("s", "si", "y")
        _cmd_add_mcp(_ns(source=source, name=None, yes=auto))
    elif kind == "use":
        names = input(ux.c("MCPs a activar (all o qgis, obsidian): ")).strip() or "all"
        _cmd_use(_ns(names=[n.strip() for n in names.split(",") if n.strip()]))
    elif kind == "add-provider":
        name = input(ux.c("Nombre del proveedor (deepseek, claude, gemini, ...): ")).strip()
        _cmd_add_provider(_ns(name=name, api_key=None, base_url=None))
    elif kind == "resource":
        what = input(ux.c("¿skill o agent? ")).strip().lower()
        if what == "skill":
            src = input(ux.c("Ruta o nombre del skill: ")).strip()
            _cmd_add_skill(_ns(name_or_path=src, yes=True))
        elif what in ("agent", "agents", "agente"):
            name = input(ux.c("Nombre del agente: ")).strip()
            model = input(ux.c("Modelo (ej. llama3.2, gpt-4o): ")).strip()
            _cmd_add_agent(_ns(name=name, ruta=None, model=model, yes=True))
        else:
            print(ux.err("Debe ser skill o agent."))
    elif kind == "list":
        what = input(ux.c("¿skills, agents, providers o mcps? ")).strip().lower()
        if what in ("skills", "agents", "providers", "mcps"):
            _cmd_list(_ns(what=what, reveal=False))
        else:
            print(ux.err("Tipo inválido."))
    elif kind == "spatial":
        what = input(ux.c("¿add-workspace, list-workspaces, add-spatial-db o list-spatial-dbs? ")).strip().lower()
        if what in ("list", "list-workspaces"):
            _cmd_list_workspaces(_ns())
        elif what in ("add", "add-workspace"):
            name = input(ux.c("Nombre del workspace (ej. mi_proyecto): ")).strip()
            path = input(ux.c("Ruta de la carpeta de trabajo: ")).strip()
            _cmd_add_workspace(_ns(name=name, path=path))
        elif what in ("sdbs", "list-spatial-dbs"):
            _cmd_list_spatial_dbs(_ns())
        elif what in ("sdb", "add-spatial-db"):
            name = input(ux.c("Nombre corto de la BD (ej. catastro): ")).strip()
            path = input(ux.c("Ruta al archivo .sqlite/.db/.gpkg: ")).strip()
            _cmd_add_spatial_db(_ns(name=name, path=path))
        else:
            print(ux.err("Opción inválida."))
    elif kind == "rm":
        what = input(ux.c("¿skill, agent, provider, mcp, spatial-db o workspace? ")).strip().lower()
        name = input(ux.c("Nombre: ")).strip()
        if what == "mcp":
            _cmd_rm_mcp(_ns(name=name, yes=True, delete=True))
        elif what in ("spatial", "spatial-db"):
            _cmd_rm_spatial_db(_ns(name=name))
        elif what in ("workspace", "ws"):
            _cmd_rm_workspace(_ns(name=name))
        elif what in ("skill", "agent", "provider"):
            _cmd_rm(_ns(what=what, name=name, yes=True))
        else:
            print(ux.err("Tipo inválido."))
    elif kind == "ui":
        _cmd_ui(_ns(port=8787))


def _cmd_add_skill(args) -> None:
    rep = resources.add_skill(args.name_or_path, yes=args.yes)
    if "error" in rep:
        print(ux.err(rep["error"]))
        return
    print(ux.ok(f"Skill '{rep['skill']}' {rep['estado']} -> {rep['path']}"))
    print()


def _cmd_add_agent(args) -> None:
    rep = resources.add_agent(args.name, path=args.ruta, model=args.model, yes=args.yes)
    print(ux.ok(f"Agente '{rep['agent']}' registrado (modelo: {rep.get('model') or '-'})"))
    print()


def _ns(**kwargs) -> argparse.Namespace:
    return argparse.Namespace(**kwargs)


def _print_banner() -> None:
    if _interactive():
        print(ux.banner())


# ---------------------------------------------------------------------------
# Entry
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> None:
    ux.enable_ansi()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        if _interactive():
            interactive_menu()
        else:
            parser.print_help()
        return
    _print_banner()
    _run_command(args.command, args)


if __name__ == "__main__":
    main()