# ==============================================================================
# SCRIPT_ID: setup
# DESCRIPTION: Muestra la configuracion JSON MCP para cada cliente LLM (no crea archivos)
# INPUTS: {"cli_args": "--client (claude|opencode|cursor|antigravity|all) [--mode (gateway|direct)] [--runner (venv|uv)]"}
# OUTPUTS: {"stdout": "JSON configurable listo para pegar en el cliente"}
# DEPENDENCIES: [python-dotenv]
# NOTA: Este script NO crea archivos ni carpetas. Solo imprime el JSON.
#       Las carpetas runtime (generated_scripts/, logs/, vault_obsidian/)
#       ya existen versionadas en el repositorio.
# MODO gateway (default): UN solo MCP -> main.py (orquestador que lanza los backends).
# MODO direct: los servidores individuales (qgis, spatialite, ...) por separado.
# RUNNER venv (default): command = python del venv actual.
# RUNNER uv: command = uv (run main.py), resuelve el entorno del proyecto.
# ==============================================================================

import os
import sys
import json
import shutil
import argparse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent

# ---- Rutas base (desde .env o fallback relativo) ----
try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

SKILLS_PATH = str(Path(os.getenv("SKILLS_PATH", str(REPO_ROOT / "skills"))).resolve())
SCRIPTS_PATH = str(Path(os.getenv("SCRIPTS_PATH", str(REPO_ROOT / "generated_scripts"))).resolve())
OBSIDIAN_VAULT_PATH = str(Path(os.getenv("OBSIDIAN_VAULT_PATH", str(REPO_ROOT / "vault_obsidian"))).resolve())
GRAPHIFY_OUT_PATH = str(Path(os.getenv("GRAPHIFY_OUT_PATH", str(REPO_ROOT / "graphify_out"))).resolve())
LOGS_PATH = str(Path(os.getenv("LOGS_PATH", str(REPO_ROOT / "logs"))).resolve())

# ---- Servidores directos (modo direct, para depuracion) ----
MCP_SERVERS = {
    "qgis": {"path": REPO_ROOT / "mcp_servers" / "qgis" / "main.py", "desc": "QGIS Desktop integration"},
    "spatialite": {"path": REPO_ROOT / "mcp_servers" / "spatialite" / "main.py", "desc": "SpatiaLite / GeoPackage"},
    "obsidian": {"path": REPO_ROOT / "mcp_servers" / "obsidian" / "main.py", "desc": "Obsidian vault read/write"},
    "graphify": {"path": REPO_ROOT / "mcp_servers" / "graphify" / "main.py", "desc": "Knowledge graph queries"},
    "executor": {"path": REPO_ROOT / "mcp_servers" / "executor" / "main.py", "desc": "Sandbox script executor"},
}

GATEWAY_PATH = REPO_ROOT / "main.py"


# ==============================================================================
# 1. CONSTRUCCIÓN DEL JSON MCP
# ==============================================================================

def _mcp_server_entry(server_name, server_info):
    python_cmd = sys.executable or "python"
    return {
        "command": python_cmd,
        "args": [str(server_info["path"])],
        "cwd": str(REPO_ROOT),
        "env": {
            "SKILLS_PATH": SKILLS_PATH,
            "SCRIPTS_PATH": SCRIPTS_PATH,
            "OBSIDIAN_VAULT_PATH": OBSIDIAN_VAULT_PATH,
            "GRAPHIFY_OUT_PATH": GRAPHIFY_OUT_PATH,
            "LOGS_PATH": LOGS_PATH,
            "PYTHONPATH": str(REPO_ROOT),
        },
        "description": server_info["desc"],
    }


def _available_servers():
    return {name: info for name, info in MCP_SERVERS.items() if info["path"].exists()}


def _gateway_launch(runner):
    """Devuelve (command, args) para lanzar main.py según el runner elegido."""
    if runner == "uv":
        uv_path = shutil.which("uv")
        if uv_path is None:
            raise SystemExit("uv no está en el PATH. Instálalo con: powershell -c 'irm https://astral.sh/uv/install.ps1 | iex'")
        return uv_path, ["run", "--quiet", str(GATEWAY_PATH)]
    return sys.executable or "python", [str(GATEWAY_PATH)]


def _gateway_config(runner="venv"):
    """Un solo MCP: el gateway (main.py) que orquesta los backends internamente."""
    command, args = _gateway_launch(runner)
    return {
        "mcpServers": {
            "atlas-gateway": {
                "command": command,
                "args": args,
                "cwd": str(REPO_ROOT),
                "env": {
                    "SKILLS_PATH": SKILLS_PATH,
                    "SCRIPTS_PATH": SCRIPTS_PATH,
                    "OBSIDIAN_VAULT_PATH": OBSIDIAN_VAULT_PATH,
                    "GRAPHIFY_OUT_PATH": GRAPHIFY_OUT_PATH,
                    "LOGS_PATH": LOGS_PATH,
                    "PYTHONPATH": str(REPO_ROOT),
                },
                "description": "AtlasAI Gateway: orquesta qgis/spatialite/obsidian en un solo MCP",
            }
        }
    }


def _server_config():
    servers = _available_servers()
    return {"mcpServers": {name: _mcp_server_entry(name, info) for name, info in servers.items()}}


# ==============================================================================
# 2. PLANTILLAS POR CLIENTE
# ==============================================================================

def _claude(mode, runner):
    """Claude Desktop: claude_desktop_config.json"""
    return _gateway_config(runner) if mode == "gateway" else _server_config()


def _opencode(mode, runner):
    """OpenCode: .opencode/opencode.json (key mcpServers)"""
    return _gateway_config(runner) if mode == "gateway" else _server_config()


def _cursor(mode, runner):
    """Cursor: settings.json (key mcpServers)"""
    return _gateway_config(runner) if mode == "gateway" else _server_config()


def _antigravity(mode, runner):
    """Antigravity CLI: flat JSON MCP"""
    return _gateway_config(runner) if mode == "gateway" else _server_config()


CLIENTS = {
    "claude": (_claude, ".claude/settings.json o claude_desktop_config.json (AppData\\Claude\\claude_desktop_config.json)"),
    "opencode": (_opencode, ".opencode/opencode.json -> clave \"mcpServers\""),
    "cursor": (_cursor, ".cursor/mcp.json -> clave \"mcpServers\""),
    "antigravity": (_antigravity, "antigravity.config.json -> clave \"mcpServers\""),
}


# ==============================================================================
# 3. MAIN — SOLO IMPRIME, NO CREA
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="AtlasAI - Muestra la configuracion JSON MCP para cada cliente LLM (no crea archivos)"
    )
    parser.add_argument(
        "--client",
        choices=["claude", "opencode", "cursor", "antigravity", "all"],
        default="all",
        help="Cliente LLM a mostrar (default: all)",
    )
    parser.add_argument(
        "--mode",
        choices=["gateway", "direct"],
        default="gateway",
        help="gateway = un solo MCP (main.py, default) | direct = servidores individuales",
    )
    parser.add_argument(
        "--runner",
        choices=["venv", "uv"],
        default="venv",
        help="venv = python del venv actual (default) | uv = uv run main.py",
    )
    args = parser.parse_args()

    clients = ["claude", "opencode", "cursor", "antigravity"] if args.client == "all" else [args.client]

    print("=" * 70)
    print("  ATLAS AI - Configuracion MCP por cliente LLM (solo vista, no crea .json)")
    print(f"  MODO: {args.mode} | RUNNER: {args.runner}")
    print("=" * 70)

    for name in clients:
        fn, destino = CLIENTS[name]
        print(f"\n{'#' * 70}")
        print(f"#  {name.upper()}  ->  {destino}")
        print(f"{'#' * 70}")
        print(json.dumps(fn(args.mode, args.runner), indent=2, ensure_ascii=False))
        print()

    print("=" * 70)
    print("  Copia el JSON del cliente que necesites y pegalo en la ruta indicada.")
    print("  Rutas absolutas resueltas desde .env (o fallback a la raiz del repo):")
    print(f"    PYTHON   : {sys.executable or 'python'}")
    print(f"    ROOT     : {REPO_ROOT}")
    print(f"    SKILLS   : {SKILLS_PATH}")
    print(f"    SCRIPTS  : {SCRIPTS_PATH}")
    print(f"    OBSIDIAN : {OBSIDIAN_VAULT_PATH}")
    print(f"    GRAPHIFY : {GRAPHIFY_OUT_PATH}")
    print(f"    LOGS     : {LOGS_PATH}")
    print("=" * 70)


if __name__ == "__main__":
    main()