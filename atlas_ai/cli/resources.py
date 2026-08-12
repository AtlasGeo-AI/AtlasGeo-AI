# ==============================================================================
# SCRIPT_ID: cli_resources
# DESCRIPTION: Gestion de skills, agentes y proveedores (Fases 4 y 5).
#   - add-skill <nombre|ruta>: registra/copia un skill en skills/<nombre>/SKILL.md.
#   - add-agent <nombre> [--ollama <modelo>] [--ruta <ruta>]: registra un agente.
#   - add-provider <nombre> [--api-key <key>]: pide la API key por consola en modo
#     seguro (getpass) o sugiere la URL oficial https para generarla. Se guarda
#     en atlas_config.json (NO en .env). Sin LLM.
# INPUTS: {"nombre": "str", "path": "str? ", "model": "str?", "api_key": "str?", "yes": "bool"}
# OUTPUTS: {"dict": "reporte de la operacion"}
# DEPENDENCIES: [shutil, getpass, cli.config_store]
# EPSG_TARGET: dynamic
# ==============================================================================

from __future__ import annotations

import getpass
import shutil
import sys
from pathlib import Path
from typing import Any

from atlas_ai.cli.config_store import AtlasConfig, REPO_ROOT, sanitize_name
from atlas_ai.paths import user_skills_dir

SKILLS_PATH = user_skills_dir()
AGENTS_PATH = REPO_ROOT / "agents"
PROVIDER_CONSOLE_URLS = {
    "deepseek": "https://platform.deepseek.com/api_keys",
    "openai": "https://platform.openai.com/api-keys",
    "anthropic": "https://console.anthropic.com/settings/keys",
    "gemini": "https://aistudio.google.com/app/apikey",
    "ollama": "http://localhost:11434",
    "groq": "https://console.groq.com/keys",
    "mistral": "https://console.mistral.ai/api-keys/",
}


def add_skill(name_or_path: str, yes: bool = False) -> dict[str, Any]:
    src = Path(name_or_path)
    config = AtlasConfig()
    if src.is_dir() and (src / "SKILL.md").exists():
        safe = sanitize_name(src.name)
        dest = SKILLS_PATH / safe
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(src, dest)
        config.register_skill(safe, path=str(dest))
        return {"skill": safe, "origen": str(src), "path": str(dest), "estado": "copiado"}
    if src.is_file() and src.name in ("SKILL.md",):
        safe = sanitize_name(src.parent.name)
        dest = SKILLS_PATH / safe / "SKILL.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        config.register_skill(safe, path=str(dest.parent))
        return {"skill": safe, "origen": str(src), "path": str(dest), "estado": "copiado"}
    existing = SKILLS_PATH / sanitize_name(name_or_path) / "SKILL.md"
    if existing.exists():
        config.register_skill(sanitize_name(name_or_path), path=str(existing.parent))
        return {"skill": sanitize_name(name_or_path), "path": str(existing.parent), "estado": "registrado"}
    return {"error": "ruta o skill no encontrado", "sugerencia": f"busca en {SKILLS_PATH}"}


def list_skills(config: AtlasConfig) -> dict[str, Any]:
    return config.list_skills()


def remove_skill(name: str, yes: bool = False) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.unregister_skill(name):
        return {"skill": name, "estado": "no_registrado"}
    return {"skill": name, "estado": "desregistrado"}


def add_agent(
    name: str,
    path: str | None = None,
    model: str | None = None,
    ollama: bool = False,
    yes: bool = False,
) -> dict[str, Any]:
    config = AtlasConfig()
    safe = sanitize_name(name)
    if path and Path(path).is_dir():
        dest = AGENTS_PATH / safe
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(Path(path), dest)
        register_path = str(dest)
    else:
        dest = AGENTS_PATH / safe
        dest.mkdir(parents=True, exist_ok=True)
        (dest / "AGENT.md").write_text(
            f"# Agente {safe}\n\nmodelo: {model or ''}\nruntime: {'ollama' if ollama else 'llm_provider'}\n",
            encoding="utf-8",
        )
        register_path = str(dest)
    config.register_agent(safe, path=register_path, model=model or "", active=True)
    return {"agent": safe, "model": model or "", "ollama": ollama, "path": register_path, "estado": "registrado"}


def list_agents(config: AtlasConfig) -> dict[str, Any]:
    return config.list_agents()


def remove_agent(name: str, yes: bool = False) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.unregister_agent(name):
        return {"agent": name, "estado": "no_registrado"}
    return {"agent": name, "estado": "desregistrado"}


def _ask_api_key(name: str) -> str:
    hint = PROVIDER_CONSOLE_URLS.get(name)
    print(f"Proveedor '{name}': genera tu API key en {hint}" if hint else f"Proveedor '{name}': pega tu API key.")
    value = getpass.getpass("API key (no se muestra): ").strip()
    return value


def add_provider(name: str, api_key: str | None = None, base_url: str | None = None, yes: bool = False) -> dict[str, Any]:
    key = api_key or _ask_api_key(name)
    if not key:
        return {"provider": name, "estado": "sin_api_key"}
    config = AtlasConfig()
    config.set_provider(sanitize_name(name), api_key=key, base_url=base_url or "")
    return {"provider": name, "registrado": True, "nota": "clave guardada en atlas_config.json"}


def list_providers(config: AtlasConfig, reveal: bool = False) -> dict[str, Any]:
    data = config.list_providers()
    if not reveal:
        data = {k: ({"set": bool(v.get("api_key")), "base_url": v.get("base_url", "")} if isinstance(v, dict) else v)
                for k, v in data.items()}
    return data


def remove_provider(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_provider(name):
        return {"provider": name, "estado": "no_registrado"}
    return {"provider": name, "estado": "eliminado"}


def add_spatial_db(name: str, path: str) -> dict[str, Any]:
    target = Path(path)
    if not target.is_absolute():
        target = (REPO_ROOT / target).resolve()
    if not target.is_file():
        return {"db": name, "estado": "no_encontrado", "path": str(target)}
    config = AtlasConfig()
    config.add_spatial_db(sanitize_name(name), path=str(target))
    return {"db": name, "estado": "registrada", "path": str(target)}


def list_spatial_dbs(config: AtlasConfig) -> dict[str, Any]:
    return config.list_spatial_dbs()


def remove_spatial_db(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_spatial_db(name):
        return {"db": name, "estado": "no_registrada"}
    return {"db": name, "estado": "eliminada"}


def add_postgis_conn(
    name: str,
    *,
    host: str = "localhost",
    port: int = 5432,
    user: str = "postgres",
    password: str = "",
    dbname: str = "postgis_db",
) -> dict[str, Any]:
    config = AtlasConfig()
    slug = sanitize_name(name)
    config.add_postgis_conn(
        slug,
        host=host or "localhost",
        port=int(port or 5432),
        user=user or "postgres",
        password=password or "",
        dbname=dbname or "postgis_db",
    )
    return {
        "conn": slug,
        "estado": "registrada",
        "host": host or "localhost",
        "port": int(port or 5432),
        "user": user or "postgres",
        "dbname": dbname or "postgis_db",
        "password_set": bool(password),
    }


def list_postgis_conns(config: AtlasConfig) -> dict[str, Any]:
    return config.list_postgis_conns()


def remove_postgis_conn(name: str) -> dict[str, Any]:
    config = AtlasConfig()
    if not config.remove_postgis_conn(name):
        return {"conn": name, "estado": "no_registrada"}
    return {"conn": name, "estado": "eliminada"}


def add_workspace(name: str, path: str) -> dict[str, Any]:
    from atlas_ai.gateway.workspace import add_workspace as _add

    try:
        return _add(name, path)
    except FileNotFoundError as exc:
        return {"workspace": name, "estado": "no_encontrado", "ruta": str(exc)}
    except ValueError as exc:
        return {"workspace": name, "estado": "sin_nombre", "detalle": str(exc)}


def rescan_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.gateway.workspace import refresh_workspace

    try:
        return refresh_workspace(name)
    except KeyError as exc:
        return {"workspace": name, "estado": "no_registrado", "detalle": str(exc)}


def list_workspaces(config: AtlasConfig) -> dict[str, Any]:
    return config.list_workspaces()


def remove_workspace(name: str) -> dict[str, Any]:
    from atlas_ai.gateway.workspace import remove_workspace as _remove

    if not _remove(name):
        return {"workspace": name, "estado": "no_registrado"}
    return {"workspace": name, "estado": "eliminado"}