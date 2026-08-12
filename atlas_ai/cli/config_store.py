# ==============================================================================
# SCRIPT_ID: cli_config_store
# DESCRIPTION: Configuracion central de AtlasAI (Fases 4 y 5). Lee/escribe
#   atlas_config.json en la raiz del repo: providers (api keys), MCPs instalados,
#   skills, agentes y la lista de MCPs activos para el gateway. Todo determinista,
#   SIN llamadas al LLM (no consume tokens).
# INPUTS: {"logger": "Logger opcional"}
# OUTPUTS: {"AtlasConfig": "load/save/registry de providers, mcps, skills, agents"}
# DEPENDENCIES: [python-dotenv, pathlib]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

# Renombrado para evitar colision con gateway.config
try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

from atlas_ai.paths import atlas_config_path, repo_root

REPO_ROOT = repo_root()
if load_dotenv is not None:
    load_dotenv(REPO_ROOT / ".env")

CONFIG_PATH = atlas_config_path()
DEFAULT_CONFIG: dict[str, Any] = {
    "version": 1,
    "providers": {},
    "mcps": {},
    "skills": {},
    "agents": {},
    "obsidian": {"url": "", "token": "", "vault_path": ""},
    "use_mcps": [],
    "spatial_dbs": {},
    "postgis_conns": {},
    "workspaces": {},
}


class AtlasConfig:
    """Gestor del atlas_config.json (persistencia + helpers por dominio)."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else CONFIG_PATH

    # ------------------------------------------------------- Persistencia

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return dict(DEFAULT_CONFIG)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return dict(DEFAULT_CONFIG)
        merged = dict(DEFAULT_CONFIG)
        merged.update(data)
        for key in ("providers", "mcps", "skills", "agents"):
            merged.setdefault(key, {})
        merged.setdefault("obsidian", {"url": "", "token": "", "vault_path": ""})
        merged.setdefault("use_mcps", [])
        merged.setdefault("spatial_dbs", {})
        merged.setdefault("postgis_conns", {})
        merged.setdefault("workspaces", {})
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

    # ------------------------------------------------------ Providers

    def list_providers(self) -> dict[str, dict[str, Any]]:
        return self.load()["providers"]

    def set_provider(self, name: str, *, api_key: str = "", base_url: str = "") -> str:
        data = self.load()
        entry = data["providers"].setdefault(name, {})
        if api_key:
            entry["api_key"] = api_key
        if base_url:
            entry["base_url"] = base_url
        return self.save(data)

    def remove_provider(self, name: str) -> bool:
        data = self.load()
        if name in data["providers"]:
            del data["providers"][name]
            self.save(data)
            return True
        return False

    # ---------------------------------------------------------- MCPs

    def list_mcps(self) -> dict[str, dict[str, Any]]:
        return self.load()["mcps"]

    def register_mcp(
        self,
        name: str,
        *,
        source: str,
        path: str,
        entry: str = "main.py",
        active: bool = True,
    ) -> str:
        data = self.load()
        data["mcps"][name] = {
            "source": source,
            "path": str(path),
            "entry": entry,
            "active": bool(active),
        }
        return self.save(data)

    def unregister_mcp(self, name: str) -> bool:
        data = self.load()
        if name in data["mcps"]:
            del data["mcps"][name]
            data["use_mcps"] = [m for m in data["use_mcps"] if m != name]
            self.save(data)
            return True
        return False

    def set_mcp_active(self, name: str, active: bool) -> bool:
        data = self.load()
        if name not in data["mcps"]:
            return False
        data["mcps"][name]["active"] = bool(active)
        self.save(data)
        return True

    # --------------------------------------------------------- Skills

    def list_skills(self) -> dict[str, dict[str, Any]]:
        return self.load()["skills"]

    def register_skill(self, name: str, *, path: str, active: bool = True) -> str:
        data = self.load()
        data["skills"][name] = {"path": str(path), "active": bool(active)}
        return self.save(data)

    def unregister_skill(self, name: str) -> bool:
        data = self.load()
        if name in data["skills"]:
            del data["skills"][name]
            self.save(data)
            return True
        return False

    # --------------------------------------------------------- Agents

    def list_agents(self) -> dict[str, dict[str, Any]]:
        return self.load()["agents"]

    def register_agent(self, name: str, *, path: str, model: str = "", active: bool = True) -> str:
        data = self.load()
        data["agents"][name] = {"path": str(path), "model": model, "active": bool(active)}
        return self.save(data)

    def unregister_agent(self, name: str) -> bool:
        data = self.load()
        if name in data["agents"]:
            del data["agents"][name]
            self.save(data)
            return True
        return False

    # ------------------------------------------------------- use_mcps

    def get_use_mcps(self) -> list[str]:
        return self.load()["use_mcps"]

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
            "vault_path": data["obsidian"].get("vault_path", ""),
        }

    def set_obsidian(self, url: str = "", token: str = "", vault_path: str = "") -> str:
        data = self.load()
        if url:
            data["obsidian"]["url"] = url
        if token:
            data["obsidian"]["token"] = token
        if vault_path:
            data["obsidian"]["vault_path"] = vault_path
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

    # ------------------------------------------------------ Workspaces

    def list_workspaces(self) -> dict[str, dict[str, Any]]:
        return self.load()["workspaces"]

    def register_workspace(self, name: str, *, path: str, slug: str, counts: dict[str, int], scanned_at: str = "") -> str:
        data = self.load()
        data["workspaces"][name] = {
            "path": str(path),
            "slug": slug,
            "counts": counts,
            "scanned_at": scanned_at,
        }
        return self.save(data)

    def update_workspace_counts(self, name: str, counts: dict[str, int], scanned_at: str) -> bool:
        data = self.load()
        if name not in data["workspaces"]:
            return False
        data["workspaces"][name]["counts"] = counts
        data["workspaces"][name]["scanned_at"] = scanned_at
        self.save(data)
        return True

    def unregister_workspace(self, name: str) -> bool:
        data = self.load()
        if name in data["workspaces"]:
            del data["workspaces"][name]
            self.save(data)
            return True
        return False


def sanitize_name(name: str) -> str:
    """Nombre de paquete/carpeta seguro (snake_case)."""
    import re

    return re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "paquete"


def has_bin(name: str) -> bool:
    return shutil.which(name) is not None