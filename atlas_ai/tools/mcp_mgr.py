# ==============================================================================
# SCRIPT_ID: cli_mcp_manager
# DESCRIPTION: Gestor dinamico de plugins MCP (Fase 5).
#   - add-mcp <url-github|ruta>: descarga/clona el MCP, valida su estructura,
#     pide confirmacion, limpia carpetas de conflicto (.git, .venv, __pycache__,
#     ...) e instala sus dependencias previa confirmacion. Sin LLM.
#   - remove/update/list/use: des-registra, actualiza (git pull/reclonar),
#     lista y activa/desactiva MCPs en el gateway.
# INPUTS: {"source": "str url-o-ruta", "name": "str opcional", "yes": "bool"}
# OUTPUTS: {"dict": "reporte de cada operacion"}
# DEPENDENCIES: [subprocess, shutil, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from atlas_ai.tools.config_store import AtlasConfig, sanitize_name
from atlas_ai.tools.installer import ask_yes
from atlas_ai.paths import user_mcps_dir

MCP_DEST = user_mcps_dir()
CLEAN_DIRS = (".git", ".venv", "venv", "node_modules", ".tox", "__pycache__",
              ".pytest_cache", ".mypy_cache", ".ruff_cache", ".idea")
CLEAN_GLOBS = ("*.pyc", "*.egg-info", "*.pyo")


def _git_available() -> bool:
    return shutil.which("git") is not None


def _clone(url: str, dest: Path) -> tuple[int, str]:
    proc = subprocess.run(
        ["git", "clone", "--depth", "1", url, str(dest)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _clean_copies(src: Path) -> None:
    """Copia recursiva omitiendo carpetas/archivos de conflicto."""
    dest = Path(str(src) + ".atlas_tmp")
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for item in src.iterdir():
        if item.name in CLEAN_DIRS or any(item.match(g) for g in CLEAN_GLOBS):
            continue
        shutil.copytree(item, dest / item.name) if item.is_dir() else shutil.copy2(item, dest / item.name)
    return dest  # type: ignore[return-value]


def _prepare(source: str, name: str | None) -> dict[str, Any]:
    """Clona o copia a ~/.atlasai/mcps/<name> y limpia el contenido."""
    src = Path(source)
    base_name = name or (src.name if src.is_dir() else _guess_from_url(source))
    safe = sanitize_name(base_name)

    if re.match(r"^https?://", source):
        if not _git_available():
            raise SystemExit("git no está instalado. Instálalo para descargar MCPs desde GitHub.")
        tmp = MCP_DEST / f".{safe}_download"
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
        code, out = _clone(source, tmp)
        if code != 0:
            shutil.rmtree(tmp, ignore_errors=True)
            raise SystemExit(f"fallo al clonar {source}: {out}")
        _clean_tree(tmp)
        return {"name": safe, "prepared": tmp, "source": source, "clone": True}
    if src.is_dir():
        tmp = _clean_copies(src)
        return {"name": safe, "prepared": tmp, "source": str(src), "clone": False}
    raise SystemExit(f"ruta inválida: {source}")


def _clean_tree(root: Path) -> None:
    """Elimina carpetas de conflicto dentro del clon (.git, .venv, etc.)."""
    for item in list(root.iterdir()):
        if item.name in CLEAN_DIRS:
            shutil.rmtree(item, ignore_errors=True)
    for pattern in CLEAN_GLOBS:
        for p in root.rglob(pattern):
            if p.is_dir():
                shutil.rmtree(p, ignore_errors=True)
            else:
                p.unlink(missing_ok=True)


def _guess_from_url(url: str) -> str:
    stripped = url.rstrip("/").split("/")
    return stripped[-1].removesuffix(".git") if stripped else "mcp"


def _find_entry(prepared: Path, name: str) -> str:
    candidates = [
        prepared / "main.py",
        prepared / "server.py",
        prepared / "src" / "server.py",
        prepared / "src" / name / "server.py",
    ]
    for c in candidates:
        if c.is_file():
            return str(c.relative_to(prepared)).replace("\\", "/")
    return "main.py"


def _install_repo_deps(prepared: Path, yes: bool) -> dict[str, Any]:
    """Instala dependencias del MCP si trae pyproject/requirements, previa confirmacion."""
    manifest = None
    for name in ("pyproject.toml", "requirements.txt"):
        if (prepared / name).exists():
            manifest = prepared / name
            break
    if manifest is None:
        return {"skipped": "sin requirements/pyproject"}
    ok = yes or ask_yes(f"¿Instalar dependencias de {manifest.name}? [s/N]", default=False)
    if not ok:
        return {"deps": "omitido"}
    cmd = (["uv", "sync"] if shutil.which("uv") else [python_(), "-m", "pip", "install", "-r", str(manifest)])
    if manifest.name == "requirements.txt" and cmd and cmd[0] == "uv":
        cmd = ["uv", "pip", "install", "-r", str(manifest)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return {"deps": "instaladas" if proc.returncode == 0 else "fallo", "salida": (proc.stdout + proc.stderr)[:400]}


def python_() -> str:
    import sys

    return sys.executable or "python"


def add_mcp(source: str, name: str | None = None, yes: bool = False) -> dict[str, Any]:
    prep = _prepare(source, name)
    prepared = prep["prepared"]

    report: dict[str, Any] = {
        "mcp": prep["name"],
        "source": prep["source"],
        "clonado": prep.get("clone", False),
        "contenido": sorted(p.name for p in prepared.iterdir())[:30],
        "entry": _find_entry(prepared, prep["name"]),
    }

    ok = yes or ask_yes(f"Registrar el MCP '{prep['name']}' en el gateway? [s/N]", default=False)
    if not ok:
        shutil.rmtree(prepared, ignore_errors=True)
        return {"mcp": prep["name"], "estado": "cancelado"}

    final = MCP_DEST / prep["name"]
    if final.exists():
        shutil.rmtree(final, ignore_errors=True)
    shutil.move(str(prepared), str(final))
    report["path"] = str(final)

    report["install"] = _install_repo_deps(final, yes)

    config = AtlasConfig()
    config.register_mcp(
        prep["name"],
        source=prep["source"],
        path=str(final),
        entry=report["entry"],
        active=True,
    )
    report["config"] = "registrado"
    if yes or ask_yes("¿Activar este MCP en todos los clientes ('use mcp')?", default=True):
        data = config.load()
        if "*" not in data["use_mcps"]:
            data["use_mcps"].append("*")
        config.save(data)
    return report


def remove_mcp(name: str, yes: bool = False, delete_folder: bool = False) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.unregister_mcp(name):
        return {"mcp": name, "estado": "no_registrado"}
    path = MCP_DEST / name
    if path.exists() and (delete_folder is True or ask_yes(f"¿Eliminar la carpeta {path}? [s/N]", default=False)):
        shutil.rmtree(path, ignore_errors=True)
        return {"mcp": name, "estado": "eliminado"}
    return {"mcp": name, "estado": "desregistrado", "carpeta": str(path)}


def update_mcp(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    entry = config.list_mcps().get(name)
    if entry is None:
        return {"mcp": name, "estado": "no_registrado"}
    path = Path(entry["path"])
    if not path.exists():
        return {"mcp": name, "estado": "carpeta_faltante"}
    if entry.get("source", "").startswith(("http://", "https://")):
        proc = subprocess.run(
            ["git", "-C", str(path), "pull"], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        return {"mcp": name, "estado": "pull_ok" if proc.returncode == 0 else "pull_fallo",
                "salida": (proc.stdout + proc.stderr)[:400]}
    return {"mcp": name, "estado": "sin_origen_git_remoto"}


def list_mcps(config: AtlasConfig) -> dict[str, Any]:
    return config.list_mcps()


def use_mcps(names: list[str], config: AtlasConfig) -> dict[str, Any]:
    registered = config.list_mcps()
    available = set(registered) | {"*"}
    unknown = [n for n in names if n not in available]
    if unknown:
        return {"error": f"no registrados: {unknown}", "disponibles": sorted(available)}
    report = config.set_use_mcps(names)
    return {"use_mcps": names, "guardado": str(report)}