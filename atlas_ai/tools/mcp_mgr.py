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

import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from atlas_ai.tools.config_store import AtlasConfig, sanitize_name
from atlas_ai.tools.installer import ask_yes
from atlas_ai.paths import user_mcps_dir

MCP_DEST = user_mcps_dir()
CLEAN_DIRS = (".venv", "venv", "node_modules", ".tox", "__pycache__",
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
        _rmtree_robust(dest, attempts=3)
    dest.mkdir(parents=True)
    for item in src.iterdir():
        if item.name in CLEAN_DIRS or any(item.match(g) for g in CLEAN_GLOBS):
            continue
        shutil.copytree(item, dest / item.name) if item.is_dir() else shutil.copy2(item, dest / item.name)
    return dest  # type: ignore[return-value]


def _flatten_nested_clone(root: Path) -> None:
    """Aplana clones anidados ('<name>/.X_download/...') en su raiz.

    Delega en la misma logica del gateway (gateway/discovery.py) para que la
    auto-reparacion sea identica en instalacion y en descubrimiento.
    """
    from atlas_ai.gateway.discovery import _flatten_nested_clone as _impl

    _impl(root)


def _prepare(source: str, name: str | None) -> dict[str, Any]:
    """Clona o copia a ~/.atlasai/mcps/<name> y limpia el contenido."""
    src = Path(source)
    base_name = name or (src.name if src.is_dir() else _guess_from_url(source))
    safe = sanitize_name(base_name)

    if re.match(r"^https?://", source):
        if not _git_available():
            raise SystemExit("Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).")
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
            _rmtree_robust(item, attempts=3)
    for pattern in CLEAN_GLOBS:
        for p in root.rglob(pattern):
            if p.is_dir():
                _rmtree_robust(p, attempts=3)
            else:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    time.sleep(0.2)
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


def add_mcp(
    source: str, name: str | None = None, yes: bool = False, allow_risky: bool = False
) -> dict[str, Any]:
    """Instala un MCP de terceros con revisión previa (F6): licencia, punto de entrada,
    escaneo AST de riesgos y dependencias. Con hallazgos de riesgo exige confirmación
    explícita (o --allow-risky si es no interactivo). Tras instalar arranca el MCP y
    comprueba que expone tools: si no responde, se registra INACTIVO."""
    from atlas_ai.tools import vetting

    prep = _prepare(source, name)
    prepared = prep["prepared"]
    review = vetting.vet_mcp(prepared, prep["name"])
    entry = review["entry"]["path"]

    report: dict[str, Any] = {
        "mcp": prep["name"],
        "source": prep["source"],
        "clonado": prep.get("clone", False),
        "contenido": sorted(p.name for p in prepared.iterdir())[:30],
        "entry": entry,
        "revision": {"verdict": review["verdict"], "reasons": review["reasons"],
                     "license": review["license"]["id"]},
        "revision_lines": vetting.format_report(review),
    }

    if review["verdict"] == "blocked":
        _rmtree_robust(prepared, attempts=3)
        report["estado"] = "bloqueado"
        return report
    risky = review["verdict"] == "review"
    if risky and yes and not allow_risky:
        _rmtree_robust(prepared, attempts=3)
        report["estado"] = "rechazado_riesgo"
        return report
    if not yes or risky:
        for line in report["revision_lines"]:
            print(line)
    if risky and not yes and not ask_yes(
        "Se detectaron hallazgos de RIESGO. ¿Registrar el MCP de todas formas?", default=False
    ):
        _rmtree_robust(prepared, attempts=3)
        return {"mcp": prep["name"], "estado": "cancelado", "revision": report["revision"]}

    ok = yes or ask_yes(f"Registrar el MCP '{prep['name']}' en el gateway? [s/N]", default=False)
    if not ok:
        _rmtree_robust(prepared, attempts=3)
        return {"mcp": prep["name"], "estado": "cancelado"}

    final = MCP_DEST / prep["name"]
    if final.exists():
        _rmtree_robust(final, attempts=3)
    shutil.move(str(prepared), str(final))
    report["path"] = str(final)

    # Auto-reparacion: si el clon quedo anidado en .<name>_download, aplanarlo.
    _flatten_nested_clone(final)
    entry = vetting.find_entry(final, prep["name"]) or entry

    report["install"] = _install_repo_deps(final, yes)

    # Health check: arranca el MCP y lista sus tools; si no responde queda inactivo.
    health = vetting.healthcheck_mcp(final, entry, python=python_())
    report["healthcheck"] = health

    config = AtlasConfig()
    config.register_mcp(
        prep["name"],
        source=prep["source"],
        path=str(final),
        entry=entry,
        active=bool(health["ok"]),
    )
    report["config"] = "registrado" if health["ok"] else "registrado_inactivo"
    from atlas_ai.brain.hooks import learn_installed

    learn_installed("mcp", prep["name"], source=prep["source"],
                    description=f"MCP externo ({len(health.get('tools', []))} tools)",
                    body="Tools: " + ", ".join(health.get("tools", [])))
    if health["ok"] and (yes or ask_yes("¿Activar este MCP en todos los clientes ('use mcp')?", default=True)):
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
    if not (path.exists() and (delete_folder is True or ask_yes(f"¿Eliminar la carpeta {path}? [s/N]", default=False))):
        return {"mcp": name, "estado": "desregistrado", "carpeta": str(path)}
    # Windows no borra un directorio que es el cwd de un proceso en marcha, y el
    # gateway respawnea el proceso del MCP (bucle supervise, máx 3) tras cada
    # kill. Truco fiable: renombrar la carpeta a un "tumba" (.atlas_removing)
    # que libera la ruta original -> el gateway ya no puede respawnear con cwd
    # dentro -> se borra la tumba con reintentos. Así no quedan remanentes
    # (.git, logs) como pasaba con rmtree(ignore_errors=True).
    renamed = path.with_name(path.name + ".atlas_removing")
    for _attempt in range(6):
        _kill_mcp_processes(path)
        if path.exists() and not renamed.exists():
            try:
                path.rename(renamed)
            except OSError:
                pass
        if renamed.exists():
            if _rmtree_robust(renamed, attempts=4):
                return {"mcp": name, "estado": "eliminado"}
        elif not path.exists():
            return {"mcp": name, "estado": "eliminado"}
    return {"mcp": name, "estado": "desregistrado", "carpeta": str(path),
            "error": "carpeta en uso; reinicia el gateway y vuelve a intentarlo"}


def _rmtree_robust(path: Path, attempts: int = 3) -> bool:
    """Borra la carpeta reintentando y forzando read-only; True si ya no existe.

    NO usa ignore_errors (que traga en silencio los archivos bloqueados): con
    onerror se limpia el atributo read-only y se reintenta cada archivo, para
    que remanentes como .git/objects/pack no queden huérfanos.
    """
    import os
    import stat

    def _onerror(func, p, exc_info):
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except OSError:
            pass

    for _ in range(attempts):
        if not path.exists():
            return True
        shutil.rmtree(path, onerror=_onerror)
        if not path.exists():
            return True
        time.sleep(0.3)
    return not path.exists()


def _kill_mcp_processes(path: Path) -> None:
    """Mata los procesos cuyo command line referencia la carpeta del MCP.

    Solo afecta a procesos cuyo cmdline contenga la ruta del MCP (p. ej. los
    subprocesos lanzados por el gateway con cwd dentro de la carpeta). Nunca
    toca procesos de otros proyectos. Multiplataforma: usa PowerShell en
    Windows y pgrep/pkill en Unix.
    """
    root = str(path)
    try:
        if os.name == "nt":
            # Escapa comillas simples (literal PowerShell '' ) para que una ruta
            # con apostrofe no cierre el string e inyecte comandos.
            safe_root = root.lower().replace("'", "''")
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -like '*{safe_root}*' }} | "
                 "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
        else:
            if not shutil.which("pkill"):
                return
            # pgrep -f lista pids por cmdline; pkill -f mata por cmdline.
            subprocess.run(
                ["pkill", "-f", str(root)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
            )
    except (OSError, subprocess.SubprocessError):
        pass
    time.sleep(0.4)


def update_mcp(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    entry = config.list_mcps().get(name)
    if entry is None:
        return {"mcp": name, "estado": "no_registrado"}
    path = Path(entry["path"])
    if not path.exists():
        return {"mcp": name, "estado": "carpeta_faltante"}
    if entry.get("source", "").startswith(("http://", "https://")):
        if not _git_available():
            return {
                "mcp": name,
                "estado": "sin_git",
                "salida": "Git no está instalado. Instale Git para esta operación (https://git-scm.com/ o GitHub Desktop).",
            }
        proc = subprocess.run(
            ["git", "-C", str(path), "pull"], capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
        _flatten_nested_clone(path)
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