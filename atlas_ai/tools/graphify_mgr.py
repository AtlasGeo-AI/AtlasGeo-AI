# ==============================================================================
# SCRIPT_ID: cli_graphify_mgr
# DESCRIPTION: Gestion del frontend de conocimiento graphify (Fase 5). Expone
#   comandos CLI asequibles (atlas-ai graphify ...) que envuelven el binario
#   graphify: install/uninstall del skill en clientes LLM (claude, antigravity,
#   opencode, kimi, cursor, ...), list de plataformas instaladas y update del
#   grafo. Determinista, sin LLM (update usa AST).
# INPUTS: {"platforms": "list[str]", "command": "install|uninstall|update|list"}
# OUTPUTS: {"dict": "reporte por plataforma o estado del grafo"}
# DEPENDENCIES: [subprocess, shutil, pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any

from atlas_ai.tools.config_store import REPO_ROOT
from atlas_ai.paths import graphify_out_dir, user_home

# Plataformas soportadas por `graphify install` (--platform).
VALID_PLATFORMS = [
    "claude", "codex", "opencode", "kilo", "aider", "copilot", "claw", "droid",
    "trae", "trae-cn", "hermes", "kiro", "pi", "codebuddy", "antigravity",
    "antigravity-windows", "windows", "kimi", "amp", "agents", "devin",
    "gemini", "cursor",
]

# Plataformas que atlas-ai instala por defecto al instalar el proyecto.
DEFAULT_PLATFORMS = ["claude", "antigravity", "opencode"]

# Marcadores de instalacion por plataforma (detecta si el skill esta presente).
PLATFORM_MARKERS: dict[str, list[Path]] = {
    "claude": [
        REPO_ROOT / "CLAUDE.md",
        REPO_ROOT / ".claude" / "settings.json",
        REPO_ROOT / ".claude" / "hooks" / "PreToolUse.ts",
    ],
    "antigravity": [
        REPO_ROOT / ".agents" / "rules" / "graphify.md",
        REPO_ROOT / ".agents" / "workflows",
    ],
    "opencode": [
        REPO_ROOT / "AGENTS.md",
        REPO_ROOT / ".opencode" / "plugins" / "graphify.js",
    ],
    "cursor": [REPO_ROOT / ".cursor" / "rules" / "graphify.mdc"],
    "kimi": [REPO_ROOT / ".kimi" / "graphify.md"],
    "codex": [REPO_ROOT / "AGENTS.md"],
    "gemini": [Path.home() / ".gemini" / "config" / "skills" / "graphify"],
    "aider": [REPO_ROOT / "AGENTS.md"],
    "kiro": [REPO_ROOT / ".kiro" / "skills" / "graphify"],
    "pi": [Path.home() / ".pi" / "agent" / "skills" / "graphify"],
    "devin": [Path.home() / ".config" / "devin" / "skills" / "graphify"],
    "hermes": [Path.home() / ".hermes" / "skills" / "graphify"],
    "copilot": [Path.home() / ".copilot" / "skills" / "graphify"],
}


def _graphify_bin() -> str | None:
    return shutil.which("graphify")


def _run(args: list[str], cwd: Path | None = None, env: dict[str, str] | None = None) -> tuple[int, str]:
    bin_path = _graphify_bin()
    if bin_path is None:
        return -1, "graphify no está en el PATH"
    run_env = None
    if env:
        import os

        run_env = {**os.environ, **env}
    proc = subprocess.run(
        [bin_path, *args],
        cwd=str(cwd or REPO_ROOT),
        env=run_env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _normalize(platforms: list[str] | None) -> list[str]:
    selected = platforms or list(DEFAULT_PLATFORMS)
    return [p for p in (x.strip().lower() for x in selected) if p]


def _validate(platforms: list[str]) -> list[str]:
    unknown = [p for p in platforms if p not in VALID_PLATFORMS]
    if unknown:
        raise ValueError(
            f"plataforma(s) no soportada(s): {unknown}. "
            f"Soportadas: {', '.join(VALID_PLATFORMS)}"
        )
    return platforms


def status() -> dict[str, Any]:
    """Estado del binario graphify y plataformas instaladas (por marcadores)."""
    bin_path = _graphify_bin()
    installed = []
    for platform in VALID_PLATFORMS:
        markers = PLATFORM_MARKERS.get(platform, [])
        if markers and any(m.exists() for m in markers):
            installed.append(platform)
    return {
        "available": bin_path is not None,
        "bin": bin_path,
        "installed": sorted(installed),
        "default_platforms": list(DEFAULT_PLATFORMS),
    }


def register() -> dict[str, Any]:
    """Registra el skill de graphify con el asistente LLM detectado (`graphify install`)."""
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH."}
    code, out = _run(["install"])
    return {"code": code, "salida": out[:2000]}


def install(platforms: list[str] | None = None) -> dict[str, Any]:
    """Instala el skill de graphify en los clientes LLM indicados."""
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH. Instálalo con `uv tool install graphifyy`."}
    try:
        selected = _validate(_normalize(platforms))
    except ValueError as exc:
        return {"error": str(exc)}
    report: dict[str, Any] = {"platforms": selected, "results": []}
    for platform in selected:
        code, out = _run(["install", "--platform", platform])
        report["results"].append({"platform": platform, "code": code, "salida": out[:400]})
    return report


def uninstall(platforms: list[str] | None = None) -> dict[str, Any]:
    """Desinstala el skill de graphify de los clientes LLM indicados."""
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH."}
    try:
        selected = _validate(_normalize(platforms))
    except ValueError as exc:
        return {"error": str(exc)}
    report: dict[str, Any] = {"platforms": selected, "results": []}
    for platform in selected:
        code, out = _run(["uninstall", platform])
        report["results"].append({"platform": platform, "code": code, "salida": out[:400]})
    return report


def update(target: str | Path | None = None) -> dict[str, Any]:
    """Actualiza el grafo de conocimiento del perfil de usuario (sin LLM).

    Indexa la carpeta indicada (default: ~/.atlasai) y escribe el grafo en
    ~/.atlasai/graphify-out via GRAPHIFY_OUT. Vive en el perfil porque con
    `uv tool install` Atlas es un solo .exe: el contexto del LLM se genera
    aquí, externo al repo, y se registra en el proyecto (GRAPHIFY_OUT_PATH).
    """
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH."}
    dest = str(target or user_home())
    code, out = _run(
        ["update", dest],
        env={"GRAPHIFY_OUT": str(graphify_out_dir())},
    )
    return {"code": code, "salida": out[:2000]}


def graph_path() -> Path:
    """Devuelve la ruta al grafo de conocimiento (si existe)."""
    return graphify_out_dir() / "graph.json"