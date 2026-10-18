# ==============================================================================
# SCRIPT_ID: setup
# DESCRIPTION: Muestra la configuracion JSON MCP para cada cliente LLM (no crea archivos)
# INPUTS: {"cli_args": "--client (claude|opencode|cursor|antigravity|all) [--mode (gateway|direct)] [--runner (venv|uv)]"}
# OUTPUTS: {"stdout": "JSON configurable listo para pegar en el cliente"}
# DEPENDENCIES: [python-dotenv]
# NOTA: Este script NO crea archivos ni carpetas. Solo imprime el JSON.
#       MODO gateway (default): UN solo MCP -> atlasgeo_ai/main.py (orquesta backends).
#       MODO direct: los servidores individuales (qgis, obsidian, ...) por separado.
# RUNNER venv (default): command = python del venv actual.
# RUNNER uv: command = uv (run atlasgeo_ai/main.py), resuelve el entorno del proyecto.
# ==============================================================================

import os
import sys
import json
import shutil
import argparse
from pathlib import Path

from atlasgeo_ai.paths import (
    generated_scripts_dir,
    graphify_out_dir,
    logs_dir,
    repo_root,
)

REPO_ROOT = repo_root()

# ---- Rutas base (datos dinamicos en ~/.atlasgeo, fuente en el paquete) ----
try:
    from dotenv import load_dotenv

    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

SKILLS_PATH = str(REPO_ROOT / "atlasgeo_ai" / "builtin_skills")
SCRIPTS_PATH = str(generated_scripts_dir())
OBSIDIAN_VAULT_PATH = str(REPO_ROOT / "obsidian")
GRAPHIFY_OUT_PATH = str(graphify_out_dir())
LOGS_PATH = str(logs_dir())

BUILTIN = REPO_ROOT / "atlasgeo_ai" / "builtin_mcps"

# ---- Servidores directos (modo direct, para depuracion) ----
MCP_SERVERS = {
    "qgis": {"path": BUILTIN / "qgis" / "src" / "mcp_qgis" / "server.py", "desc": "QGIS Desktop integration"},
    "obsidian": {"path": BUILTIN / "mcp-obsidian" / "obsidian_mcp_bridge.py", "desc": "Obsidian vault solo lectura"},
}

GATEWAY_PATH = REPO_ROOT / "atlasgeo_ai" / "main.py"


# ==============================================================================
# 1. CONSTRUCCIÃ“N DEL JSON MCP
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
    """Devuelve (command, args) para lanzar main.py segÃºn el runner elegido."""
    if runner == "uv":
        uv_path = shutil.which("uv")
        if uv_path is None:
            raise SystemExit("uv no estÃ¡ en el PATH. InstÃ¡lalo con: powershell -c 'irm https://astral.sh/uv/install.ps1 | iex'")
        return uv_path, ["run", "--quiet", str(GATEWAY_PATH)]
    return sys.executable or "python", [str(GATEWAY_PATH)]


def _gateway_config(runner="venv"):
    """Un solo MCP: el gateway (main.py) que orquesta los backends internamente."""
    command, args = _gateway_launch(runner)
    return {
        "mcpServers": {
            "atlasgeo-gateway": {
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
                "description": "AtlasGeo AI Gateway: orquesta qgis/obsidian/spatial_db_* en un solo MCP",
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
    """OpenCode: .opencode/opencode.json (clave mcp). Esquema PROPIO de opencode:
    type local + command (array) + environment + enabled (no mcpServers)."""
    if mode == "direct":
        servers = _server_config()["mcpServers"]
    else:
        servers = _gateway_config(runner)["mcpServers"]
    mcp = {}
    for name, info in servers.items():
        entry = {
            "type": "local",
            "command": [info["command"]] + list(info.get("args") or []),
            "enabled": True,
        }
        if info.get("env"):
            entry["environment"] = {k: str(v) for k, v in info["env"].items()}
        mcp[name] = entry
    return {"mcp": mcp}


def _cursor(mode, runner):
    """Cursor: settings.json (key mcpServers)"""
    return _gateway_config(runner) if mode == "gateway" else _server_config()


def _antigravity(mode, runner):
    """Antigravity / Gemini (Google unificó el ecosistema): ~/.gemini/config/mcp_config.json
    con clave mcpServers (mismo formato que Claude Desktop)."""
    return _gateway_config(runner) if mode == "gateway" else _server_config()


CLIENTS = {
    "claude": (_claude, ".claude/settings.json o claude_desktop_config.json (AppData\\Claude\\claude_desktop_config.json)"),
    "opencode": (_opencode, ".opencode/opencode.json o ~/.config/opencode/opencode.json -> clave \"mcp\" (type local)" ),
    "cursor": (_cursor, ".cursor/mcp.json -> clave \"mcpServers\""),
    "antigravity": (_antigravity, "~/.gemini/config/mcp_config.json (antigravity-cli/-ide + gemini comparten archivo) -> clave \"mcpServers\""),
    "gemini": (_antigravity, "~/.gemini/config/mcp_config.json -> clave \"mcpServers\""),
}


# ==============================================================================
# 3. MAIN â€” SOLO IMPRIME, NO CREA
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(
        description="AtlasGeo AI - Muestra la configuracion JSON MCP para cada cliente LLM (no crea archivos)"
    )
    parser.add_argument(
        "--client",
        choices=["claude", "opencode", "cursor", "antigravity", "gemini", "all"],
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

    # Rutas con tildes/unicode (p. ej. C:\\Users\\José) no deben tumbar el print
    # en consolas cp1252 / tuberias.
    for _stream in (sys.stdout, sys.stderr):
        _reconf = getattr(_stream, "reconfigure", None)
        if _reconf is not None:
            try:
                _reconf(errors="replace")
            except Exception:
                pass

    clients = ["claude", "opencode", "cursor", "antigravity", "gemini"] if args.client == "all" else [args.client]

    print("=" * 70)
    print("  ATLASGEO AI - Configuracion MCP por cliente LLM (solo vista, no crea .json)")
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