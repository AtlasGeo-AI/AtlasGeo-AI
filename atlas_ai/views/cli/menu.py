# ==============================================================================
# SCRIPT_ID: views_cli_menu
# DESCRIPTION: Menu interactivo de la vista CLI de AtlasAI. Define las entradas
#   (MENU) y el bucle de seleccion (interactive_menu/_menu_run) que delega en
#   los handlers de views.cli.handlers. Sin LLM.
# INPUTS: {"stdin": "eleccion del usuario"}
# OUTPUTS: {"stdout": "menu y resultados de la accion elegida"}
# DEPENDENCIES: [views.cli.handlers, views.cli.common, views.cli.ux]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

from atlas_ai.views.cli import ux
from atlas_ai.views.cli.common import _ns
from atlas_ai.views.cli.handlers import (  # noqa: F401
    _cmd_add_mcp,
    _cmd_add_skill,
    _cmd_add_spatial_db,
    _cmd_add_workspace,
    _cmd_detect,
    _cmd_install,
    _cmd_list,
    _cmd_list_spatial_dbs,
    _cmd_list_workspaces,
    _cmd_project_list,
    _cmd_project_resume,
    _cmd_project_rm,
    _cmd_rm,
    _cmd_rm_mcp,
    _cmd_rm_spatial_db,
    _cmd_rm_workspace,
    _cmd_setup,
    _cmd_ui,
    _cmd_use,
)

MENU: list[tuple[str, str, str]] = [
    ("1", "Detectar clientes LLM instalados", "detect"),
    ("2", "Instalar uv, dependencias y configurar Obsidian", "install"),
    ("3", "Configurar cliente(s) LLM (setup)", "setup"),
    ("4", "Instalar un MCP nuevo (add-mcp)", "add-mcp"),
    ("5", "Activar MCPs en el gateway (use)", "use"),
    ("6", "Registrar un skill", "resource"),
    ("7", "Frontend de conocimiento graphify", "graphify"),
    ("8", "Workspaces / BDs espaciales", "spatial"),
    ("9", "Listar skills / MCPs", "list"),
    ("b", "Proyectos registrados (project)", "project"),
    ("a", "Eliminar skill / MCP / BD", "rm"),
    ("0", "Abrir panel de administración (ui)", "ui"),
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
    elif kind == "resource":
        what = input(ux.c("¿skill? ")).strip().lower()
        if what in ("skill", "skills"):
            src = input(ux.c("Ruta o nombre del skill: ")).strip()
            _cmd_add_skill(_ns(name_or_path=src, yes=True))
        else:
            print(ux.err("Debe ser skill."))
    elif kind == "list":
        what = input(ux.c("¿skills o mcps? ")).strip().lower()
        if what in ("skills", "mcps"):
            _cmd_list(_ns(what=what))
        else:
            print(ux.err("Tipo inválido."))
    elif kind == "project":
        what = input(ux.c("¿list, resume o rm? ")).strip().lower()
        if what in ("list", "l"):
            _cmd_project_list(_ns())
        elif what in ("resume", "r"):
            name = input(ux.c("Nombre del proyecto: ")).strip()
            _cmd_project_resume(_ns(name=name))
        elif what in ("rm",):
            name = input(ux.c("Nombre del proyecto: ")).strip()
            _cmd_project_rm(_ns(name=name))
        else:
            print(ux.err("Opción inválida."))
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
        what = input(ux.c("¿skill, mcp, spatial-db o workspace? ")).strip().lower()
        name = input(ux.c("Nombre: ")).strip()
        if what == "mcp":
            _cmd_rm_mcp(_ns(name=name, yes=True, delete=True))
        elif what in ("spatial", "spatial-db"):
            _cmd_rm_spatial_db(_ns(name=name))
        elif what in ("workspace", "ws"):
            _cmd_rm_workspace(_ns(name=name))
        elif what in ("skill",):
            _cmd_rm(_ns(what=what, name=name, yes=True))
        else:
            print(ux.err("Tipo inválido."))
    elif kind == "ui":
        _cmd_ui(_ns(port=8787))


__all__ = ["MENU", "interactive_menu"]