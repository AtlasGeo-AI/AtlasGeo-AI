# ==============================================================================
# SCRIPT_ID: gateway_gis_open
# DESCRIPTION: Abrir un archivo del workspace en el SIG del usuario (QGIS o ArcGIS Pro) a pedido de la WebUI o la CLI
#   (orden `gis_open` del daemon). Solo llama a la tool de carga de capas de cada programa y solo con archivos dentro de
#   un workspace registrado.
# INPUTS: {"program": "qgis|arcgispro", "path": "str archivo del workspace"}
# OUTPUTS: {"dict": "programa, ruta y respuesta de la tool, o error"}
# DEPENDENCIES: [gateway.router, gateway.pathguard, gateway.tool_results]
# EPSG_TARGET: n/a
# ==============================================================================
"""Cargar un archivo del workspace en QGIS o ArcGIS Pro."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class _Loader:
    label: str
    tool: str
    arguments: Callable[[Path], dict[str, Any]]


OPEN_TIMEOUT_S = 90.0          # cargar una capa grande en el programa
GATEWAY_DOWN = "El gateway no esta en ejecucion: abre tu cliente LLM (o `atlasgeo gateway start`) y vuelve a intentar."

LOADERS: dict[str, _Loader] = {
    "qgis": _Loader("QGIS", "load_layer_from_path", lambda p: {"path": str(p), "name": p.stem}),
    "arcgispro": _Loader("ArcGIS Pro", "load_layers_in_arcgis", lambda p: {"data_paths": [str(p)]}),
}


async def open_layer(router: Any, program: str, path: str) -> dict[str, Any]:
    from atlasgeo_ai.gateway import tool_results
    from atlasgeo_ai.gateway.pathguard import workspace_containing

    loader = LOADERS.get(str(program or ""))
    if loader is None:
        return {"error": f"Programa desconocido {program!r}: usa {' o '.join(LOADERS)}."}
    target = Path(str(path or "")).expanduser()
    if not target.is_file():
        return {"error": f"No existe el archivo {path!r}."}
    if workspace_containing(target) is None:
        return {"error": "Solo se abren en el SIG archivos de un workspace registrado."}
    client = router.resolve(loader.tool)
    if client is None:
        return {"error": f"{loader.label} no esta conectado a AtlasGeo: abrelo con su complemento y vuelve a intentar."}
    try:
        result = await client.call_tool(loader.tool, loader.arguments(target.resolve()))
    except Exception as exc:  # noqa: BLE001 - programa cerrado o puente caido: el usuario ve el motivo
        return {"error": f"{loader.label} no respondio: {exc}"}
    failure = tool_results.failure(result)
    if failure:
        return {"error": f"{loader.label}: {failure}"}
    return {"program": loader.label, "path": str(target.resolve()), "result": tool_results.payload(result)}


async def ask_daemon(program: str, path: str) -> dict[str, Any]:
    """Pide al daemon del gateway (otro proceso: la WebUI y la CLI) que abra `path` en `program`."""
    from atlasgeo_ai.gateway import daemon

    try:
        resp = await daemon.send_control_command(daemon.daemon_port(), {"cmd": "gis_open", "program": program,
                                                                        "path": str(path)}, timeout=OPEN_TIMEOUT_S)
    except Exception:  # noqa: BLE001 - sin daemon (nadie abrio un cliente LLM) o sin permiso
        return {"error": GATEWAY_DOWN}
    if not isinstance(resp, dict):
        return {"error": GATEWAY_DOWN}
    if "comando desconocido" in str(resp.get("error") or ""):
        return {"error": "El gateway es anterior a esta version: reinicialo (atlasgeo gateway restart)."}
    return {k: v for k, v in resp.items() if k not in ("ok", "auth")}
