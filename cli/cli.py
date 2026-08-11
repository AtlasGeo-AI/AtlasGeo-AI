# ==============================================================================
# SCRIPT_ID: atlas_ai_cli
# DESCRIPTION: CLI de AtlasAI (Fases 4 y 5). Interfaz determinista por consola,
#   sin LLM (no consume tokens). Comandos:
#   detect | install | setup | add-mcp | rm-mcp | update-mcp | use | add/rm/list
#   (skill|agent|provider) | ui
# INPUTS: {"argv": "subcomandos y flags"}
# OUTPUTS: {"stdout": "reportes en JSON/ES"}
# DEPENDENCIES: [argparse, cli.*]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cli import mcp_mgr, resources
from cli.clients import autoconfigure, detect
from cli.config_store import AtlasConfig
from cli.installer import install_deps

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _print(obj) -> None:
    if isinstance(obj, dict) or isinstance(obj, list):
        print(json.dumps(obj, indent=2, ensure_ascii=False))
    else:
        print(obj)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="atlas-ai", description="AtlasAI determinsta (sin LLM)")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("detect", help="Detecta clientes LLM instalados y sus configs")

    inst = sub.add_parser("install", help="Instala uv, dependencias y verifica graphify")
    inst.add_argument("--yes", action="store_true", help="Aceptar todo sin preguntar")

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

    use = sub.add_parser("use", help="Activa MCPs en el gateway: use mcp <nombres...|all>")
    use.add_argument("resource", choices=["mcp"])
    use.add_argument("names", nargs="+")

    sk = sub.add_parser("add-skill", help="Registra/copia un skill")
    sk.add_argument("name_or_path", help="Nombre (de skills/) o ruta con SKILL.md")
    sk.add_argument("--yes", action="store_true")

    sa = sub.add_parser("add-agent", help="Registra un agente (opcional con modelo Ollama)")
    sa.add_argument("name")
    sa.add_argument("--ruta", default=None, help="Carpeta origen del agente")
    sa.add_argument("--ollama", dest="model", default=None, help="Modelo local Ollama, ej: llama3.2")
    sa.add_argument("--model", default=None, help="Modelo del proveedor LLM")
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


def _cmd_setup(args: argparse.Namespace) -> None:
    from cli.clients import build_gateway_mcp

    if args.manual:
        _print({"modo": "manual", "copia": build_gateway_mcp(args.runner)})
        return
    if not args.auto:
        ok = input("Escribir en el archivo de config del cliente detectado? [s/N] ").strip().lower() in ("s", "si", "y")
        if not ok and sys.stdin.isatty():
            _print({"modo": "manual", "copia": build_gateway_mcp(args.runner)})
            return
    _print(autoconfigure(args.client, args.runner, args.target))


def _cmd_use(args: argparse.Namespace) -> None:
    if args.resource == "mcp":
        names = ["*"] if "all" in args.names else list(dict.fromkeys(args.names))
        _print(mcp_mgr.use_mcps(names, AtlasConfig()))


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)

    if args.command == "detect":
        _print(detect())
    elif args.command == "install":
        _print(install_deps(ask=True, yes=args.yes))
    elif args.command == "setup":
        _cmd_setup(args)
    elif args.command == "add-mcp":
        _print(mcp_mgr.add_mcp(args.source, args.name, yes=args.yes))
    elif args.command == "rm-mcp":
        _print(mcp_mgr.remove_mcp(args.name, yes=args.yes, delete_folder=args.delete))
    elif args.command == "update-mcp":
        _print(mcp_mgr.update_mcp(args.name))
    elif args.command == "list-mcps":
        _print(mcp_mgr.list_mcps(AtlasConfig()))
    elif args.command == "use":
        _cmd_use(args)
    elif args.command == "add-skill":
        _print(resources.add_skill(args.name_or_path, yes=args.yes))
    elif args.command == "add-agent":
        _print(resources.add_agent(args.name, path=args.ruta, model=args.model, ollama=bool(args.model)))
    elif args.command == "add-provider":
        _print(resources.add_provider(args.name, api_key=args.api_key, base_url=args.base_url))
    elif args.command == "list":
        cfg = AtlasConfig()
        table = {
            "skills": resources.list_skills,
            "agents": resources.list_agents,
            "providers": lambda _c: resources.list_providers(cfg, reveal=args.reveal),
            "mcps": mcp_mgr.list_mcps,
        }[args.what]
        _print(table(cfg))
    elif args.command == "rm":
        cfg = AtlasConfig()
        handler = {
            "skill": resources.remove_skill,
            "agent": resources.remove_agent,
            "provider": resources.remove_provider,
        }[args.what]
        _print(handler(args.name))
    elif args.command == "ui":
        from cli.webui import run_server

        run_server(port=args.port)


if __name__ == "__main__":
    main()