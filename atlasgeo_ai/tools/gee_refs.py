"""Referencias de Earth Engine que comparten el repositorio del Code Editor, la libreria de tools y el cerebro:
quien es el usuario del Code Editor, cual es su repositorio de tools, como se nombra un script
(`<repo>/<ruta>` o `users/<u>/<repo>:<ruta>`) y que modulos importa un codigo con require. Es una hoja: no
importa el repositorio, la libreria ni el cerebro, que si la importan a ella."""

from __future__ import annotations

import re

LEGACY_SUFFIX = ".js"                        # lo subido antes por AtlasGeo llevaba extension; el Code Editor no
USER_CONFIG_KEY = "user"                    # users/<usuario> del Code Editor: con el se listan todos sus repositorios
LEGACY_CONFIG_KEYS = ("tools_repo", "scripts_repo")   # configuraciones anteriores (ruta de un repositorio)
TOOLS_REPO_NAME = "AtlasGeo-AI"             # el repositorio de tools se reconoce por su nombre
USER_HINT = "Configura tu usuario del Code Editor (users/<usuario>) en WebUI > Sistema > Configuracion > Earth Engine."

_COMMENT_BLOCK = re.compile(r"/\*.*?\*/", re.DOTALL)
_REQUIRE = re.compile(r"""\brequire\(\s*['"]([^'"]+)['"]\s*\)""")


class RepoError(ValueError):
    """Referencia a un repositorio o script que no se puede usar (se explica al usuario)."""


def code_editor_user() -> str:
    """`users/<usuario>` configurado (o deducido de la configuracion anterior, que guardaba la ruta de un repositorio)."""
    from atlasgeo_ai.tools import gee_auth

    cfg = gee_auth.read_config()
    if cfg.get(USER_CONFIG_KEY):
        return str(cfg[USER_CONFIG_KEY])
    legacy = next((str(cfg[k]) for k in LEGACY_CONFIG_KEYS if cfg.get(k)), "")
    return legacy.rsplit("/", 1)[0] if legacy else ""


def tools_repo() -> str:
    """Repositorio de tools de AtlasGeo-AI: el que se llama AtlasGeo-AI en tu cuenta del Code Editor."""
    user = code_editor_user()
    return f"{user}/{TOOLS_REPO_NAME}" if user else ""


def owner() -> str:
    """`users/<usuario>` del usuario del Code Editor."""
    user = code_editor_user()
    if not user:
        raise RepoError(USER_HINT)
    return user


def is_own(repo: str) -> bool:
    """True si el repositorio es del usuario del Code Editor (no uno que sigue)."""
    return repo.startswith(owner() + "/")


def label(repo: str) -> str:
    """Como se nombra el repositorio en una referencia: el nombre corto si es tuyo, completo si lo sigues."""
    return repo.rsplit("/", 1)[1] if is_own(repo) else repo


def ref_of(repo: str, rel: str) -> str:
    """Referencia de un script: `<repo>/<ruta>` si es tuyo, `users/<u>/<repo>:<ruta>` si es de un repositorio seguido."""
    rel = rel.removesuffix(LEGACY_SUFFIX)
    return f"{repo.rsplit('/', 1)[1]}/{rel}" if is_own(repo) else f"{repo}:{rel}"


def required(code: str) -> list[str]:
    """Rutas que importa el codigo con require (sin contar los ejemplos en comentarios)."""
    code = _COMMENT_BLOCK.sub("", code or "")
    lines = [line for line in code.splitlines() if not line.lstrip().startswith("//")]
    return list(dict.fromkeys(_REQUIRE.findall("\n".join(lines))))
