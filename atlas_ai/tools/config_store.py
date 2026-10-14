# ==============================================================================
# SCRIPT_ID: cli_config_store
# DESCRIPTION: Configuracion central de AtlasAI (Fases 4 y 5). Lee/escribe
#   atlas_config.json en la raiz del repo: MCPs instalados, skills y la
#   lista de MCPs activos para el gateway. Todo determinista, SIN llamadas al LLM.
# INPUTS: {"logger": "Logger opcional"}
# OUTPUTS: {"AtlasConfig": "load/save/registry de mcps, skills"}
# DEPENDENCIES: [python-dotenv, pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import copy
import functools
import json
import logging
import os
import re
import shutil
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

# Renombrado para evitar colision con gateway.config
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

from atlas_ai.paths import atlas_config_path, repo_root, user_home, workspace_dir

REPO_ROOT = repo_root()
if load_dotenv is not None:
    # .env del repo (desarrollo) y .env del perfil del usuario (distribuido,
    # Cargar .env: prioridad perfil (~/.atlasai/.env) > CWD (.env) > REPO (.env)
    load_dotenv(REPO_ROOT / ".env")
    if Path.cwd().resolve() != REPO_ROOT.resolve():
        load_dotenv(Path.cwd() / ".env", override=True)
    load_dotenv(user_home() / ".env", override=True)

CONFIG_PATH = atlas_config_path()
# Defaults de una conexion PostGIS (unica fuente: resources/console/CLI los reutilizan).
PG_DEFAULT_HOST = "localhost"
PG_DEFAULT_PORT = 5432
PG_DEFAULT_USER = "postgres"
PG_DEFAULT_DBNAME = "postgis_db"

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "mcps": {},
    "skills": {},
    "obsidian": {"url": "", "token": ""},
    "use_mcps": [],
    "spatial_dbs": {},
    "postgis_conns": {},
    "mcp_connections": {},
    "supabase_mcp": {},
    "brains": {"base": "", "learning": "", "mode": "development"},
    "mod_spatialite": "",
}


# Registro de workspaces: vive en ~/.atlasai/workspace/workspaces.json (NO en
# atlas_config.json). atlas_config.json guarda SOLO configuración del sistema.
#
# La ruta se calcula de forma PEREZOSA (`workspaces_path()`): no se fija al importar, asi
# un cambio de HOME/perfil (tests, ATLASAI_HOME) se respeta. `WORKSPACES_PATH` queda como
# override opcional (None = usar la ruta del perfil); los tests pueden asignarlo.
WORKSPACES_PATH: Path | None = None


def workspaces_path() -> Path:
    """Ruta efectiva del registro de workspaces (override o ~/.atlasai/workspace/workspaces.json)."""
    return Path(WORKSPACES_PATH) if WORKSPACES_PATH else workspace_dir() / "workspaces.json"


# --------------------------------------------------------------------------
# Persistencia segura: escritura atomica + lock entre procesos + JSON corrupto
# --------------------------------------------------------------------------
_log = logging.getLogger("atlas_ai.config_store")


class ConfigCorruptError(RuntimeError):
    """El archivo de configuracion no es JSON valido. Se conservo una copia
    `.corrupt-<ts>`; NO se sobrescribe con valores por defecto.

    Atributos: `path` (archivo afectado) y `backup` (copia `<archivo>.corrupt-<ts>` o "").
    `user_message()` da un texto util para la WebUI/CLI (503 en lugar de 500)."""

    def __init__(self, message: str, path: Path | str | None = None, backup: Path | str | None = None) -> None:
        super().__init__(message)
        self.path = str(path) if path else ""
        self.backup = str(backup) if backup else ""

    def user_message(self) -> str:
        if self.backup:
            return f"config corrupta ({self.path}), respaldo en {self.backup}"
        return f"config corrupta ({self.path}): {self.args[0] if self.args else 'no se pudo leer'}"


_THREAD_LOCKS: dict[str, threading.RLock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_LOCK_DEPTH: dict[str, int] = {}


def _lock_path_for(path: Path) -> Path:
    return path.with_name(path.name + ".lock")


def _os_lock(fh, unlock: bool = False) -> None:
    fh.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK if unlock else msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fh.fileno(), fcntl.LOCK_UN if unlock else (fcntl.LOCK_EX | fcntl.LOCK_NB))


@contextmanager
def file_lock(path: Path | str, timeout: float = 15.0) -> Iterator[None]:
    """Lock exclusivo y reentrante sobre `path` (hilos + procesos), via archivo
    `<path>.lock`. Sin dependencias: msvcrt en Windows, fcntl en POSIX."""
    key = str(Path(path))
    with _THREAD_LOCKS_GUARD:
        tlock = _THREAD_LOCKS.setdefault(key, threading.RLock())
    with tlock:
        depth = _LOCK_DEPTH.get(key, 0)
        if depth > 0:  # reentrante: ya tenemos el lock de proceso
            _LOCK_DEPTH[key] = depth + 1
            try:
                yield
            finally:
                _LOCK_DEPTH[key] -= 1
            return
        lp = _lock_path_for(Path(path))
        lp.parent.mkdir(parents=True, exist_ok=True)
        fh = open(lp, "a+b")
        try:
            deadline = time.monotonic() + timeout
            while True:
                try:
                    _os_lock(fh)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError(f"No se pudo bloquear {lp} (otro proceso lo usa)")
                    time.sleep(0.05)
            _LOCK_DEPTH[key] = 1
            try:
                yield
            finally:
                _LOCK_DEPTH[key] = 0
                try:
                    _os_lock(fh, unlock=True)
                except OSError:
                    pass
        finally:
            fh.close()


def restrict_to_owner(path: Path | str) -> bool:
    """Deja el archivo legible/escribible solo por el usuario actual (best-effort).

    POSIX: ``chmod 0600``. Windows: ``icacls /inheritance:r`` + permiso solo para el
    usuario (los secretos de la config, como contraseñas de PostGIS o el token de
    Obsidian, no deben heredar los permisos amplios de la carpeta). Devuelve True si
    se aplicó; nunca lanza.
    """
    path = Path(path)
    try:
        if os.name != "nt":
            os.chmod(path, 0o600)
            return True
        import getpass
        import subprocess

        user = os.environ.get("USERNAME") or getpass.getuser()
        domain = os.environ.get("USERDOMAIN", "")
        who = f"{domain}\\{user}" if domain else user
        proc = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", f"{who}:(F)"],
            capture_output=True, text=True, timeout=15,
        )
        return proc.returncode == 0
    except Exception:  # noqa: BLE001 - endurecer permisos nunca debe impedir guardar
        return False


def atomic_write_text(
    path: Path | str,
    text: str,
    encoding: str = "utf-8",
    newline: str | None = None,
    private: bool = False,
) -> None:
    """Escribe a `<path>.<pid>.tmp` y reemplaza con os.replace (todo o nada).

    ``private=True`` restringe el archivo al usuario actual ANTES del reemplazo
    (los permisos viajan con el archivo; el destino nunca queda legible por otros).
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding=encoding, newline=newline) as fh:
            fh.write(text)
            fh.flush()
            try:
                os.fsync(fh.fileno())
            except OSError:
                pass
        if private:
            restrict_to_owner(tmp)
        last: Exception | None = None
        for _ in range(20):  # en Windows el destino puede estar abierto un instante
            try:
                os.replace(tmp, path)
                return
            except PermissionError as exc:
                last = exc
                time.sleep(0.05)
        raise last  # type: ignore[misc]
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def quarantine_corrupt(path: Path) -> Path:
    """Renombra `path` a `<path>.corrupt-<ts>` y devuelve la nueva ruta."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = path.with_name(f"{path.name}.corrupt-{stamp}")
    n = 1
    while dest.exists():
        dest = path.with_name(f"{path.name}.corrupt-{stamp}-{n}")
        n += 1
    os.replace(path, dest)
    return dest


def read_json_or_quarantine(path: Path) -> Any:
    """Lee JSON. Si esta corrupto lo aparta (.corrupt-<ts>) y lanza ConfigCorruptError."""
    text = path.read_text(encoding="utf-8")  # OSError se propaga: no es corrupcion
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        dest = None
        try:
            dest = quarantine_corrupt(path)
            where = f"copia en {dest}"
        except OSError:
            where = "no se pudo apartar el archivo"
        _log.error("JSON corrupto en %s (%s): %s", path, exc, where)
        raise ConfigCorruptError(
            f"Configuracion corrupta: {path} ({exc}); {where}. No se sobrescribio con valores por defecto.",
            path=path, backup=dest,
        ) from exc


def _locked_by(path_getter):
    """Decorador: ejecuta el metodo completo (leer-modificar-escribir) bajo lock."""

    def deco(fn):
        @functools.wraps(fn)
        def wrapper(self, *a, **kw):
            with file_lock(path_getter(self)):
                return fn(self, *a, **kw)

        return wrapper

    return deco


_cfg_locked = _locked_by(lambda self: self.path)
_ws_locked = _locked_by(lambda self: workspaces_path())



def _workspaces_file() -> dict[str, Any]:
    reg = workspaces_path()
    if reg.exists():
        # JSON corrupto -> se aparta y lanza ConfigCorruptError (nunca devuelve
        # vacio: el siguiente save lo sobrescribiria). OSError tambien se propaga.
        data = read_json_or_quarantine(reg)
        if isinstance(data, dict) and "workspaces" in data:
            data["workspaces"] = dict(data["workspaces"])
            return data
    return {"workspaces": {}}


def _save_workspaces_file(data: dict[str, Any]) -> str:
    data["workspaces"] = dict(data.get("workspaces", {}))
    reg = workspaces_path()
    atomic_write_text(reg, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return str(reg)


def _migrate_workspaces_from_config() -> dict[str, Any]:
    """Migra worspaces que aún vivan en atlas_config.json al registro nuevo."""
    cfg_path = atlas_config_path()
    if not cfg_path.exists():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    legacy = data.get("workspaces") if isinstance(data, dict) else None
    if not isinstance(legacy, dict) or not legacy:
        return {}
    reg = _workspaces_file()
    for name, entry in legacy.items():
        reg["workspaces"][name] = entry
    _save_workspaces_file(reg)
    data.pop("workspaces", None)
    try:
        with file_lock(cfg_path):
            atomic_write_text(cfg_path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    except OSError:
        pass
    return reg["workspaces"]


def _has_secrets(data: dict[str, Any]) -> bool:
    obs = data.get("obsidian") or {}
    if isinstance(obs, dict) and obs.get("token"):
        return True
    for entry in (data.get("postgis_conns") or {}).values():
        if isinstance(entry, dict) and entry.get("password"):
            return True
    # Conexiones MCP remotas pegadas por el usuario: pueden llevar tokens (headers/env/URL).
    if data.get("mcp_connections"):
        return True
    sb = data.get("supabase_mcp") or {}
    if isinstance(sb, dict) and sb.get("token"):
        return True
    return False


_SECRET_KEY_RE = re.compile(r"token|key|secret|passw|auth|bearer|credential", re.IGNORECASE)


def mask_mcp_entry(entry: Any) -> Any:
    """Copia de una entrada MCP sin secretos: valores de headers/env y parametros sensibles de la URL -> '***'."""
    if isinstance(entry, list):
        return [mask_mcp_entry(x) for x in entry]
    if not isinstance(entry, dict):
        return entry
    out: dict[str, Any] = {}
    for k, v in entry.items():
        if k in ("headers", "env", "environment") and isinstance(v, dict):
            out[k] = {hk: "***" for hk in v}
        elif k in ("url", "httpUrl", "serverUrl") and isinstance(v, str):
            out[k] = _mask_url(v)
        elif isinstance(v, (dict, list)):
            out[k] = mask_mcp_entry(v)
        else:
            out[k] = v
    return out


def _mask_url(url: str) -> str:
    from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

    try:
        parts = urlsplit(url)
        q = [(k, "***" if _SECRET_KEY_RE.search(k) else v) for k, v in parse_qsl(parts.query, keep_blank_values=True)]
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(q, safe="*"), parts.fragment))
    except ValueError:
        return url


def resolve_postgis_password(entry: dict[str, Any]) -> str:
    """Contraseña efectiva de una conexión PostGIS.

    Si la entrada trae ``password_env`` (nombre de una variable de entorno) se usa
    su valor y NO se guarda nada en claro en el archivo; si no, el ``password``
    guardado (formato histórico, sin cambios).
    """
    env_name = str(entry.get("password_env") or "").strip()
    if env_name:
        return os.environ.get(env_name, "")
    return str(entry.get("password") or "")


class AtlasConfig:
    """Gestor del atlas_config.json (persistencia + helpers por dominio)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else CONFIG_PATH
        self._load_failed = False

    # ------------------------------------------------------- Persistencia

    def load(self) -> dict[str, Any]:
        # deepcopy: DEFAULT_CONFIG tiene dicts/listas anidados; una copia superficial los
        # compartiría entre cargas y cada register_*/set_* mutaría el default global.
        if not self.path.exists():
            return copy.deepcopy(DEFAULT_CONFIG)
        try:
            data = read_json_or_quarantine(self.path)
        except (ConfigCorruptError, OSError):
            # Nunca devolver defaults: el siguiente save() borraria MCPs/BDs/conexiones.
            self._load_failed = True
            raise
        if not isinstance(data, dict):
            self._load_failed = True
            raise ConfigCorruptError(f"Configuracion invalida (se esperaba un objeto JSON): {self.path}", path=self.path)
        self._load_failed = False
        merged = copy.deepcopy(DEFAULT_CONFIG)
        merged.update(data)
        for key in ("mcps", "skills"):
            merged.setdefault(key, {})
        merged.setdefault("obsidian", {"url": "", "token": ""})
        merged.setdefault("use_mcps", [])
        merged.setdefault("spatial_dbs", {})
        merged.setdefault("postgis_conns", {})
        merged.setdefault("mcp_connections", {})
        merged.setdefault("supabase_mcp", {})
        merged.setdefault("brains", {"base": "", "learning": "", "mode": "development"})
        merged.setdefault("mod_spatialite", "")
        return merged

    def save(self, data: dict[str, Any]) -> str:
        if self._load_failed:
            raise ConfigCorruptError(
                f"Se rechaza guardar {self.path}: la lectura previa fallo (evita borrar la configuracion).",
                path=self.path,
            )
        data["version"] = int(data.get("version", 1))
        # Con secretos en claro (contraseñas PostGIS / token Obsidian) el archivo se
        # restringe al usuario; en Windows icacls cuesta ~30 ms, por eso solo entonces.
        private = _has_secrets(data)
        with file_lock(self.path):
            atomic_write_text(
                self.path, json.dumps(data, indent=2, ensure_ascii=False) + "\n", private=private
            )
        return str(self.path)

    @_cfg_locked
    def reset(self) -> None:
        self._load_failed = False
        if self.path.exists():
            self.path.unlink()

    # ------------------------------------------------------------------ MCPs

    def list_mcps(self) -> dict[str, dict[str, Any]]:
        return self.load()["mcps"]

    @_cfg_locked
    def set_mcp(self, name: str, entry: dict[str, Any]) -> str:
        data = self.load()
        data["mcps"][name] = entry
        return self.save(data)

    @_cfg_locked
    def remove_mcp(self, name: str) -> bool:
        data = self.load()
        if name in data["mcps"]:
            del data["mcps"][name]
            self.save(data)
            return True
        return False

    def register_mcp(
        self,
        name: str,
        *,
        source: str,
        path: str,
        entry: str = "main.py",
        active: bool = True,
    ) -> str:
        return self.set_mcp(
            name,
            {"source": source, "path": str(path), "entry": entry, "active": bool(active)},
        )

    @_cfg_locked
    def unregister_mcp(self, name: str) -> bool:
        data = self.load()
        if name not in data["mcps"]:
            return False
        del data["mcps"][name]
        data["use_mcps"] = [m for m in data.get("use_mcps", []) if m != name]
        self.save(data)
        return True

    @_cfg_locked
    def set_mcp_active(self, name: str, active: bool) -> bool:
        data = self.load()
        if name not in data["mcps"]:
            return False
        data["mcps"][name]["active"] = bool(active)
        self.save(data)
        return True

    # ---------------------------------------------------------------- Skills

    def list_skills(self) -> dict[str, dict[str, Any]]:
        return self.load()["skills"]

    @_cfg_locked
    def set_skill(self, name: str, entry: dict[str, Any]) -> str:
        data = self.load()
        data["skills"][name] = entry
        return self.save(data)

    def register_skill(self, name: str, *, path: str, active: bool = True, source: str = "") -> str:
        return self.set_skill(
            name, {"path": str(path), "active": bool(active), "source": str(source)}
        )

    def unregister_skill(self, name: str) -> bool:
        return self.remove_skill(name)

    @_cfg_locked
    def remove_skill(self, name: str) -> bool:
        data = self.load()
        if name in data["skills"]:
            del data["skills"][name]
            self.save(data)
            return True
        return False

    # -------------------------------------------------------------- use_mcps

    def get_use_mcps(self) -> list[str]:
        return list(self.load().get("use_mcps", []))

    @_cfg_locked
    def set_use_mcps(self, names: list[str]) -> str:
        data = self.load()
        data["use_mcps"] = names
        return self.save(data)

    # -------------------------------------------------------- Obsidian

    def get_obsidian(self) -> dict[str, str]:
        data = self.load()
        obs = data["obsidian"]
        token_env = str(obs.get("token_env") or "").strip()
        return {
            "url": obs.get("url", ""),
            "token": os.environ.get(token_env, "") if token_env else obs.get("token", ""),
        }

    def get_obsidian_public(self) -> dict[str, Any]:
        """Vista sin secreto (para UI/API): URL y si hay token, nunca el token."""
        data = self.load()
        obs = data["obsidian"]
        return {"url": obs.get("url", ""),
                "token_set": bool(obs.get("token") or obs.get("token_env")),
                "token_env": obs.get("token_env", "")}

    @_cfg_locked
    def set_obsidian(self, url: str = "", token: str = "") -> str:
        data = self.load()
        if url:
            data["obsidian"]["url"] = url
        if token:
            data["obsidian"]["token"] = token
        # Limpiar clave legacy si existe
        data["obsidian"].pop("vault_path", None)
        return self.save(data)

    # ------------------------------------------------------ Spatial DBs

    def list_spatial_dbs(self) -> dict[str, dict[str, Any]]:
        return self.load()["spatial_dbs"]

    @_cfg_locked
    def add_spatial_db(self, name: str, *, path: str) -> str:
        data = self.load()
        data["spatial_dbs"][name] = {"path": str(Path(path).resolve())}
        return self.save(data)

    @_cfg_locked
    def remove_spatial_db(self, name: str) -> bool:
        data = self.load()
        if name in data["spatial_dbs"]:
            del data["spatial_dbs"][name]
            self.save(data)
            return True
        return False

    # --------------------------------------------------- PostGIS conns

    def list_postgis_conns(self) -> dict[str, dict[str, Any]]:
        """Conexiones TAL CUAL se guardaron (incluye ``password``): uso interno del
        gateway. Para UI/API/logs usar ``list_postgis_conns_public``."""
        return self.load()["postgis_conns"]

    def list_postgis_conns_public(self) -> dict[str, dict[str, Any]]:
        """Conexiones SIN secretos: ``password`` desaparece y se informa ``password_set``."""
        out: dict[str, dict[str, Any]] = {}
        for name, entry in self.load()["postgis_conns"].items():
            pub = {k: v for k, v in entry.items() if k != "password"}
            pub["password_set"] = bool(entry.get("password") or entry.get("password_env"))
            out[name] = pub
        return out

    # ------------------------------------------------- Supabase MCP a traves de Atlas (token + proyecto)

    def get_supabase_mcp(self) -> dict[str, Any]:
        """Config TAL CUAL (incluye el token resuelto de token_env): solo uso interno del gateway/CLI."""
        sb = dict(self.load().get("supabase_mcp") or {})
        env_name = str(sb.get("token_env") or "").strip()
        token = os.environ.get(env_name, "") if env_name else str(sb.get("token") or "")
        return {
            "token": token.strip(),
            "project_ref": str(sb.get("project_ref") or "").strip(),
            "allow_write": bool(sb.get("allow_write", False)),
            "features": list(sb.get("features") or []),
        }

    def get_supabase_mcp_public(self) -> dict[str, Any]:
        """Para UI/API/logs: nunca el token, solo si hay uno."""
        sb = self.load().get("supabase_mcp") or {}
        ready = bool((sb.get("token") or sb.get("token_env")) and sb.get("project_ref"))
        return {
            "token_set": bool(sb.get("token") or sb.get("token_env")),
            "token_env": str(sb.get("token_env") or ""),
            "project_ref": str(sb.get("project_ref") or ""),
            "allow_write": bool(sb.get("allow_write", False)),
            "features": list(sb.get("features") or []),
            "ready": ready,
        }

    @_cfg_locked
    def set_supabase_mcp(
        self,
        *,
        token: str | None = None,
        token_env: str | None = None,
        project_ref: str | None = None,
        allow_write: bool | None = None,
        features: list[str] | None = None,
    ) -> str:
        """Actualiza SOLO los campos dados (token=None conserva el guardado; token='' lo borra)."""
        data = self.load()
        cur = dict(data.get("supabase_mcp") or {})
        if token is not None:
            cur["token"] = token.strip()
            if token.strip():
                cur.pop("token_env", None)
        if token_env is not None:
            if token_env.strip():
                cur["token_env"] = token_env.strip()
                cur["token"] = ""
            else:
                cur.pop("token_env", None)
        if project_ref is not None:
            cur["project_ref"] = project_ref.strip()
        if allow_write is not None:
            cur["allow_write"] = bool(allow_write)
        if features is not None:
            cur["features"] = [f.strip().lower() for f in features if f.strip()]
        data["supabase_mcp"] = cur
        return self.save(data)

    @_cfg_locked
    def clear_supabase_mcp(self) -> bool:
        data = self.load()
        had = bool(data.get("supabase_mcp"))
        data["supabase_mcp"] = {}
        self.save(data)
        return had

    # ------------------------------------------------- conexiones MCP remotas (p. ej. Supabase)

    def list_mcp_connections(self) -> dict[str, dict[str, Any]]:
        """Conexiones TAL CUAL se guardaron (pueden llevar tokens): solo uso interno del gateway/CLI."""
        return self.load()["mcp_connections"]

    def list_mcp_connections_public(self) -> dict[str, dict[str, Any]]:
        """Para UI/API/logs: secretos enmascarados. {nombre: {clientes: {cliente: entrada_sin_secretos}}}."""
        out: dict[str, dict[str, Any]] = {}
        for name, conn in self.load()["mcp_connections"].items():
            clients = conn.get("clients") if isinstance(conn, dict) else {}
            out[name] = {"clients": {
                c: {"entry": mask_mcp_entry((v or {}).get("entry")), "path": (v or {}).get("path", ""),
                    "updated": (v or {}).get("updated", "")}
                for c, v in (clients or {}).items()
            }}
        return out

    @_cfg_locked
    def set_mcp_connection(self, name: str, client: str, entry: dict[str, Any], path: str = "") -> str:
        from datetime import datetime, timezone

        data = self.load()
        conn = data["mcp_connections"].setdefault(name, {"clients": {}})
        conn.setdefault("clients", {})[client] = {
            "entry": entry, "path": path,
            "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        return self.save(data)

    @_cfg_locked
    def remove_mcp_connection(self, name: str, client: str | None = None) -> bool:
        data = self.load()
        conn = data["mcp_connections"].get(name)
        if not conn:
            return False
        if client:
            if client not in (conn.get("clients") or {}):
                return False
            del conn["clients"][client]
            if not conn["clients"]:
                del data["mcp_connections"][name]
        else:
            del data["mcp_connections"][name]
        self.save(data)
        return True

    @_cfg_locked
    def add_postgis_conn(
        self,
        name: str,
        *,
        host: str = PG_DEFAULT_HOST,
        port: int = PG_DEFAULT_PORT,
        user: str = PG_DEFAULT_USER,
        password: str = "",
        dbname: str = PG_DEFAULT_DBNAME,
        password_env: str = "",
    ) -> str:
        data = self.load()
        entry = {
            "host": host or PG_DEFAULT_HOST,
            "port": int(port or PG_DEFAULT_PORT),
            "user": user or PG_DEFAULT_USER,
            "password": password or "",
            "dbname": dbname or PG_DEFAULT_DBNAME,
        }
        if password_env:
            # Referencia a variable de entorno: no se persiste el secreto en claro.
            entry["password"] = ""
            entry["password_env"] = password_env.strip()
        data["postgis_conns"][name] = entry
        return self.save(data)

    @_cfg_locked
    def remove_postgis_conn(self, name: str) -> bool:
        data = self.load()
        if name in data["postgis_conns"]:
            del data["postgis_conns"][name]
            self.save(data)
            return True
        return False

    # ---------------------------------------------------- mod_spatialite

    def get_mod_spatialite(self) -> str:
        return str(self.load().get("mod_spatialite", "") or "")

    @_cfg_locked
    def set_mod_spatialite(self, path: str) -> str:
        data = self.load()
        data["mod_spatialite"] = str(Path(path).resolve()) if path else ""
        return self.save(data)

    # ------------------------------------------------------ Workspaces

    @_ws_locked
    def list_workspaces(self) -> dict[str, dict[str, Any]]:
        # Siempre migra legacy (merge) para que atlas_config.json quede limpio.
        _migrate_workspaces_from_config()
        data = _workspaces_file()
        active_raw = data.get("active", [])
        if isinstance(active_raw, str):  # migración de la versión single
            active_raw = [active_raw] if active_raw else []
        active = set(active_raw)
        ws = dict(data["workspaces"])
        for name in ws:
            ws[name]["active"] = (name in active)
        return ws

    @_ws_locked
    def register_workspace(self, name: str, *, path: str, slug: str, counts: dict[str, int],
                           scanned_at: str = "", origen: str = "", **extra: Any) -> str:
        reg = _workspaces_file()
        entry = dict(reg["workspaces"].get(name) or {})        # conserva campos extra (zona UTM...)
        entry.update({
            "path": str(path),
            "slug": slug,
            "counts": counts,
            "scanned_at": scanned_at,
            "origen": origen,
        })
        entry.update({k: v for k, v in extra.items() if v not in (None, "")})
        reg["workspaces"][name] = entry
        path_saved = _save_workspaces_file(reg)
        # atlas_config.json ya no guarda workspaces: la config se mantiene limpia.
        return path_saved

    @_ws_locked
    def update_workspace_fields(self, name: str, **fields: Any) -> bool:
        """Actualiza campos sueltos de la ficha de un workspace; un valor vacio lo quita."""
        reg = _workspaces_file()
        if name not in reg["workspaces"]:
            return False
        for k, v in fields.items():
            if v in (None, ""):
                reg["workspaces"][name].pop(k, None)
            else:
                reg["workspaces"][name][k] = v
        _save_workspaces_file(reg)
        return True

    @_ws_locked
    def update_workspace_counts(self, name: str, counts: dict[str, int], scanned_at: str) -> bool:
        reg = _workspaces_file()
        if name not in reg["workspaces"]:
            return False
        reg["workspaces"][name]["counts"] = counts
        reg["workspaces"][name]["scanned_at"] = scanned_at
        _save_workspaces_file(reg)
        return True

    @_ws_locked
    def unregister_workspace(self, name: str) -> bool:
        reg = _workspaces_file()
        if name in reg["workspaces"]:
            del reg["workspaces"][name]
            active = [a for a in reg.get("active", []) if a != name]
            if active != reg.get("active", []):
                reg["active"] = active
            _save_workspaces_file(reg)
            return True
        return False

    def get_active_workspaces(self) -> list[str]:
        """Workspaces ACTIVOS (varios): foco de trabajo global para el LLM."""
        reg = _workspaces_file()
        active = reg.get("active", [])
        if isinstance(active, str):  # migración de la versión single
            active = [active] if active else []
        return [a for a in active if a in reg.get("workspaces", {})]

    @_ws_locked
    def set_active_workspaces(self, names: list[str]) -> dict[str, Any]:
        """Define la lista de workspaces activos. Devuelve los que no existen."""
        reg = _workspaces_file()
        names = list(dict.fromkeys(str(n) for n in names))  # únicos, en orden
        missing = [n for n in names if n not in reg.get("workspaces", {})]
        if missing:
            return {"ok": False, "missing": missing}
        reg["active"] = names
        _save_workspaces_file(reg)
        return {"ok": True, "active": names}

    def get_active_workspace(self) -> str:
        """Compat: primer workspace activo ('' si no hay ninguno)."""
        return self.get_active_workspaces()[:1][0] if self.get_active_workspaces() else ""

    def set_active_workspace(self, name: str) -> bool:
        """Compat (modo single): activa solo `name` (vacío desactiva todos)."""
        return bool(self.set_active_workspaces([name] if name else [])["ok"])

    @_ws_locked
    def rename_workspace(self, old: str, new: str) -> bool:
        """Renombra un workspace en el registro único (actualiza la clave y la
        lista de activos). Devuelve False si no existe o el nuevo ya está en uso."""
        reg = _workspaces_file()
        if old not in reg["workspaces"]:
            return False
        if new != old and new in reg["workspaces"]:
            return False
        reg["workspaces"][new] = reg["workspaces"].pop(old)
        active = reg.get("active", [])
        if isinstance(active, str):
            active = [active] if active else []
        if old in active:
            reg["active"] = [new if a == old else a for a in active]
        _save_workspaces_file(reg)
        return True

    # ------------------------------------------------- Renombrar / editar

    @_cfg_locked
    def rename_mcp(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["mcps"]:
            return False
        if new != old and new in data["mcps"]:
            return False
        data["mcps"][new] = data["mcps"].pop(old)
        data["use_mcps"] = [new if m == old else m for m in data["use_mcps"]]
        self.save(data)
        return True

    @_cfg_locked
    def set_mcp_entry(self, name: str, entry: str) -> bool:
        data = self.load()
        if name not in data["mcps"]:
            return False
        data["mcps"][name]["entry"] = entry
        self.save(data)
        return True

    @_cfg_locked
    def rename_skill(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["skills"]:
            return False
        if new != old and new in data["skills"]:
            return False
        data["skills"][new] = data["skills"].pop(old)
        self.save(data)
        return True

    @_cfg_locked
    def set_skill_active(self, name: str, active: bool) -> bool:
        data = self.load()
        if name not in data["skills"]:
            return False
        data["skills"][name]["active"] = bool(active)
        self.save(data)
        return True

    @_cfg_locked
    def rename_spatial_db(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["spatial_dbs"]:
            return False
        if new != old and new in data["spatial_dbs"]:
            return False
        data["spatial_dbs"][new] = data["spatial_dbs"].pop(old)
        self.save(data)
        return True

    @_cfg_locked
    def set_spatial_db_path(self, name: str, path: str) -> bool:
        data = self.load()
        if name not in data["spatial_dbs"]:
            return False
        data["spatial_dbs"][name]["path"] = str(Path(path).resolve())
        self.save(data)
        return True

    @_cfg_locked
    def rename_postgis_conn(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["postgis_conns"]:
            return False
        if new != old and new in data["postgis_conns"]:
            return False
        data["postgis_conns"][new] = data["postgis_conns"].pop(old)
        self.save(data)
        return True

    @_cfg_locked
    def update_postgis_conn(
        self,
        name: str,
        *,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        password: str | None = None,
        dbname: str | None = None,
        password_env: str | None = None,
    ) -> bool:
        data = self.load()
        if name not in data["postgis_conns"]:
            return False
        cur = data["postgis_conns"][name]
        if host is not None:
            cur["host"] = host or PG_DEFAULT_HOST
        if port is not None:
            cur["port"] = int(port or PG_DEFAULT_PORT)
        if user is not None:
            cur["user"] = user or PG_DEFAULT_USER
        if password is not None:
            cur["password"] = password or ""
            if password:
                cur.pop("password_env", None)   # un valor explícito reemplaza la referencia
        if password_env is not None:
            if password_env.strip():
                cur["password_env"] = password_env.strip()
                cur["password"] = ""
            else:
                cur.pop("password_env", None)
        if dbname is not None:
            cur["dbname"] = dbname or PG_DEFAULT_DBNAME
        self.save(data)
        return True


def sanitize_name(name: str) -> str:
    """Nombre de paquete/carpeta seguro (snake_case)."""
    import re

    return re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "paquete"


def has_bin(name: str) -> bool:
    return shutil.which(name) is not None