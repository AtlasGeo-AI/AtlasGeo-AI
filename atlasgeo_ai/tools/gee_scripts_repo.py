# ==============================================================================
# SCRIPT_ID: tools_gee_scripts_repo
# DESCRIPTION: Lista, lee y sube scripts JS al repositorio git del Code Editor de Earth Engine del usuario
#   (earthengine.googlesource.com/users/<usuario>/<repo>). Google no ofrece API REST para scripts: el unico
#   camino documentado es git, y el token OAuth de la sesion de GEE basta (verificado con clone y push).
#   Nunca sobrescribe un script existente salvo overwrite=True y nunca toca otros archivos del repo.
# INPUTS: {"repo": "str users/<usuario>/<repo> o enlace accept_repo", "path": "str ruta .js", "code": "str"}
# OUTPUTS: {"scripts": "list[{path, bytes}]", "pushed": "str"}
# DEPENDENCIES: [git, earthengine-api]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

HOST = "https://earthengine.googlesource.com/"
DEFAULT_DIR = "atlasgeo"                 # carpeta propia dentro del repo: lo que sube AtlasGeo queda aparte
MAX_BYTES = 512 * 1024
_REPO_RE = re.compile(r"^users/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+$")
_SEG_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")


def parse_repo(text: str) -> str:
    """`users/x/y` desde ese texto, un enlace `...?accept_repo=users/x/y` o un `git clone https://.../users/x/y`."""
    t = (text or "").strip()
    m = re.search(r"users/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", t)
    repo = m.group(0).removesuffix(".git") if m else t
    if not _REPO_RE.match(repo):
        raise ValueError("repositorio no valido: usa users/<usuario>/<repo> (o el enlace accept_repo del Code Editor)")
    return repo


def get_repo() -> str:
    from atlasgeo_ai.tools import gee_auth

    return str(gee_auth.read_config().get("scripts_repo") or "")


def set_repo(text: str) -> str:
    from atlasgeo_ai.tools import gee_auth

    repo = parse_repo(text) if (text or "").strip() else ""
    gee_auth.update_config(scripts_repo=repo)
    return repo


def clean_path(path: str) -> str:
    """Ruta relativa .js dentro del repo; sin carpeta cae en `atlasgeo/`."""
    p = (path or "").strip().replace("\\", "/").strip("/")
    if not p:
        raise ValueError("indica el nombre del script")
    if not p.lower().endswith(".js"):
        p += ".js"
    parts = p.split("/")
    if len(parts) == 1:
        parts = [DEFAULT_DIR, *parts]
    if not all(_SEG_RE.match(s) and s not in (".", "..") and not s.startswith(".git") for s in parts):
        raise ValueError("la ruta solo admite letras, digitos, '_', '-', '.' y '/'")
    return "/".join(parts)


def _env(ee: Any) -> dict[str, str]:
    from google.auth.transport.requests import Request

    cred = ee.data.get_persistent_credentials()
    cred.refresh(Request())
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Bearer {cred.token}",
                "GCM_INTERACTIVE": "never", "GIT_ASKPASS": "echo", "SSH_ASKPASS": "echo"})     # fuera de argv: no se ve en procesos
    return env


def _git(env: dict[str, str], *args: str, cwd: str | None = None) -> str:
    # stdin cerrado y sin credential helper: dentro de un servidor MCP (stdio) git no debe esperar entrada ni
    # abrir ventanas del Administrador de credenciales; con el token Bearer no necesita nada mas.
    try:
        r = subprocess.run(["git", "-c", "credential.helper=", *args], capture_output=True, text=True, timeout=60,
                           cwd=cwd, env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"git {args[0]} no respondio en 60 s (red o credenciales); no se subio nada") from exc
    out = (r.stdout + r.stderr).strip()
    token = env.get("GIT_CONFIG_VALUE_0", "").removeprefix("Authorization: Bearer ")
    if token:
        out = out.replace(token, "***")
    if r.returncode != 0:
        raise RuntimeError(out[:400] or f"git {args[0]} fallo")
    return out


def _clone(env: dict[str, str], repo: str, dest: str) -> None:
    _git(env, "clone", "--depth", "1", HOST + repo, dest)


def _js_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.js") if ".git" not in p.relative_to(root).parts)


def list_scripts(ee: Any, repo: str = "") -> dict[str, Any]:
    try:
        repo = parse_repo(repo or get_repo())
        env = _env(ee)
        with tempfile.TemporaryDirectory(prefix="atlasgeo_gee_repo_") as td:
            _clone(env, repo, td)
            rows = [{"path": p.relative_to(td).as_posix(), "bytes": p.stat().st_size} for p in _js_files(Path(td))]
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    return {"repo": repo, "scripts": rows, "count": len(rows)}


def read_script(ee: Any, path: str, repo: str = "") -> dict[str, Any]:
    try:
        repo, rel = parse_repo(repo or get_repo()), clean_path(path)
        env = _env(ee)
        with tempfile.TemporaryDirectory(prefix="atlasgeo_gee_repo_") as td:
            _clone(env, repo, td)
            f = Path(td) / rel
            if not f.is_file():
                return {"error": f"no existe {rel} en {repo}"}
            return {"repo": repo, "path": rel, "code": f.read_text(encoding="utf-8")}
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}


def _note(path: str, repo_hint: str = "", error: str | None = None) -> None:
    try:
        from atlasgeo_ai.tools import gee_exports

        gee_exports.note("script", path, repo_hint, error)
    except Exception:  # noqa: BLE001 - el registro nunca rompe la subida
        pass


def push_script(ee: Any, path: str, code: str, repo: str = "", overwrite: bool = False) -> dict[str, Any]:
    """Sube UN script .js al repo (commit + push). Sin carpeta va a `atlasgeo/`. No sobrescribe salvo overwrite."""
    try:
        repo, rel = parse_repo(repo or get_repo()), clean_path(path)
        if not (code or "").strip():
            return {"error": "el script esta vacio"}
        if len(code.encode("utf-8")) > MAX_BYTES:
            return {"error": "el script supera 512 KB"}
        env = _env(ee)
        with tempfile.TemporaryDirectory(prefix="atlasgeo_gee_repo_") as td:
            _clone(env, repo, td)
            f = Path(td) / rel
            if f.exists() and not overwrite:
                return {"error": f"ya existe {rel} en {repo}: usa otro nombre (no se sobrescribe)"}
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(code, encoding="utf-8", newline="\n")
            _git(env, "add", "--", rel, cwd=td)
            _git(env, "-c", "user.name=AtlasGeo", "-c", "user.email=atlasgeo@localhost",
                 "commit", "-m", f"AtlasGeo: {rel}", cwd=td)
            branch = _git(env, "rev-parse", "--abbrev-ref", "HEAD", cwd=td) or "master"
            _git(env, "push", "origin", f"HEAD:{branch}", cwd=td)
    except Exception as exc:  # noqa: BLE001
        _note(path, repo_hint=repo if isinstance(repo, str) else "", error=str(exc))
        return {"error": str(exc)}
    _note(rel, repo_hint=repo)
    return {"status": "ok", "repo": repo, "pushed": rel,
            "note": "Recarga la pestaña Scripts del Code Editor para verlo."}
