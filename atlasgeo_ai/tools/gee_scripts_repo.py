# ==============================================================================
# SCRIPT_ID: tools_gee_scripts_repo
# DESCRIPTION: Repositorios git del Code Editor de Earth Engine del usuario (earthengine.googlesource.com/users/<u>/*).
#   Dos usos separados: el repositorio de TOOLS de AtlasGeo-AI (solo tools reutilizables, agrupadas en carpetas de
#   primer nivel: preproceso/nubes...) y los demas repositorios del usuario (sus analisis y procesos, ordenados como
#   el quiera). Ademas, los repositorios que un colega le compartio y el registro (con su modo: lectura o escritura,
#   el mismo que le dieron en el Code Editor): se usan y se rastrean igual; solo se escribe en los de escritura. Un script propio se nombra `<repo>/<carpeta>/<nombre>`; uno de un repositorio seguido,
#   `users/<u>/<repo>:<ruta>` (forma que tambien sirve para los propios). Lee y lista con Gitiles
#   (sin clonar) y escribe con git (commit + push); el token OAuth de la sesion de GEE basta. Nunca sobrescribe sin
#   overwrite=True, nunca guarda un analisis en el repositorio de tools y nunca toca archivos que no se le pidieron.
# INPUTS: {"ref": "str <repo>/<carpeta>/<nombre> o users/<u>/<repo>:<ruta>", "code": "str"}
# OUTPUTS: {"dict": "repositorios, scripts de una carpeta, codigo de un script o resultado de guardar/mover/borrar"}
# DEPENDENCIES: [git, earthengine-api]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import base64
import json
import logging
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

HOST = "https://earthengine.googlesource.com/"
LEGACY_SUFFIX = ".js"                        # lo subido antes por AtlasGeo llevaba extension; el Code Editor no
MAX_BYTES = 512 * 1024
HTTP_TIMEOUT_S = 30
USER_CONFIG_KEY = "user"                    # users/<usuario> del Code Editor: con el se listan todos sus repositorios
LEGACY_CONFIG_KEYS = ("tools_repo", "scripts_repo")   # configuraciones anteriores (ruta de un repositorio)
TOOLS_REPO_NAME = "AtlasGeo-AI"             # el repositorio de tools se reconoce por su nombre
USER_HINT = "Configura tu usuario del Code Editor (users/<usuario>) en WebUI > Sistema > Configuracion > Earth Engine."
FOLLOWED_CONFIG_KEY = "followed_repos"      # repositorios compartidos que el usuario registro: [{repo, write}]
_REPO_RE = re.compile(r"^users/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+$")
_USER_RE = re.compile(r"users/[A-Za-z0-9_.\-]+")
_SEG_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_GITILES_PREFIX = ")]}'"                    # Gitiles antepone esto al JSON
_log = logging.getLogger(__name__)


class RepoError(ValueError):
    """Referencia a un repositorio o script que no se puede usar (se explica al usuario)."""


def parse_repo(text: str) -> str:
    """`users/x/y` desde ese texto, un enlace `...?accept_repo=users/x/y` o un `git clone https://.../users/x/y`."""
    t = (text or "").strip()
    m = re.search(r"users/[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+", t)
    repo = m.group(0).removesuffix(".git") if m else t
    if not _REPO_RE.match(repo):
        raise ValueError("repositorio no valido: usa users/<usuario>/<repo> (o el enlace accept_repo del Code Editor)")
    return repo


def parse_user(text: str) -> str:
    """`users/<usuario>` desde `users/<usuario>`, `<usuario>`, la ruta de uno de sus repositorios o un enlace accept_repo."""
    t = (text or "").strip().strip("/")
    match = _USER_RE.search(t)
    user = match.group(0) if match else (f"users/{t}" if t and "/" not in t else "")
    if not re.fullmatch(r"users/[A-Za-z0-9_.\-]+", user):
        raise ValueError("usuario no valido: escribe users/<usuario> (el que ves en el Code Editor, p. ej. users/kriptom)")
    return user


def code_editor_user() -> str:
    """`users/<usuario>` configurado (o deducido de la configuracion anterior, que guardaba la ruta de un repositorio)."""
    from atlasgeo_ai.tools import gee_auth

    cfg = gee_auth.read_config()
    if cfg.get(USER_CONFIG_KEY):
        return str(cfg[USER_CONFIG_KEY])
    legacy = next((str(cfg[k]) for k in LEGACY_CONFIG_KEYS if cfg.get(k)), "")
    return legacy.rsplit("/", 1)[0] if legacy else ""


def set_user(text: str) -> str:
    from atlasgeo_ai.tools import gee_auth

    user = parse_user(text) if (text or "").strip() else ""
    gee_auth.update_config(**{USER_CONFIG_KEY: user})
    return user


def tools_repo() -> str:
    """Repositorio de tools de AtlasGeo-AI: el que se llama AtlasGeo-AI en tu cuenta del Code Editor."""
    user = code_editor_user()
    return f"{user}/{TOOLS_REPO_NAME}" if user else ""


def followed() -> dict[str, bool]:
    """{repositorio: es de escritura} de los repositorios compartidos que el usuario registro."""
    from atlasgeo_ai.tools import gee_auth

    out: dict[str, bool] = {}
    for item in gee_auth.read_config().get(FOLLOWED_CONFIG_KEY) or []:
        if isinstance(item, str):                # formato anterior: solo la ruta (lectura)
            out[item] = False
        elif isinstance(item, dict) and item.get("repo"):
            out[str(item["repo"])] = bool(item.get("write"))
    return out


def followed_repos() -> list[str]:
    return list(followed())


def _save_followed(entries: dict[str, bool]) -> None:
    from atlasgeo_ai.tools import gee_auth

    gee_auth.update_config(**{FOLLOWED_CONFIG_KEY: [{"repo": r, "write": w} for r, w in entries.items()]})


def follow_repo(ee: Any, text: str, write: bool = False) -> dict[str, Any]:
    """Registra un repositorio compartido (`users/<u>/<repo>` o el enlace accept_repo) con su modo: `write` = te lo
    compartieron con escritura. Comprueba que se pueda leer; el permiso de escritura lo confirma Google al subir."""
    try:
        repo = parse_repo(text)
        if is_own(repo):
            raise RepoError(f"{repo} es tuyo: tus repositorios ya se usan y se rastrean sin registrarlos.")
        if _remote_blobs(ee, repo) is None:
            raise RepoError(f"No puedo leer {repo}: acepta primero el enlace que te compartieron en el Code Editor.")
    except (ValueError, urllib.error.URLError) as exc:
        return {"error": str(exc)}
    entries = followed()
    entries[repo] = bool(write)
    _save_followed(entries)
    mode = "escritura" if write else "lectura"
    return {"status": "ok", "followed": repo, "write": bool(write), "repos": followed_repos(),
            "note": f"Modo {mode}: sus scripts y tools se nombran 'users/<u>/<repo>:<ruta>' y ya se rastrean."}


def unfollow_repo(text: str) -> dict[str, Any]:
    """Quita un repositorio compartido registrado y sus referencias del cerebro."""
    try:
        repo = parse_repo(text)
    except ValueError as exc:
        return {"error": str(exc)}
    entries = followed()
    if repo not in entries:
        return {"error": f"No tienes registrado {repo} (registrados: {', '.join(entries) or 'ninguno'})."}
    del entries[repo]
    _save_followed(entries)
    remember(lambda: _gee_brain().forget_repo(repo))
    return {"status": "ok", "unfollowed": repo, "repos": followed_repos()}


def owner() -> str:
    """`users/<usuario>` del usuario del Code Editor."""
    user = code_editor_user()
    if not user:
        raise RepoError(USER_HINT)
    return user


def clean_path(path: str) -> str:
    """Ruta dentro de un repositorio, sin extension como la guarda el Code Editor."""
    p = (path or "").strip().replace("\\", "/").strip("/")
    if not p:
        raise RepoError("indica la ruta del script")
    return _safe_rel(p.removesuffix(LEGACY_SUFFIX))


def _safe_rel(rel: str) -> str:
    """Ruta relativa dentro del repo, tal cual; RepoError si sale del repo o toca .git."""
    parts = (rel or "").strip().replace("\\", "/").strip("/").split("/")
    if not all(_SEG_RE.match(s) and s not in (".", "..") and not s.startswith(".git") for s in parts):
        raise RepoError("la ruta solo admite letras, digitos, '_', '-', '.' y '/'")
    return "/".join(parts)


# ------------------------------------------------------------------------------ lectura (Gitiles, sin clonar)

def _token(ee: Any) -> str:
    from google.auth.transport.requests import Request

    cred = ee.data.get_persistent_credentials()
    cred.refresh(Request())
    return cred.token


def _gitiles(ee: Any, url: str) -> str | None:
    """Respuesta de Gitiles (None si no existe)."""
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {_token(ee)}"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_S) as resp:  # HOST fijo de Google
            return resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise


def _gitiles_json(ee: Any, url: str) -> Any:
    text = _gitiles(ee, url)
    return None if text is None else json.loads(text.removeprefix(_GITILES_PREFIX))


def _remote_repos(ee: Any, user: str) -> list[str]:
    data = _gitiles_json(ee, f"{HOST}{user}/?format=JSON") or {}
    return sorted(v["name"] for v in data.values() if isinstance(v, dict) and v.get("name"))


def _remote_blobs(ee: Any, repo: str) -> dict[str, str] | None:
    """{ruta: id del contenido} de todos los archivos en un solo pedido (el id cambia solo si cambia el archivo).
    None si el repositorio no se puede leer; {} si esta vacio."""
    try:
        data = _gitiles_json(ee, f"{HOST}{repo}/+/HEAD/?format=JSON&recursive=1")
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return None
        raise
    if data is None:                            # 404: repositorio propio sin commits, o ajeno sin acceso
        return {} if is_own(repo) else None
    return {e["name"]: e.get("id", "") for e in data.get("entries", []) if e.get("type") == "blob"}


def _remote_tree(ee: Any, repo: str) -> list[str]:
    return sorted(_remote_blobs(ee, repo) or {})


def _remote_file(ee: Any, repo: str, rel: str) -> str | None:
    text = _gitiles(ee, f"{HOST}{repo}/+/HEAD/{urllib.parse.quote(rel, safe='/')}?format=TEXT")
    return None if text is None else base64.b64decode(text).decode("utf-8")


def list_repos(ee: Any) -> list[dict[str, Any]]:
    """Repositorios del usuario y los compartidos que registro: [{repo, name, tools, followed, write}] (tools = el de
    las tools de AtlasGeo-AI; followed = de otro usuario, nombrado completo; write = se puede guardar en el)."""
    tools = tools_repo()
    own = [{"repo": r, "name": r.rsplit("/", 1)[1], "tools": r == tools, "followed": False, "write": True}
           for r in _remote_repos(ee, owner())]
    return own + [{"repo": r, "name": r, "tools": False, "followed": True, "write": w} for r, w in followed().items()]


def is_own(repo: str) -> bool:
    return repo.startswith(owner() + "/")


def label(repo: str) -> str:
    """Como se nombra el repositorio en una referencia: el nombre corto si es tuyo, completo si lo sigues."""
    return repo.rsplit("/", 1)[1] if is_own(repo) else repo


def ref_of(repo: str, rel: str) -> str:
    """Referencia de un script: `<repo>/<ruta>` si es tuyo, `users/<u>/<repo>:<ruta>` si es de un repositorio seguido."""
    rel = rel.removesuffix(LEGACY_SUFFIX)
    return f"{repo.rsplit('/', 1)[1]}/{rel}" if is_own(repo) else f"{repo}:{rel}"


def resolve_ref(ee: Any, ref: str, allow_repo_only: bool = False) -> tuple[str, str]:
    """(repo, ruta) de `<repo>/<carpeta>/<nombre>` o `users/<u>/<repo>:<ruta>`."""
    text = (ref or "").strip().replace("\\", "/").strip("/")
    if allow_repo_only and _REPO_RE.match(text):     # repositorio completo (los seguidos se nombran asi)
        return text, ""
    if ":" in text:
        repo, _, rel = text.partition(":")
        repo = parse_repo(repo)
    else:
        name, _, rel = text.partition("/")
        names = {r["name"]: r["repo"] for r in list_repos(ee)}
        if name not in names:
            raise RepoError(f"'{name}' no es uno de tus repositorios del Code Editor ({', '.join(names) or 'ninguno'}): "
                            "indica el script como <repo>/<carpeta>/<nombre>.")
        repo = names[name]
    if not rel:
        if allow_repo_only:
            return repo, ""
        raise RepoError(f"Indica el script dentro de {repo}: <repo>/<carpeta>/<nombre>.")
    return repo, clean_path(rel)


def read_file(ee: Any, repo: str, rel: str) -> str | None:
    """Codigo de un archivo del repositorio (tal cual o con .js, como lo subia antes AtlasGeo). None si no esta."""
    rel = _safe_rel(rel)
    for candidate in (rel, rel + LEGACY_SUFFIX):
        code = _remote_file(ee, parse_repo(repo), candidate)
        if code is not None:
            return code
    return None


def browse(ee: Any, ref: str = "") -> dict[str, Any]:
    """Sin `ref`: tus repositorios. Con `<repo>` o `<repo>/<carpeta>`: sus scripts (a cualquier profundidad). Con un
    script: su codigo."""
    try:
        if not (ref or "").strip():
            repos = list_repos(ee)
            out = {"repos": repos, "tools_repo": tools_repo()}
            if not any(r["tools"] for r in repos):
                out["note"] = missing_tools_note()
            return out
        repo, rel = resolve_ref(ee, ref, allow_repo_only=True)
        files = _remote_tree(ee, repo)
        for candidate in (rel, rel + LEGACY_SUFFIX):
            if rel and candidate in files:
                return {"repo": repo, "path": candidate, "ref": ref_of(repo, candidate),
                        "code": _remote_file(ee, repo, candidate)}
        inside = [f for f in files if not rel or f.startswith(rel + "/")]
        if not rel:
            remember(lambda: _gee_brain().reconcile(label(repo), [ref_of(repo, f) for f in files],
                                                    tools=repo == tools_repo()))
        if rel and not inside:
            return {"error": f"no existe {rel} en {repo}"}
        return {"repo": repo, "folder": rel, "tools": repo == tools_repo(), "followed": not is_own(repo),
                "count": len(inside), "scripts": [{"path": f, "ref": ref_of(repo, f)} for f in inside]}
    except (RepoError, urllib.error.URLError) as exc:
        return {"error": str(exc)}


def missing_tools_note() -> str:
    return (f"No tienes el repositorio {TOOLS_REPO_NAME}: crealo en el Code Editor (Scripts > NEW > Repository, nombre "
            f"{TOOLS_REPO_NAME}) para guardar ahi las tools de AtlasGeo (Google no deja crearlo desde fuera).")


def all_scripts(ee: Any) -> dict[str, Any]:
    """Todos tus repositorios (y los que sigues), tambien los vacios, con sus scripts: `repos` en el orden del Code
    Editor y `scripts` [{ref, repo, path, tools, followed}] (para el arbol de la WebUI)."""
    try:
        repos, rows = list_repos(ee), []
        for r in repos:
            rows += [{"ref": ref_of(r["repo"], f), "repo": r["repo"], "path": f.removesuffix(LEGACY_SUFFIX),
                      "tools": r["tools"], "followed": r["followed"]} for f in _remote_tree(ee, r["repo"])]
    except (RepoError, urllib.error.URLError) as exc:
        return {"error": str(exc)}
    out = {"repos": repos, "scripts": rows, "count": len(rows), "tools_repo": tools_repo()}
    if not any(r["tools"] for r in repos):
        out["note"] = missing_tools_note()
    return out


# ------------------------------------------------------------------------------ referencias en el cerebro

def _gee_brain() -> Any:
    from atlasgeo_ai.tools import gee_brain

    return gee_brain


def remember(action: Callable[[], Any]) -> None:
    """Actualiza las referencias del cerebro. Es un indice: si falla, lo hecho en el repositorio ya quedo hecho."""
    try:
        action()
    except Exception as exc:  # noqa: BLE001
        _log.warning("no se pudo actualizar la referencia de GEE en el cerebro: %s", exc)


# ------------------------------------------------------------------------------ escritura (git)

def _env(ee: Any) -> dict[str, str]:
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader",
                "GIT_CONFIG_VALUE_0": f"Authorization: Bearer {_token(ee)}",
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


def _note(path: str, repo_hint: str = "", error: str | None = None) -> None:
    try:
        from atlasgeo_ai.tools import gee_exports

        gee_exports.note("script", path, repo_hint, error)
    except Exception:  # noqa: BLE001 - el registro nunca rompe la subida
        _log.debug("el registro nunca rompe la subida", exc_info=True)


def _commit(ee: Any, repo: str, changes: dict[str, str | None], message: str,
            must_not_exist: tuple[str, ...] = ()) -> dict[str, Any]:
    """Aplica en UN commit los cambios {ruta: codigo | None (borrar)}; solo sube lo que de verdad cambia."""
    env = _env(ee)
    with tempfile.TemporaryDirectory(prefix="atlasgeo_gee_repo_") as td:
        _git(env, "clone", "--depth", "1", HOST + repo, td)
        for rel in must_not_exist:
            if (Path(td) / rel).exists():
                raise RepoError(f"ya existe {rel} en {repo}: usa otro nombre (no se sobrescribe)")
        updated, deleted = [], []
        for rel, code in changes.items():
            f = Path(td) / _safe_rel(rel)
            if code is None:
                if f.is_file():
                    _git(env, "rm", "-q", "--", rel, cwd=td)
                    deleted.append(rel)
                continue
            if f.is_file() and f.read_text(encoding="utf-8") == code:
                continue
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(code, encoding="utf-8", newline="\n")
            _git(env, "add", "--", rel, cwd=td)
            updated.append(rel)
        if updated or deleted:
            _git(env, "-c", "user.name=AtlasGeo", "-c", "user.email=atlasgeo@localhost", "commit", "-q", "-m", message,
                 cwd=td)
            branch = _git(env, "rev-parse", "--abbrev-ref", "HEAD", cwd=td) or "master"
            _git(env, "push", "-q", "origin", f"HEAD:{branch}", cwd=td)
    return {"status": "ok", "repo": repo, "updated": updated, "deleted": deleted}


def _check_code(code: str) -> None:
    if not (code or "").strip():
        raise RepoError("el script esta vacio")
    if len(code.encode("utf-8")) > MAX_BYTES:
        raise RepoError("el script supera 512 KB")


def writable(repo: str) -> None:
    """Se escribe en los repositorios propios y en los compartidos registrados en modo escritura."""
    if is_own(repo):
        return
    mode = followed().get(repo)
    if mode is None:
        raise RepoError(f"{repo} no es tuyo ni esta registrado como compartido: registralo con su modo (Sistema > "
                        "Configuracion > Earth Engine) para usarlo.")
    if not mode:
        raise RepoError(f"{repo} te lo compartieron en modo lectura: solo lectura. Guarda en uno de tus repositorios o "
                        "en uno compartido con escritura.")


def check_destination(repo: str, rel: str, tool: bool) -> None:
    """El repositorio de tools solo guarda tools (en <grupo>/<nombre>); un analisis va a los demas repositorios."""
    writable(repo)
    is_tools = repo == tools_repo()
    if is_tools and not tool:
        raise RepoError(f"{repo} es el repositorio de tools de AtlasGeo-AI: ahi solo van tools reutilizables. Guarda el "
                        "analisis en otro de tus repositorios (<repo>/<carpeta>/<nombre>).")
    if tool and not is_tools:
        raise RepoError(f"Una tool va en el repositorio de tools de AtlasGeo-AI ({tools_repo() or 'sin configurar'}).")
    if tool and len(rel.split("/")) != 2:
        raise RepoError("Una tool va en un grupo de primer nivel: <grupo>/<nombre> (p. ej. preproceso/nubes).")


def push_script(ee: Any, ref: str, code: str, overwrite: bool = False, tool: bool = False) -> dict[str, Any]:
    """Guarda UN script en `<repo>/<carpeta>/<nombre>` (la carpeta se crea si no existe). No sobrescribe salvo
    overwrite; en el repositorio de tools solo con tool=True."""
    try:
        _check_code(code)
        repo, rel = resolve_ref(ee, ref)
        check_destination(repo, rel, tool)
        out = _commit(ee, repo, {rel: code}, f"AtlasGeo: {rel}", () if overwrite else (rel,))
    except Exception as exc:  # noqa: BLE001
        _note(ref, error=str(exc))
        return {"error": str(exc)}
    _note(rel, repo_hint=repo)
    remember(lambda: _gee_brain().register(ref_of(repo, rel), code, tool=tool, repo=repo))
    out = {**out, "pushed": rel, "ref": ref_of(repo, rel), "note": "Recarga la pestaña Scripts del Code Editor para verlo."}
    notice = _gee_brain().description_notice(code)
    return {**out, "aviso_descripcion": notice} if notice else out


def move_script(ee: Any, source: str, target: str, overwrite: bool = False, tool: bool = False) -> dict[str, Any]:
    """Mueve o renombra un script (tambien a otro repositorio o carpeta nueva)."""
    try:
        src_repo, src_rel = resolve_ref(ee, source)
        writable(src_repo)
        dst_repo, dst_rel = resolve_ref(ee, target)
        check_destination(dst_repo, dst_rel, tool)
        present = next((c for c in (src_rel, src_rel + LEGACY_SUFFIX) if c in _remote_tree(ee, src_repo)), None)
        if present is None:
            raise RepoError(f"no existe {src_rel} en {src_repo}")
        code = _remote_file(ee, src_repo, present)
        guard = () if overwrite else (dst_rel,)
        if src_repo == dst_repo:
            out = _commit(ee, src_repo, {dst_rel: code, present: None}, f"AtlasGeo: mover {present} a {dst_rel}", guard)
        else:
            _commit(ee, dst_repo, {dst_rel: code}, f"AtlasGeo: {dst_rel} (desde {src_repo})", guard)
            out = _commit(ee, src_repo, {present: None}, f"AtlasGeo: {present} movido a {dst_repo}")
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    remember(lambda: _gee_brain().forget(ref_of(src_repo, src_rel)))
    remember(lambda: _gee_brain().register(ref_of(dst_repo, dst_rel), code, tool=tool, repo=dst_repo))
    return {"status": "ok", "moved": ref_of(src_repo, src_rel), "to": ref_of(dst_repo, dst_rel),
            "deleted": out.get("deleted", [])}


def delete_script(ee: Any, ref: str) -> dict[str, Any]:
    """Borra UN script del repositorio (queda en el historial git)."""
    try:
        repo, rel = resolve_ref(ee, ref)
        writable(repo)
        present = next((c for c in (rel, rel + LEGACY_SUFFIX) if c in _remote_tree(ee, repo)), None)
        if present is None:
            raise RepoError(f"no existe {rel} en {repo}")
        _commit(ee, repo, {present: None}, f"AtlasGeo: borrar {present}")
    except Exception as exc:  # noqa: BLE001
        return {"error": str(exc)}
    remember(lambda: _gee_brain().forget(ref_of(repo, rel)))
    return {"status": "ok", "deleted": ref_of(repo, rel), "note": "Sigue en el historial git del repositorio."}


def push_files(ee: Any, files: dict[str, str], repo: str, message: str,
               delete: tuple[str, ...] = ()) -> dict[str, Any]:
    """Escribe varios archivos (y borra `delete`) en UN commit, para lo que AtlasGeo mantiene (sus tools)."""
    try:
        out = _commit(ee, parse_repo(repo), {**dict.fromkeys(delete), **files}, message)
    except Exception as exc:  # noqa: BLE001
        _note(message, repo_hint=repo, error=str(exc))
        return {"error": str(exc)}
    if out["updated"] or out["deleted"]:
        _note(message, repo_hint=repo)
    return out
