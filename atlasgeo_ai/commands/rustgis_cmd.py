# ==============================================================================
# SCRIPT_ID: commands_rustgis_cmd
# DESCRIPTION: Comandos CLI de RustGIS (`atlasgeo rustgis ...`): instala/desinstala el plugin "AtlasGeo-AI" (las
#   tools reutilizables de AtlasGeo en la caja de herramientas de RustGIS) y muestra su estado.
# INPUTS: {"args": "argparse.Namespace"}
# OUTPUTS: {"stdout": "resultado de la accion"}
# DEPENDENCIES: [rustgis-cli]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

from atlasgeo_ai.views.cli.ux import show_result


def rustgis_install_plugin(_args) -> None:
    from atlasgeo_ai.builtin_mcps.rustgis.toolbox import plugin

    show_result(plugin.install())


def rustgis_uninstall_plugin(_args) -> None:
    from atlasgeo_ai.builtin_mcps.rustgis.toolbox import plugin

    show_result(plugin.uninstall())


def rustgis_status(_args) -> None:
    from atlasgeo_ai.builtin_mcps.rustgis.toolbox import plugin

    show_result(plugin.status())
