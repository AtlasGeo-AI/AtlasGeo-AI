# ==============================================================================
# SCRIPT_ID: cli_graphify_mgr
# DESCRIPTION: Gestion del frontend de conocimiento graphify (Fase 5). Expone
#   comandos CLI asequibles (atlasgeo graphify ...) que envuelven el binario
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
import threading
import subprocess
from pathlib import Path
from typing import Any

from atlasgeo_ai.paths import graphify_dir, graphify_out_dir, user_home

# Plataformas soportadas por `graphify install` (--platform).
VALID_PLATFORMS = [
    "claude", "codex", "opencode", "kilo", "aider", "copilot", "claw", "droid",
    "trae", "trae-cn", "hermes", "kiro", "pi", "codebuddy", "antigravity",
    "antigravity-windows", "windows", "kimi", "amp", "agents", "devin",
    "gemini", "cursor",
]

# Plataformas que atlasgeo instala por defecto al instalar el proyecto.
DEFAULT_PLATFORMS = ["claude", "antigravity", "opencode"]

# Marcadores de instalacion por plataforma (detecta si el skill esta presente).
# Con `graphify install --project` los archivos se crean en el cwd (graphify_dir),
# al mismo nivel que graphify-out/, NO en carpetas globales del LLM.
PLATFORM_MARKERS: dict[str, list[Path]] = {
    "claude": [
        graphify_dir() / "CLAUDE.md",
        graphify_dir() / ".claude" / "settings.json",
        graphify_dir() / ".claude" / "hooks" / "PreToolUse.ts",
    ],
    "antigravity": [
        graphify_dir() / ".agents" / "skills" / "graphify" / "SKILL.md",
        graphify_dir() / ".agents" / "rules" / "graphify.md",
        graphify_dir() / ".agents" / "workflows",
    ],
    "opencode": [
        graphify_dir() / "AGENTS.md",
        graphify_dir() / ".opencode" / "skills" / "graphify" / "SKILL.md",
        graphify_dir() / ".opencode" / "plugins" / "graphify.js",
    ],
    "cursor": [graphify_dir() / ".cursor" / "rules" / "graphify.mdc"],
    "kimi": [graphify_dir() / ".kimi" / "skills" / "graphify" / "SKILL.md"],
    "codex": [graphify_dir() / ".codex" / "skills" / "graphify" / "SKILL.md"],
    "gemini": [graphify_dir() / ".gemini" / "skills" / "graphify" / "SKILL.md"],
    "aider": [graphify_dir() / ".aider" / "graphify" / "SKILL.md"],
    "kiro": [graphify_dir() / ".kiro" / "skills" / "graphify" / "SKILL.md"],
    "pi": [graphify_dir() / ".pi" / "agent" / "skills" / "graphify" / "SKILL.md"],
    "devin": [graphify_dir() / ".devin" / "skills" / "graphify" / "SKILL.md"],
    "hermes": [graphify_dir() / ".hermes" / "skills" / "graphify" / "SKILL.md"],
    "copilot": [graphify_dir() / ".copilot" / "skills" / "graphify" / "SKILL.md"],
    "agents": [graphify_dir() / ".agents" / "skills" / "graphify" / "SKILL.md"],
}


_RUN_TIMEOUT = 600.0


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
    try:
        proc = subprocess.run(
            [bin_path, *args],
            cwd=str(cwd or graphify_dir()),
            env=run_env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_RUN_TIMEOUT,   # un graphify colgado no debe bloquear al gateway/hilo de update
        )
    except subprocess.TimeoutExpired:
        return -2, f"graphify excedió {_RUN_TIMEOUT}s y fue cancelado"
    except OSError as exc:
        return -1, f"no se pudo ejecutar graphify: {exc}"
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
    """Registra el skill de graphify con el asistente LLM detectado
    (`graphify install --project`, alcance del perfil)."""
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH."}
    code, out = _run(["install", "--project"])
    return {"code": code, "salida": out[:2000]}


def install(platforms: list[str] | None = None) -> dict[str, Any]:
    """Instala el skill de graphify en los clientes LLM indicados.

    Usa `graphify install --project` con cwd en graphify_dir(): los archivos
    del skill se crean en ~/.atlasgeo/graphify/ (al mismo nivel que graphify-out),
    NO en las carpetas globales de cada LLM.
    """
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH. Instálalo con `uv tool install graphifyy`."}
    try:
        selected = _validate(_normalize(platforms))
    except ValueError as exc:
        return {"error": str(exc)}
    report: dict[str, Any] = {"platforms": selected, "results": []}
    for platform in selected:
        code, out = _run(["install", "--project", "--platform", platform], cwd=graphify_dir())
        report["results"].append({"platform": platform, "code": code, "salida": out[:400]})
    return report


def uninstall(platforms: list[str] | None = None) -> dict[str, Any]:
    """Desinstala el skill de graphify de los clientes LLM indicados (alcance del perfil)."""
    bin_path = _graphify_bin()
    if bin_path is None:
        return {"error": "graphify no está en el PATH."}
    try:
        selected = _validate(_normalize(platforms))
    except ValueError as exc:
        return {"error": str(exc)}
    report: dict[str, Any] = {"platforms": selected, "results": []}
    for platform in selected:
        code, out = _run(["uninstall", "--project", "--platform", platform], cwd=graphify_dir())
        report["results"].append({"platform": platform, "code": code, "salida": out[:400]})
    return report


def update(target: str | Path | None = None) -> dict[str, Any]:
    """Actualiza el grafo de conocimiento del perfil de usuario (sin LLM).

    Indexa la carpeta indicada (default: ~/.atlasgeo, que solo rastrea
    generated_scripts/mcps/skills via .graphifyignore) y escribe el grafo en
    ~/.atlasgeo/graphify/graphify-out via GRAPHIFY_OUT. Vive en el perfil porque
    con `uv tool install` AtlasGeo es un solo .exe: el contexto del LLM se genera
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


_update_lock = threading.Lock()
_update_pending = False


def schedule_update(logger: Any = None) -> dict[str, Any]:
    """Lanza `graphify update` en segundo plano sin bloquear al llamador.

    Se usa tras persistir un script validado (Regla 4.2: cada script nuevo debe
    quedar indexado en el grafo). Si ya hay una actualización en curso, marca
    una pendiente y se ejecuta una sola vez más al terminar (coalescing), de
    modo que ráfagas de scripts no lancen N procesos. Nunca lanza excepciones.
    """
    global _update_pending
    if _graphify_bin() is None:
        return {"estado": "omitido", "motivo": "graphify no está en el PATH"}

    if not _update_lock.acquire(blocking=False):
        _update_pending = True
        return {"estado": "en_cola"}

    def _worker() -> None:
        global _update_pending
        try:
            while True:
                _update_pending = False
                try:
                    res = update()
                    if logger is not None:
                        logger.info(f"[graphify] update tras persistir script (code={res.get('code')})")
                except Exception as exc:  # noqa: BLE001
                    if logger is not None:
                        logger.warning(f"[graphify] update falló: {exc}")
                if not _update_pending:
                    break
        finally:
            _update_lock.release()

    threading.Thread(target=_worker, name="graphify-update", daemon=True).start()
    return {"estado": "programado"}


def graph_path() -> Path:
    """Devuelve la ruta al grafo de conocimiento (si existe)."""
    return graphify_out_dir() / "graph.json"