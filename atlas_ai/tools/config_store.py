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
import json
import shutil
from pathlib import Path
from typing import Any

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
DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "mcps": {},
    "skills": {},
    "obsidian": {"url": "", "token": ""},
    "use_mcps": [],
    "spatial_dbs": {},
    "postgis_conns": {},
    "brains": {"base": "", "learning": "", "mode": "development"},
    "mod_spatialite": "",
}


# Registro de workspaces: vive en ~/.atlasai/workspace/workspaces.json (NO en
# atlas_config.json). atlas_config.json guarda SOLO configuración del sistema.
WORKSPACES_PATH = workspace_dir() / "workspaces.json"


def _workspaces_file() -> dict[str, Any]:
    if WORKSPACES_PATH.exists():
        try:
            data = json.loads(WORKSPACES_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and "workspaces" in data:
                data["workspaces"] = dict(data["workspaces"])
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {"workspaces": {}}


def _save_workspaces_file(data: dict[str, Any]) -> str:
    data["workspaces"] = dict(data.get("workspaces", {}))
    WORKSPACES_PATH.parent.mkdir(parents=True, exist_ok=True)
    WORKSPACES_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return str(WORKSPACES_PATH)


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
        cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    except OSError:
        pass
    return reg["workspaces"]


class AtlasConfig:
    """Gestor del atlas_config.json (persistencia + helpers por dominio)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else CONFIG_PATH

    # ------------------------------------------------------- Persistencia

    def load(self) -> dict[str, Any]:
        # deepcopy: DEFAULT_CONFIG tiene dicts/listas anidados; una copia superficial los
        # compartiría entre cargas y cada register_*/set_* mutaría el default global.
        if not self.path.exists():
            return copy.deepcopy(DEFAULT_CONFIG)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return copy.deepcopy(DEFAULT_CONFIG)
        merged = copy.deepcopy(DEFAULT_CONFIG)
        merged.update(data)
        for key in ("mcps", "skills"):
            merged.setdefault(key, {})
        merged.setdefault("obsidian", {"url": "", "token": ""})
        merged.setdefault("use_mcps", [])
        merged.setdefault("spatial_dbs", {})
        merged.setdefault("postgis_conns", {})
        merged.setdefault("brains", {"base": "", "learning": "", "mode": "development"})
        merged.setdefault("mod_spatialite", "")
        return merged

    def save(self, data: dict[str, Any]) -> str:
        data["version"] = int(data.get("version", 1))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return str(self.path)

    def reset(self) -> None:
        if self.path.exists():
            self.path.unlink()

    # ------------------------------------------------------------------ MCPs

    def list_mcps(self) -> dict[str, dict[str, Any]]:
        return self.load()["mcps"]

    def set_mcp(self, name: str, entry: dict[str, Any]) -> str:
        data = self.load()
        data["mcps"][name] = entry
        return self.save(data)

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

    def unregister_mcp(self, name: str) -> bool:
        data = self.load()
        if name not in data["mcps"]:
            return False
        del data["mcps"][name]
        data["use_mcps"] = [m for m in data.get("use_mcps", []) if m != name]
        self.save(data)
        return True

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

    def set_use_mcps(self, names: list[str]) -> str:
        data = self.load()
        data["use_mcps"] = names
        return self.save(data)

    # -------------------------------------------------------- Obsidian

    def get_obsidian(self) -> dict[str, str]:
        data = self.load()
        return {
            "url": data["obsidian"].get("url", ""),
            "token": data["obsidian"].get("token", ""),
        }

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

    def add_spatial_db(self, name: str, *, path: str) -> str:
        data = self.load()
        data["spatial_dbs"][name] = {"path": str(Path(path).resolve())}
        return self.save(data)

    def remove_spatial_db(self, name: str) -> bool:
        data = self.load()
        if name in data["spatial_dbs"]:
            del data["spatial_dbs"][name]
            self.save(data)
            return True
        return False

    # --------------------------------------------------- PostGIS conns

    def list_postgis_conns(self) -> dict[str, dict[str, Any]]:
        return self.load()["postgis_conns"]

    def add_postgis_conn(
        self,
        name: str,
        *,
        host: str = "localhost",
        port: int = 5432,
        user: str = "postgres",
        password: str = "",
        dbname: str = "postgis_db",
    ) -> str:
        data = self.load()
        data["postgis_conns"][name] = {
            "host": host or "localhost",
            "port": int(port or 5432),
            "user": user or "postgres",
            "password": password or "",
            "dbname": dbname or "postgis_db",
        }
        return self.save(data)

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

    def set_mod_spatialite(self, path: str) -> str:
        data = self.load()
        data["mod_spatialite"] = str(Path(path).resolve()) if path else ""
        return self.save(data)

    # ------------------------------------------------------ Workspaces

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

    def register_workspace(self, name: str, *, path: str, slug: str, counts: dict[str, int],
                           scanned_at: str = "", origen: str = "") -> str:
        reg = _workspaces_file()
        reg["workspaces"][name] = {
            "path": str(path),
            "slug": slug,
            "counts": counts,
            "scanned_at": scanned_at,
            "origen": origen,
        }
        path_saved = _save_workspaces_file(reg)
        # atlas_config.json ya no guarda workspaces: la config se mantiene limpia.
        return path_saved

    def update_workspace_counts(self, name: str, counts: dict[str, int], scanned_at: str) -> bool:
        reg = _workspaces_file()
        if name not in reg["workspaces"]:
            return False
        reg["workspaces"][name]["counts"] = counts
        reg["workspaces"][name]["scanned_at"] = scanned_at
        _save_workspaces_file(reg)
        return True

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

    def set_mcp_entry(self, name: str, entry: str) -> bool:
        data = self.load()
        if name not in data["mcps"]:
            return False
        data["mcps"][name]["entry"] = entry
        self.save(data)
        return True

    def rename_skill(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["skills"]:
            return False
        if new != old and new in data["skills"]:
            return False
        data["skills"][new] = data["skills"].pop(old)
        self.save(data)
        return True

    def set_skill_active(self, name: str, active: bool) -> bool:
        data = self.load()
        if name not in data["skills"]:
            return False
        data["skills"][name]["active"] = bool(active)
        self.save(data)
        return True

    def rename_spatial_db(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["spatial_dbs"]:
            return False
        if new != old and new in data["spatial_dbs"]:
            return False
        data["spatial_dbs"][new] = data["spatial_dbs"].pop(old)
        self.save(data)
        return True

    def set_spatial_db_path(self, name: str, path: str) -> bool:
        data = self.load()
        if name not in data["spatial_dbs"]:
            return False
        data["spatial_dbs"][name]["path"] = str(Path(path).resolve())
        self.save(data)
        return True

    def rename_postgis_conn(self, old: str, new: str) -> bool:
        data = self.load()
        if old not in data["postgis_conns"]:
            return False
        if new != old and new in data["postgis_conns"]:
            return False
        data["postgis_conns"][new] = data["postgis_conns"].pop(old)
        self.save(data)
        return True

    def update_postgis_conn(
        self,
        name: str,
        *,
        host: str | None = None,
        port: int | None = None,
        user: str | None = None,
        password: str | None = None,
        dbname: str | None = None,
    ) -> bool:
        data = self.load()
        if name not in data["postgis_conns"]:
            return False
        cur = data["postgis_conns"][name]
        if host is not None:
            cur["host"] = host or "localhost"
        if port is not None:
            cur["port"] = int(port or 5432)
        if user is not None:
            cur["user"] = user or "postgres"
        if password is not None:
            cur["password"] = password or ""
        if dbname is not None:
            cur["dbname"] = dbname or "postgis_db"
        self.save(data)
        return True


def sanitize_name(name: str) -> str:
    """Nombre de paquete/carpeta seguro (snake_case)."""
    import re

    return re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "paquete"


def has_bin(name: str) -> bool:
    return shutil.which(name) is not None