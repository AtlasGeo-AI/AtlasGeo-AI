# ==============================================================================
# SCRIPT_ID: gateway_pathguard
# DESCRIPTION: Contencion de rutas UNICA: decide si una ruta vive dentro de un
#   workspace registrado (CLI, WebUI y JobRunner comparten este criterio).
# INPUTS: {"path": "str|Path", "allow_root": "bool"}
# OUTPUTS: {"bool|str": "permitido / nombre del workspace contenedor"}
# DEPENDENCIES: [atlasgeo_ai.tools.config_store]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from pathlib import Path


def _abs(path: str | Path) -> Path:
    p = Path(str(path))
    return p if p.is_absolute() else (Path.cwd() / p)


def resolve_root(path: str | Path) -> Path:
    """Raiz absoluta de un workspace. Unico criterio para todo AtlasGeo: una ruta relativa es relativa a la carpeta
    desde donde se registra (como la escribe el usuario en la CLI), nunca a la del paquete instalado."""
    return _abs(Path(str(path)).expanduser()).resolve()


def _roots() -> dict[str, Path]:
    from atlasgeo_ai.tools.config_store import AtlasConfig

    out: dict[str, Path] = {}
    for name, w in AtlasConfig().list_workspaces().items():
        try:
            raw = w["path"]
            # Ruta vacia/None: Path("") es "." y convertiria el cwd del proceso en un workspace.
            if not isinstance(raw, (str, Path)) or not str(raw).strip():
                continue
            out[name] = _abs(raw).resolve()
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            continue
    return out


def workspace_roots() -> dict[str, Path]:
    """{nombre: raiz resuelta} de los workspaces registrados."""
    return _roots()


def workspace_containing(path: Path | str, allow_root: bool = True) -> str | None:
    """Nombre del workspace registrado que contiene `path` (o None).

    `allow_root=False` no cuenta la raiz del workspace (no se borra/renombra entera)."""
    try:
        target = _abs(path).resolve()
    except (OSError, RuntimeError, ValueError, TypeError):   # ValueError: NUL embebido en la ruta
        return None
    for name, root in _roots().items():
        try:
            target.relative_to(root)
        except ValueError:
            continue
        if not allow_root and target == root:
            continue
        return name
    return None


def within_workspace(path: Path | str, allow_root: bool = True) -> bool:
    """True si `path` vive dentro de un workspace registrado (resolve() en ambos lados)."""
    return workspace_containing(path, allow_root) is not None
