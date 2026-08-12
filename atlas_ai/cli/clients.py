# ==============================================================================
# SCRIPT_ID: cli_clients
# DESCRIPTION: Motor de autodeteccion e instalacion de config (Fase 4).
#   Detecta los clientes LLM instalados (claude, opencode, cursor, antigravity),
#   construye el JSON MCP del gateway y lo escribe en el archivo de config de
#   cada cliente detectado (modo automatico) o deja el JSON listo para pegar
#   (modo manual). Todo determinista, sin LLM.
# INPUTS: {"runner": "venv|uv"}
# OUTPUTS: {"dict": "clientes detectados + rutas escritas"}
# DEPENDENCIES: [pathlib, shutil, json]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from atlas_ai.paths import repo_root

REPO_ROOT = repo_root()
GATEWAY_PATH = REPO_ROOT / "atlas_ai" / "main.py"


def _home() -> Path:
    return Path.home()


def _base_env() -> dict[str, str]:
    return {
        "PYTHONPATH": str(REPO_ROOT),
    }


def _launch(runner: str) -> tuple[str, list[str]]:
    if runner == "uv":
        entry = _installed_console_script("atlas-gateway")
        if entry is not None:
            return str(entry), []
        uv = shutil.which("uv")
        if uv is None:
            raise SystemExit(
                "uv no está en el PATH. Instálalo con: powershell -c 'irm https://astral.sh/uv/install.ps1 | iex'"
            )
        return uv, ["run", "--quiet", str(GATEWAY_PATH)]
    return sys.executable or "python", [str(GATEWAY_PATH)]


def _installed_console_script(name: str) -> Path | None:
    """Devuelve el .exe instalado del entry point en el entorno actual (o None)."""
    scripts = Path(sys.executable).parent
    for suffix in (".exe", ""):
        cand = scripts / f"{name}{suffix}"
        if cand.is_file():
            return cand
    return None


def build_gateway_mcp(runner: str = "venv") -> dict[str, Any]:
    """JSON MCP del gateway (un solo MCP que orquesta los backends)."""
    command, args = _launch(runner)
    return {
        "mcpServers": {
            "atlas-gateway": {
                "command": command,
                "args": args,
                "cwd": str(REPO_ROOT),
                "env": _base_env(),
                "description": "AtlasAI Gateway: orquesta qgis/spatialite/obsidian en un solo MCP",
            }
        }
    }


# ---- Candidatos de ubicación del archivo de config por cliente ---------------

def _claude_targets() -> list[Path]:
    cands = []
    local = os.getenv("LOCALAPPDATA")
    apdata = os.getenv("APPDATA")
    if apdata:
        cands.append(Path(apdata) / "Claude" / "claude_desktop_config.json")
    if local:
        cands.append(Path(local) / "Claude" / "claude_desktop_config.json")
    cands.append(_home() / ".claude" / "claude_desktop_config.json")
    return cands


def _opencode_targets() -> list[Path]:
    return [
        _home() / ".config" / "opencode" / "opencode.json",
        _home() / ".opencode" / "opencode.json",
        REPO_ROOT / ".opencode" / "opencode.json",
    ]


def _cursor_targets() -> list[Path]:
    cands = [
        _home() / ".cursor" / "mcp.json",
        REPO_ROOT / ".cursor" / "mcp.json",
    ]
    apdata = os.getenv("APPDATA")
    if apdata:
        cands.append(Path(apdata) / "Cursor" / "User" / "mcp.json")
    return cands


def _antigravity_targets() -> list[Path]:
    return [
        _home() / ".antigravity" / "config.json",
        REPO_ROOT / ".antigravity" / "config.json",
    ]


CLIENTS: dict[str, dict[str, Any]] = {
    "claude": {
        "label": "Claude Desktop",
        "targets": _claude_targets,
        "bin_hint": ["claude", "Claude.exe"],
    },
    "opencode": {
        "label": "OpenCode CLI",
        "targets": _opencode_targets,
        "bin_hint": ["opencode"],
    },
    "cursor": {
        "label": "Cursor",
        "targets": _cursor_targets,
        "bin_hint": ["cursor", "Cursor.exe"],
    },
    "antigravity": {
        "label": "Antigravity",
        "targets": _antigravity_targets,
        "bin_hint": ["antigravity"],
    },
}


def detect() -> dict[str, dict[str, Any]]:
    """Devuelve por cliente: detección de binario y ruta de config existente."""
    result: dict[str, dict[str, Any]] = {}
    for name, spec in CLIENTS.items():
        bin_found = any(shutil.which(b) is not None for b in spec["bin_hint"])
        targets = [p for p in spec["targets"]() if _has_any_profile(p.parent)]
        config_path = next((p for p in spec["targets"]() if p.exists()), None)
        result[name] = {
            "label": spec["label"],
            "bin_detected": bin_found,
            "config_existing": str(config_path) if config_path else None,
            "candidates": [str(p) for p in targets],
        }
    return result


def _has_any_profile(parent: Path) -> bool:
    """Considera detectado si el directorio de la app existe (perfil instalado)."""
    for level in (parent, parent.parent):
        if level.exists() and any(level.iterdir()):
            return True
    return False


_EARLIEST = None


def backup(path: Path) -> str | None:
    """Copia de seguridad antes de sobrescribir. Devuelve la ruta del backup."""
    if not path.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = path.with_name(f"{path.stem}.backup-{stamp}{path.suffix}")
    shutil.copy2(path, dest)
    return str(dest)


def write_client_config(client: str, payload: dict[str, Any], path: Path) -> dict[str, Any]:
    """Inserta/crea la clave 'mcpServers' en el JSON de destino con backup."""
    backup_path = backup(path)
    data: dict[str, Any] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            data = {}
    mcp_servers = data.get("mcpServers", {})
    mcp_servers.update(payload.get("mcpServers", {}))
    data["mcpServers"] = mcp_servers
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return {"path": str(path), "backup": backup_path, "merged_servers": sorted(mcp_servers)}


def autoconfigure(
    client: str | None,
    runner: str = "venv",
    target: str | None = None,
) -> dict[str, Any]:
    """Modo automatico: escribe el JSON MCP del gateway en el archivo detectado."""
    payload = build_gateway_mcp(runner)
    report: dict[str, Any] = {"payload": payload, "written": [], "skipped": []}

    names = [client] if client else list(CLIENTS)
    for name in names:
        spec = CLIENTS[name]
        candidates = spec["targets"]()
        path = Path(target) if target and name == client else next(
            (p for p in candidates if p.exists()), candidates[0]
        )
        try:
            res = write_client_config(name, payload, path)
            report["written"].append({name: res})
        except Exception as exc:  # noqa: BLE001
            report["skipped"].append({name: str(exc)})
    return report