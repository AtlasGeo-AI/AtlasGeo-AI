import os
import sys
import json
import shutil
import subprocess
import argparse
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent

# ---- Rutas base (desde .env o fallback relativo) ----
try:
    from dotenv import load_dotenv
    load_dotenv(REPO_ROOT / ".env")
except ImportError:
    pass

BASE_DIR = Path(__file__).resolve().parent
SKILLS_PATH = os.getenv("SKILLS_PATH", str(BASE_DIR / "skills"))
SCRIPTS_PATH = os.getenv("SCRIPTS_PATH", str(BASE_DIR / "generated_scripts"))
OBSIDIAN_VAULT_PATH = os.getenv("OBSIDIAN_VAULT_PATH", str(BASE_DIR / "vault_obsidian"))
GRAPHIFY_OUT_PATH = os.getenv("GRAPHIFY_OUT_PATH", str(BASE_DIR / "graphify_out"))
LOGS_PATH = os.getenv("LOGS_PATH", str(BASE_DIR / "logs"))

MCP_SERVERS = {
    "qgis": {"path": BASE_DIR / "mcp_servers" / "qgis" / "main.py", "desc": "QGIS Desktop integration"},
    "spatialite": {"path": BASE_DIR / "mcp_servers" / "spatialite" / "main.py", "desc": "SpatiaLite / GeoPackage"},
    "obsidian": {"path": BASE_DIR / "mcp_servers" / "obsidian" / "main.py", "desc": "Obsidian vault read/write"},
    "graphify": {"path": BASE_DIR / "mcp_servers" / "graphify" / "main.py", "desc": "Knowledge graph queries"},
    "executor": {"path": BASE_DIR / "mcp_servers" / "executor" / "main.py", "desc": "Sandbox script executor"},
}

# ---- Adaptadores de reglas ----
ADAPTERS = ["CLAUDE.md", ".cursorrules", ".clinerules", ".windsurfrules"]
REDIRECT_CONTENT = """# ARCHIVO DE REGLAS AUTO-GENERADO
# Las reglas maestras de este agente se administran en AGENTS.md

Lee y aplica las instrucciones del archivo principal:
@AGENTS.md
"""


# ==============================================================================
# 1. VALIDACIÓN DE ENTORNO
# ==============================================================================

def validate_environment():
    issues = []

    # Verificar que estamos en un venv
    if not sys.prefix != sys.base_prefix:
        issues.append("No venv activado — ejecuta: python -m venv .venv && .venv\\Scripts\\activate")

    # Verificar python-dotenv
    try:
        import dotenv
    except ImportError:
        issues.append("python-dotenv no instalado — ejecuta: pip install python-dotenv")

    # Verificar rutas base
    for name, path_str in [("SKILLS_PATH", SKILLS_PATH), ("SCRIPTS_PATH", SCRIPTS_PATH),
                            ("OBSIDIAN_VAULT_PATH", OBSIDIAN_VAULT_PATH), ("LOGS_PATH", LOGS_PATH)]:
        p = Path(path_str)
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)
            print(f"[+] Directorio creado: {p}")

    # Verificar servidores MCP existentes
    servers_found = 0
    for name, info in MCP_SERVERS.items():
        if info["path"].exists():
            servers_found += 1

    if issues:
        print("\n[!] Problemas de entorno:")
        for issue in issues:
            print(f"    • {issue}")
        return False

    print(f"[✓] Entorno válido — {servers_found}/{len(MCP_SERVERS)} servidores MCP encontrados")
    return True


# ==============================================================================
# 2. GENERACIÓN DE CONFIGURACIONES MCP POR CLIENTE
# ==============================================================================

def _mcp_server_entry(server_name, server_info):
    """Build an MCP server entry for a given client schema."""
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


def generate_claude_config():
    servers = _available_servers()
    config = {"mcpServers": {}}
    for name, info in servers.items():
        config["mcpServers"][name] = _mcp_server_entry(name, info)
    return config


def generate_opencode_config():
    servers = _available_servers()
    config = {"mcpServers": {}}
    for name, info in servers.items():
        config["mcpServers"][name] = _mcp_server_entry(name, info)
    return config


def generate_cursor_config():
    servers = _available_servers()
    config = {"mcpServers": {}}
    for name, info in servers.items():
        config["mcpServers"][name] = _mcp_server_entry(name, info)
    return config


def generate_antigravity_config():
    """Antigravity uses a flat JSON with same MCP schema."""
    return generate_claude_config()


# ==============================================================================
# 3. ESCRITURA DE CONFIGURACIONES
# ==============================================================================

CONFIG_PATHS = {
    "claude": {
        "win32": Path(os.environ.get("APPDATA", "")) / "Claude" / "claude_desktop_config.json",
        "darwin": Path.home() / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json",
        "linux": Path.home() / ".config" / "Claude" / "claude_desktop_config.json",
    },
    "cursor": {
        "win32": Path(os.environ.get("APPDATA", "")) / "Cursor" / "User" / "globalStorage" / "rooveterinaryinc.roo-cline" / "settings.json",
        "darwin": Path.home() / "Library" / "Application Support" / "Cursor" / "User" / "globalStorage" / "rooveterinaryinc.roo-cline" / "settings.json",
        "linux": Path.home() / ".config" / "Cursor" / "User" / "globalStorage" / "rooveterinaryinc.roo-cline" / "settings.json",
    },
}


def write_config(client_name, data, output_path=None):
    if output_path is None:
        output_path = REPO_ROOT / f"{client_name}_config.json"

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[+] {client_name} config → {output_path.resolve()}")
    return output_path


def write_claude_config():
    data = generate_claude_config()
    output = REPO_ROOT / "claude_desktop_config.json"
    write_config("claude", data, output)
    # Show the target install path
    platform_key = sys.platform
    if platform_key in CONFIG_PATHS.get("claude", {}):
        target = CONFIG_PATHS["claude"][platform_key]
        print(f"    Installar en: {target}")
        print(f"    Comando: copy /Y \"{output}\" \"{target}\"")
    return output


def write_opencode_config():
    data = generate_opencode_config()
    output = REPO_ROOT / ".opencode" / "opencode.json"

    # Merge with existing opencode.json (preserve plugins key)
    if output.exists():
        existing = json.loads(output.read_text(encoding="utf-8"))
        existing["mcpServers"] = data.get("mcpServers", {})
        data = existing

    write_config("opencode", data, output)
    return output


def write_cursor_config():
    data = generate_cursor_config()
    output = REPO_ROOT / "cursor_config.json"
    write_config("cursor", data, output)
    platform_key = sys.platform
    if platform_key in CONFIG_PATHS.get("cursor", {}):
        target = CONFIG_PATHS["cursor"][platform_key]
        print(f"    Installar en: {target}")
    return output


def write_antigravity_config():
    data = generate_antigravity_config()
    output = REPO_ROOT / "antigravity_config.json"
    write_config("antigravity", data, output)
    return output


# ==============================================================================
# 4. ADAPTADORES DE REGLAS
# ==============================================================================

def write_adapters():
    agents = REPO_ROOT / "AGENTS.md"
    if not agents.exists():
        print("[!] AGENTS.md no encontrado — omitiendo adaptadores")
        return

    count = 0
    for adapter_name in ADAPTERS:
        adapter_path = REPO_ROOT / adapter_name
        if not adapter_path.exists():
            adapter_path.write_text(REDIRECT_CONTENT, encoding="utf-8")
            print(f"[+] Adaptador creado: {adapter_name}")
            count += 1

    if count == 0:
        print("[~] Todos los adaptadores ya existen")
    return count


# ==============================================================================
# 5. MAIN
# ==============================================================================

def main():
    parser = argparse.ArgumentParser(description="AtlasAI — Generador de configuración MCP")
    parser.add_argument("--client", choices=["claude", "opencode", "cursor", "antigravity", "all"],
                        default="all", help="Cliente MCP a configurar")
    parser.add_argument("--output", type=str, help="Ruta de salida personalizada")
    parser.add_argument("--skip-validate", action="store_true", help="Saltar validación de entorno")
    args = parser.parse_args()

    print("=" * 60)
    print("  ATLAS AI — Protocolo de Soporte para Clientes MCP")
    print("=" * 60)

    # Paso 1: Validar entorno
    if not args.skip_validate:
        print("\n[1/4] Validando entorno...")
        valid = validate_environment()
        if not valid:
            print("\n[!] Corrige los problemas antes de continuar.")
    else:
        print("\n[1/4] Validación omitida (--skip-validate)")

    # Paso 2: Adaptadores
    print("\n[2/4] Generando adaptadores de reglas...")
    write_adapters()

    # Paso 3: Generar configuración MCP
    print("\n[3/4] Generando configuración MCP...")

    clients_to_run = ["claude", "opencode", "cursor", "antigravity"] if args.client == "all" else [args.client]

    for client in clients_to_run:
        if client == "claude":
            write_claude_config()
        elif client == "opencode":
            write_opencode_config()
        elif client == "cursor":
            write_cursor_config()
        elif client == "antigravity":
            write_antigravity_config()

    # Paso 4: Resumen
    print("\n[4/4] Resumen de rutas absolutas:")
    print(f"     PYTHON   : {sys.executable or 'python'}")
    print(f"     ROOT     : {REPO_ROOT}")
    print(f"     SKILLS   : {SKILLS_PATH}")
    print(f"     SCRIPTS  : {SCRIPTS_PATH}")
    print(f"     OBSIDIAN : {OBSIDIAN_VAULT_PATH}")
    print(f"     GRAPHIFY : {GRAPHIFY_OUT_PATH}")
    print(f"     LOGS     : {LOGS_PATH}")

    print("\n" + "=" * 60)
    print("  Configuración completada.")
    print(f"  Ejecuta: python setup.py --client <cliente> para regenerar")
    print("=" * 60)


if __name__ == "__main__":
    main()