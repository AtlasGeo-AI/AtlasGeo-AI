"""Comandos CLI de ArcGIS Pro (`atlasgeo arcgis ...`): instalar, quitar y ver el estado del add-in del puente en vivo."""

from __future__ import annotations

from atlasgeo_ai.builtin_mcps.arcgispro import bridge_setup
from atlasgeo_ai.core.ux import show_result


def arcgis_install(_args) -> None:
    show_result(bridge_setup.install())


def arcgis_uninstall(_args) -> None:
    show_result(bridge_setup.uninstall())


def arcgis_status(_args) -> None:
    show_result(bridge_setup.status())
