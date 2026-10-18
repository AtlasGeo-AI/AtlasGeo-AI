"""PathGuard -- confina las rutas de archivo aceptadas por las tools del MCP
de ArcGIS Pro a un conjunto de raices explicitamente permitidas.

Diseno "fail-closed": si no hay raices configuradas (variable de entorno
``ARCGIS_MCP_ALLOWED_ROOTS``, rutas separadas por ``os.pathsep``), CUALQUIER
ruta se rechaza. Esto evita que un LLM (o un prompt malicioso) escriba o lea
archivos fuera del espacio de trabajo autorizado del usuario.

Uso tipico::

    guard = PathGuard.from_env()
    safe_path = guard.resolve(user_supplied_path)  # str -> Path absoluto
"""

from __future__ import annotations

import os
from pathlib import Path

ENV_ALLOWED_ROOTS = "ARCGIS_MCP_ALLOWED_ROOTS"


class PathAccessError(ValueError):
    """Se lanza cuando una ruta cae fuera de las raices permitidas (o cuando
    no hay ninguna raiz configurada)."""


class PathGuard:
    """Valida rutas de archivo contra una lista blanca de directorios raiz."""

    def __init__(self, allowed_roots: list[str | Path] | None = None) -> None:
        self._roots: list[Path] = [
            Path(root).expanduser().resolve() for root in (allowed_roots or [])
        ]

    @classmethod
    def from_env(cls, var_name: str = ENV_ALLOWED_ROOTS) -> "PathGuard":
        """Construye un PathGuard leyendo las raices desde una variable de
        entorno separada por ``os.pathsep`` (igual convencion que ``PATH``)."""
        raw = os.getenv(var_name, "")
        roots = [chunk for chunk in raw.split(os.pathsep) if chunk.strip()]
        return cls(roots)

    @property
    def roots(self) -> tuple[Path, ...]:
        return tuple(self._roots)

    def is_configured(self) -> bool:
        return bool(self._roots)

    def resolve(self, raw_path: str) -> Path:
        """Devuelve la ruta absoluta de ``raw_path`` si cae dentro de alguna
        raiz permitida. Lanza :class:`PathAccessError` en cualquier otro caso.
        """
        if raw_path is None or not str(raw_path).strip():
            raise PathAccessError("Se recibio una ruta vacia; se esperaba una ruta de archivo.")

        try:
            candidate = Path(str(raw_path)).expanduser().resolve()
        except (OSError, ValueError, RuntimeError) as exc:    # byte nulo, bucle de symlinks, ~usuario inexistente...
            raise PathAccessError(f"Ruta invalida: {raw_path!r} ({exc})") from exc

        if not self._roots:
            raise PathAccessError(
                f"{ENV_ALLOWED_ROOTS} no esta configurado: ninguna ruta de archivo "
                "esta permitida hasta definir al menos una raiz de trabajo."
            )

        for root in self._roots:
            if candidate == root:
                return candidate
            try:
                candidate.relative_to(root)
                return candidate
            except ValueError:
                continue

        allowed = ", ".join(str(root) for root in self._roots)
        raise PathAccessError(
            f"Ruta '{candidate}' fuera de las raices permitidas por {ENV_ALLOWED_ROOTS}: {allowed}"
        )
