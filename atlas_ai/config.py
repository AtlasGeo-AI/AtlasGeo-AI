# ==============================================================================
# SCRIPT_ID: atlas_ai_config
# DESCRIPTION: Gestor de configuracion privada del usuario (Fase 2). Lee y
#   escribe ~/.atlasai/atlas_config.json (o %USERPROFILE%\.atlasai\...). Guarda
#   credenciales (API keys en blanco por defecto), proveedores activos y la ruta
#   absoluta al vault de Obsidian del usuario. NUNCA se busca ni se crea dentro
#   del repositorio del proyecto: la ruta SIEMPRE la resuelve atlas_ai.paths
#   (Path.home()/.atlasai).
# INPUTS: {"atlas_ai.paths.atlas_config_path": "ruta del perfil de usuario"}
# OUTPUTS: {"AtlasUserConfig": "load/save de providers, obsidian, default"}
# DEPENDENCIES: [json, pathlib, atlas_ai.paths]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from atlas_ai.paths import atlas_config_path, ensure_user_environment

# Proveedores con credenciales vacias por defecto (template inicial).
DEFAULT_PROVIDERS: dict[str, dict[str, str]] = {
    "anthropic": {"api_key": "", "base_url": ""},
    "openai": {"api_key": "", "base_url": ""},
    "deepseek": {"api_key": "", "base_url": ""},
}

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 2,
    "providers": dict(DEFAULT_PROVIDERS),
    "default_provider": "",
    # Ruta ABSOLUTA al vault de Obsidian del usuario (la rellena el usuario).
    "obsidian": {
        "vault_path": "",
        "url": "http://127.0.0.1:27200/mcp",
        "token": "",
    },
    # Registros dinamicos del usuario (se rellenan en fases posteriores).
    "mcps": {},
    "skills": {},
    "agents": {},
    "use_mcps": [],
    "spatial_dbs": {},
    "workspaces": {},
}


def _deep_merge(base: dict[str, Any], data: dict[str, Any]) -> dict[str, Any]:
    """Fusiona data sobre base respetando la plantilla (sin perder claves)."""
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


class AtlasUserConfig:
    """Gestor del atlas_config.json del perfil del usuario (~/.atlasai)."""

    def __init__(self, path: Path | None = None) -> None:
        # La ruta SIEMPRE proviene del perfil de usuario; nunca del repo.
        self.path = Path(path) if path is not None else atlas_config_path()

    # ---------------------------------------------------------- Persistencia

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return json.loads(json.dumps(DEFAULT_CONFIG))
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return json.loads(json.dumps(DEFAULT_CONFIG))
        return _deep_merge(json.loads(json.dumps(DEFAULT_CONFIG)), data)

    def save(self, data: dict[str, Any]) -> str:
        data["version"] = int(data.get("version", DEFAULT_CONFIG["version"]))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return str(self.path)

    def reset(self) -> None:
        """Restaura el archivo a la plantilla por defecto (credenciales vacias)."""
        self.save(json.loads(json.dumps(DEFAULT_CONFIG)))

    # ----------------------------------------------------------- Proveedores

    def list_providers(self) -> dict[str, dict[str, str]]:
        return self.load()["providers"]

    def get_provider(self, name: str) -> dict[str, str]:
        return self.load()["providers"].get(name, {})

    def set_provider(self, name: str, *, api_key: str = "", base_url: str = "") -> str:
        data = self.load()
        entry = data["providers"].setdefault(name, {"api_key": "", "base_url": ""})
        if api_key:
            entry["api_key"] = api_key
        if base_url:
            entry["base_url"] = base_url
        return self.save(data)

    def set_default_provider(self, name: str) -> str:
        data = self.load()
        if name and name not in data["providers"]:
            raise KeyError(f"proveedor no registrado: {name}")
        data["default_provider"] = name
        return self.save(data)

    def get_default_provider(self) -> str:
        return self.load().get("default_provider", "")

    def remove_provider(self, name: str) -> bool:
        data = self.load()
        if name in data["providers"]:
            del data["providers"][name]
            if data.get("default_provider") == name:
                data["default_provider"] = ""
            self.save(data)
            return True
        return False

    # ------------------------------------------------------------- Obsidian

    def get_obsidian(self) -> dict[str, str]:
        data = self.load()
        return {
            "vault_path": data["obsidian"].get("vault_path", ""),
            "url": data["obsidian"].get("url", "http://127.0.0.1:27200/mcp"),
            "token": data["obsidian"].get("token", ""),
        }

    def set_obsidian(self, *, vault_path: str = "", url: str = "", token: str = "") -> str:
        data = self.load()
        if vault_path:
            # Ruta ABSOLUTA al vault; nunca relativa al repo.
            data["obsidian"]["vault_path"] = str(Path(vault_path).expanduser().resolve())
        if url:
            data["obsidian"]["url"] = url
        if token:
            data["obsidian"]["token"] = token
        return self.save(data)

    # ------------------------------------------------------------ Verificacion

    def ensure(self) -> dict[str, Any]:
        """Garantiza el archivo de config en el perfil del usuario (idempotente).

        Nunca toca el repositorio. Devuelve un reporte con la ruta usada y el
        estado de la plantilla.
        """
        created = not self.path.exists()
        report = ensure_user_environment()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if created:
            self.save(json.loads(json.dumps(DEFAULT_CONFIG)))
        else:
            # Asegura que el archivo cumpla la plantilla si falta alguna clave.
            self.save(self.load())
        return {
            "config_path": str(self.path),
            "profile_dir": report["profile_dir"],
            "created": created,
            "in_repo": _is_inside_repo(self.path),
        }


def _is_inside_repo(path: Path) -> bool:
    """Detecta si una ruta cae dentro del repositorio del proyecto (guardia)."""
    try:
        repo = Path(__file__).resolve().parent.parent
        return repo in path.resolve().parents
    except OSError:  # pragma: no cover
        return False


# ---------------------------------------------------------------------------
# Conveniencia: instancia unica del gestor para uso directo desde el codigo.
# ---------------------------------------------------------------------------

_default_config: AtlasUserConfig | None = None


def get_config() -> AtlasUserConfig:
    """Devuelve la instancia global del gestor de config del usuario."""
    global _default_config
    if _default_config is None:
        _default_config = AtlasUserConfig()
    return _default_config
