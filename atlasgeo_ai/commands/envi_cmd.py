"""Comandos CLI de ENVI (`atlasgeo envi ...`): instalar, quitar y ver el estado de la extension del puente en vivo."""

from __future__ import annotations

from atlasgeo_ai.builtin_mcps.envi import bridge_setup
from atlasgeo_ai.core.ux import show_result


def envi_install(_args) -> None:
    show_result(bridge_setup.install())


def envi_uninstall(_args) -> None:
    show_result(bridge_setup.uninstall())


def envi_status(_args) -> None:
    show_result(bridge_setup.status())
