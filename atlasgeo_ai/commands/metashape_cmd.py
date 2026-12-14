"""Comandos CLI de Metashape (`atlasgeo metashape ...`): instalar, quitar y ver el estado del puente en vivo, y
(re)generar el catalogo de la API."""

from __future__ import annotations

from atlasgeo_ai.builtin_mcps.metashape import bridge_setup
from atlasgeo_ai.core.ux import show_result


def metashape_install(_args) -> None:
    show_result(bridge_setup.install())


def metashape_uninstall(_args) -> None:
    show_result(bridge_setup.uninstall())


def metashape_status(_args) -> None:
    show_result(bridge_setup.status())


def metashape_catalog(_args) -> None:
    show_result(bridge_setup.catalog(refresh=True))
