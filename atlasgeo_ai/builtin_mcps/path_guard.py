"""Guarda de rutas comun de los MCP de escritorio (QGIS, ArcGIS Pro): confina cada ruta de archivo a las raices
autorizadas, con diseno fail-closed (sin ninguna raiz, se rechaza todo).

Raices autorizadas: las fijas del constructor, las de la variable de entorno del servidor (rutas separadas por
``os.pathsep``) y las carpetas de los workspaces registrados en AtlasGeo (registrar un workspace es la autorizacion
del usuario). La variable y el registro se releen en cada consulta: un workspace creado durante la sesion vale sin
reiniciar el MCP, y uno cuya carpeta ya no existe deja de autorizar nada."""

from __future__ import annotations

import logging
import os
from pathlib import Path

log = logging.getLogger(__name__)


class PathAccessError(ValueError):
    """La ruta cae fuera de las raices autorizadas (o no hay ninguna raiz configurada)."""


def _resolve(raw: str | Path) -> Path | None:
    try:
        return Path(raw).expanduser().resolve()
    except (OSError, ValueError, RuntimeError):  # byte nulo, bucle de symlinks, ~usuario inexistente...
        return None


def registered_workspace_dirs() -> list[str]:
    """Carpetas existentes de los workspaces registrados; [] si el registro no se puede leer."""
    try:
        from atlasgeo_ai.tools.config_store import AtlasConfig

        entries = AtlasConfig().list_workspaces().values()
    except Exception:  # noqa: BLE001 - un registro ilegible no puede impedir arrancar: quedan las raices de entorno
        log.warning("No se pudo leer el registro de workspaces; solo valen las raices de entorno", exc_info=True)
        return []
    paths = (str((entry or {}).get("path", "")).strip() for entry in entries)
    return [p for p in paths if p and Path(p).is_dir()]


class PathGuard:
    """Valida rutas contra la lista blanca de raices (fijas + entorno + workspaces registrados)."""

    def __init__(
        self,
        allowed_roots: list[str | Path] | None = None,
        *,
        env_var: str | None = None,
        include_workspaces: bool = False,
    ) -> None:
        self._fixed = [r for r in (_resolve(root) for root in allowed_roots or []) if r is not None]
        self.env_var = env_var
        self._include_workspaces = include_workspaces

    @classmethod
    def from_env(cls, env_var: str, *, include_workspaces: bool = True) -> PathGuard:
        """Guarda con las raices de ``env_var`` y, por defecto, las de los workspaces registrados."""
        return cls(env_var=env_var, include_workspaces=include_workspaces)

    @property
    def roots(self) -> tuple[Path, ...]:
        raw: list[str | Path] = list(self._fixed)
        if self.env_var:
            raw += [chunk for chunk in os.getenv(self.env_var, "").split(os.pathsep) if chunk.strip()]
        if self._include_workspaces:
            raw += registered_workspace_dirs()
        roots: list[Path] = []
        for item in raw:
            path = item if isinstance(item, Path) else _resolve(item)
            if path is not None and path not in roots:
                roots.append(path)
        return tuple(roots)

    def is_configured(self) -> bool:
        return bool(self.roots)

    def resolve(self, raw_path: str) -> Path:
        """Ruta absoluta de ``raw_path`` si cae dentro de una raiz autorizada; si no, :class:`PathAccessError`."""
        if raw_path is None or not str(raw_path).strip():
            raise PathAccessError("Se recibio una ruta vacia; se esperaba una ruta de archivo.")
        try:
            candidate = Path(str(raw_path)).expanduser().resolve()
        except (OSError, ValueError, RuntimeError) as exc:
            raise PathAccessError(f"Ruta invalida: {raw_path!r} ({exc})") from exc
        roots = self.roots
        if not roots:
            source = f"{self.env_var} no esta configurado y " if self.env_var else ""
            raise PathAccessError(
                f"{source}no hay ningun workspace registrado: ninguna ruta de archivo esta permitida. "
                "Registra un workspace (atlasgeo add-workspace) o crea uno con workspace_create."
            )
        if any(candidate == root or root in candidate.parents for root in roots):
            return candidate
        raise PathAccessError(
            f"Ruta '{candidate}' fuera de los workspaces autorizados: {', '.join(str(r) for r in roots)}. "
            "Guarda dentro de la carpeta del workspace (p. ej. <workspace>/outputs/...)."
        )
